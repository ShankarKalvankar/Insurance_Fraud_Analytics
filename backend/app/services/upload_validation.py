"""Reading and validating uploaded files. Pure functions: nothing here touches a database, runs a file, or evaluates a formula.

Everything that comes out of a file is untrusted text. It is parsed (never executed), size-limited, type-checked by CONTENT
(magic bytes), and stored/displayed as plain text. `safe_cell` neutralises spreadsheet-formula starts on any export.
"""

import csv
import io
import math
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

# ------------------------------------------------------------------------------------------------ limits
MAX_SPREADSHEET_BYTES = 5 * 1024 * 1024
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 40
MAX_DOCS_PER_CLAIM = 5
MAX_ERRORS_STORED = 500
MAX_ZIP_ENTRIES = 200
MAX_ZIP_UNCOMPRESSED = 100 * 1024 * 1024  # zip-bomb guard for xlsx
MAX_PDF_PAGES = 50
MAX_IMAGE_SIDE = 10_000
MAX_IMAGE_PIXELS = 50_000_000
MAX_TEXT = 120

SHEET_EXT = {".csv", ".xlsx"}
DOC_EXT = {".pdf", ".png", ".jpg", ".jpeg"}
DOC_TYPES = ("Itemized bill", "Discharge summary", "Diagnostic report", "Other")
MIME = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg"}


class UploadRejected(Exception):
    """The whole file is refused (not one row). `status` is the HTTP status the API should use."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


# ------------------------------------------------------------------------------------------------ the claim columns
@dataclass(frozen=True)
class Col:
    name: str
    required: bool
    type: str  # text | date | datetime | amount
    description: str
    example: str


COLUMNS: list[Col] = [
    Col(
        "claim_id",
        False,
        "text",
        "Your own claim id (letters, digits, . _ / -). Left empty: the server makes one.",
        "UPL-0001",
    ),
    Col(
        "policy_number",
        True,
        "text",
        "Policy number. Known policies are looked up in the warehouse.",
        "DEMO-HS-006981",
    ),
    Col("hospital_id", True, "text", "Hospital id from the hospital list (H01 to H12).", "H05"),
    Col(
        "procedure_code",
        True,
        "text",
        "Procedure code from the procedure list, e.g. PROC-CARD-PTCA1.",
        "PROC-CARD-PTCA1",
    ),
    Col("admission_date", True, "date", "Admission date, YYYY-MM-DD.", "2026-12-13"),
    Col("discharge_date", True, "date", "Discharge date, YYYY-MM-DD (not before admission).", "2026-12-16"),
    Col(
        "submission_date",
        True,
        "datetime",
        "Claim submission date, YYYY-MM-DD (a time is optional: YYYY-MM-DD HH:MM:SS).",
        "2026-12-18",
    ),
    Col("claim_amount", True, "amount", "Amount claimed in rupees, e.g. 850200 or Rs. 8,50,200/-.", "850200"),
    Col(
        "treating_doctor",
        False,
        "text",
        "Treating doctor (used for the high-risk doctor group, when it is recognised).",
        "Dr. Demo Physician 05-06",
    ),
    Col("claimant_name", False, "text", "Patient / claimant name (compared with documents).", "Manoj Patel"),
    Col(
        "claimant_dob",
        False,
        "date",
        "Claimant date of birth, YYYY-MM-DD (used only when the policy is unknown).",
        "1948-03-25",
    ),
    Col("diagnosis_code", False, "text", "Diagnosis code (ICD-10).", "I21.4"),
    Col(
        "sum_insured",
        False,
        "amount",
        "Sum insured. Used only when the policy is NOT in the warehouse.",
        "500000",
    ),
    Col(
        "policy_start_date",
        False,
        "date",
        "First inception date of the policy, YYYY-MM-DD. Used only when the policy is NOT in the warehouse.",
        "2022-01-01",
    ),
]
COL_BY_NAME = {c.name: c for c in COLUMNS}
REQUIRED = [c.name for c in COLUMNS if c.required]
EXAMPLE_ROW = {c.name: c.example for c in COLUMNS}

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{1,39}$")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_AMOUNT_JUNK = re.compile(r"Rs\.?|INR|₹|/-|,|\s", re.IGNORECASE)


# ------------------------------------------------------------------------------------------------ content sniffing
def sniff(head: bytes) -> str | None:
    """Type from the first bytes. 'xlsx' is a zip container (checked further when it is read)."""
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"PK\x03\x04"):
        return "xlsx"
    if head.startswith((b"MZ", b"\x7fELF", b"#!", b"<?php", b"<script", b"GIF8", b"\xd0\xcf\x11\xe0")):
        return "binary"  # executables, scripts, GIF, legacy OLE (.xls/.doc): not accepted
    return None  # maybe text


def ext_of(name: str) -> str:
    n = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].lower()
    return "." + n.rsplit(".", 1)[1] if "." in n else ""


def display_name(name: str | None, default: str = "upload") -> str:
    """A safe name for display only (the file is stored under a random name, never under this one)."""
    n = (name or default).rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    n = re.sub(r"[^A-Za-z0-9 ._()\-]", "_", _CTRL.sub("", n)).strip(" .")[:100]
    return n or default


def safe_cell(v: Any) -> Any:
    """Neutralise spreadsheet formula starts (= + - @ tab CR) in a text cell that is going into an export."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


# ------------------------------------------------------------------------------------------------ reading a spreadsheet
@dataclass
class Sheet:
    header: list[str]
    rows: list[tuple[int, dict]]  # (spreadsheet row number, {column: raw value})
    warnings: list[str] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)  # file-level cell errors (formula cells)


def _norm_header(h: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(h if h is not None else "").strip().lower()).strip("_")


def read_sheet(name: str, data: bytes) -> Sheet:
    """Parse a CSV or XLSX into raw rows. Raises UploadRejected for a file that cannot be accepted at all."""
    if len(data) > MAX_SPREADSHEET_BYTES:
        raise UploadRejected(
            413,
            f"The spreadsheet is {len(data) / 1e6:.1f} MB; the limit is {MAX_SPREADSHEET_BYTES // 2**20} MB",
        )
    if not data.strip():
        raise UploadRejected(422, "The file is empty")
    ext, kind = ext_of(name), sniff(data[:16])
    if ext not in SHEET_EXT:
        raise UploadRejected(415, f"Only .csv and .xlsx files are accepted (got '{ext or 'no extension'}')")
    if ext == ".xlsx":
        if kind != "xlsx":
            raise UploadRejected(415, "The file is named .xlsx but its content is not an Excel workbook")
        return _read_xlsx(data)
    if kind is not None:  # a PDF/PNG/zip/executable renamed to .csv
        raise UploadRejected(415, "The file is named .csv but its content is not text")
    return _read_csv(data)


def _read_csv(data: bytes) -> Sheet:
    if b"\x00" in data:
        raise UploadRejected(415, "The file is named .csv but contains binary data")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise UploadRejected(422, "The CSV is not valid UTF-8 text (save it as 'CSV UTF-8')") from e
    first = text.split("\n", 1)[0]
    delim = max((",", ";", "\t"), key=first.count)
    csv.field_size_limit(100_000)
    try:
        rows = []
        for i, rec in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=delim), start=1):
            rows.append((i, rec))
            if i > MAX_ROWS + 1 + 1000:  # allow some blank lines, then stop reading
                break
    except csv.Error as e:
        raise UploadRejected(422, f"The CSV is malformed: {e}") from e
    return _rows_to_sheet(rows)


def _read_xlsx(data: bytes) -> Sheet:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except zipfile.BadZipFile as e:
        raise UploadRejected(422, "The Excel file is damaged or not a real .xlsx") from e
    names = {i.filename for i in infos}
    if len(infos) > MAX_ZIP_ENTRIES or sum(i.file_size for i in infos) > MAX_ZIP_UNCOMPRESSED:
        raise UploadRejected(422, "The Excel file is too large once unpacked")
    if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
        raise UploadRejected(422, "The file is a zip archive but not an Excel workbook")
    if any("vbaProject" in n or n.startswith("xl/embeddings/") for n in names):
        raise UploadRejected(
            422, "Workbooks with macros or embedded objects are not accepted; save a plain .xlsx"
        )
    import openpyxl  # imported here so the CSV path (and the tests of it) do not need it

    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=False)
        ws = wb.worksheets[0]
        rows, formulas = [], []
        for i, row in enumerate(ws.iter_rows(max_row=MAX_ROWS + 1 + 1000), start=1):
            if len(row) > MAX_COLUMNS * 5:
                raise UploadRejected(422, "The sheet has too many columns")
            rec = []
            for j, c in enumerate(row):
                if getattr(c, "data_type", None) == "f":  # a formula cell: refuse to take its text as data
                    formulas.append(
                        {
                            "row": i,
                            "column": openpyxl.utils.get_column_letter(j + 1),
                            "reason": "Formula cells are not accepted; paste values only",
                        }
                    )
                    rec.append(None)
                else:
                    rec.append(c.value)
            rows.append((i, rec))
        wb.close()
    except UploadRejected:
        raise
    except Exception as e:
        raise UploadRejected(422, f"The Excel file could not be read ({type(e).__name__})") from e
    sheet = _rows_to_sheet(rows)
    sheet.errors = formulas[:MAX_ERRORS_STORED]
    return sheet


def _rows_to_sheet(rows: list[tuple[int, list]]) -> Sheet:
    head_i = next((k for k, (_, r) in enumerate(rows) if any(str(x or "").strip() for x in r)), None)
    if head_i is None:
        raise UploadRejected(422, "The file has no header row")
    header = [_norm_header(h) for h in rows[head_i][1]]
    while header and not header[-1]:
        header.pop()
    if len(header) > MAX_COLUMNS:
        raise UploadRejected(422, f"The file has {len(header)} columns; the limit is {MAX_COLUMNS}")
    out: list[tuple[int, dict]] = []
    for n, rec in rows[head_i + 1 :]:
        if not any(str(x if x is not None else "").strip() for x in rec):
            continue  # blank line
        out.append((n, {h: (rec[j] if j < len(rec) else None) for j, h in enumerate(header) if h}))
    if len(out) > MAX_ROWS:
        raise UploadRejected(
            422, f"The file has {len(out):,} data rows; the limit is {MAX_ROWS:,} per upload"
        )
    warnings = []
    unknown = [h for h in header if h and h not in COL_BY_NAME]
    if unknown:
        warnings.append(f"Ignored unknown column(s): {', '.join(unknown[:10])}")
    return Sheet(header=header, rows=out, warnings=warnings)


# ------------------------------------------------------------------------------------------------ validating rows
def _text(v: Any) -> str | None:
    if v is None:
        return None
    s = (v.isoformat() if isinstance(v, (date, datetime)) else str(v)).strip()
    return s or None


def parse_date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = _text(v)
    if not s:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?(?:Z)?", s)
    if not m:
        raise ValueError("use the format YYYY-MM-DD")
    try:
        d = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError as e:
        raise ValueError("not a real calendar date") from e
    if not (1900 <= d.year <= 2100):
        raise ValueError("year must be between 1900 and 2100")
    return d


def parse_datetime(v: Any) -> datetime | None:
    """A date alone means end of that day, so other claims submitted the same day count as earlier history."""
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    d = parse_date(v)
    if d is None:
        return None
    s = _text(v) or ""
    m = re.search(r"[T ](\d{2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        hh, mm, ss = int(m[1]), int(m[2]), int(m[3] or 0)
        if hh > 23 or mm > 59 or ss > 59:
            raise ValueError("not a real time of day")
        return datetime.combine(d, time(hh, mm, ss))
    return datetime.combine(d, time(23, 59, 59))


def parse_amount(v: Any) -> float | None:
    if isinstance(v, bool):
        raise ValueError("must be a number")  # noqa: TRY004 - callers turn ValueError into a row error
    if isinstance(v, (int, float)):
        x = float(v)
    else:
        s = _text(v)
        if s is None:
            return None
        s = _AMOUNT_JUNK.sub("", s)
        try:
            x = float(s)
        except ValueError as e:
            raise ValueError("must be a number such as 850200 or Rs. 8,50,200/-") from e
    if not math.isfinite(x):
        raise ValueError("must be a finite number")
    return x


@dataclass
class RefData:
    """What the validator needs from the warehouse: valid hospital and procedure ids, and claim ids already in use."""

    hospitals: set[str]
    procedures: set[str]
    taken_ids: set[str]  # warehouse + live + earlier uploads


@dataclass
class Validated:
    accepted: list[dict]
    errors: list[dict]
    errors_total: int
    warnings: list[str]
    rows_total: int
    rejected: list[dict] = field(
        default_factory=list
    )  # the failed rows exactly as typed (capped), for a fix-and-re-upload file


def validate_rows(sheet: Sheet, ref: RefData, id_prefix: str = "UPC") -> Validated:
    """Row-level validation. A bad row is rejected with (row, column, reason); good rows are accepted."""
    missing = [c for c in REQUIRED if c not in sheet.header]
    if missing:
        raise UploadRejected(
            422,
            f"Missing required column(s): {', '.join(missing)}. Download the template for the exact names.",
        )
    errors: list[dict] = list(sheet.errors)
    bad_rows = {e["row"] for e in errors}
    accepted: list[dict] = []
    seen_ids: set[str] = set()
    rejected: list[dict] = []
    for rown, raw in sheet.rows:
        row_errs: list[dict] = []

        def err(col: str, reason: str, _r=rown, _e=row_errs):
            _e.append({"row": _r, "column": col, "reason": reason})

        rec: dict[str, Any] = {}
        for c in COLUMNS:
            v = raw.get(c.name)
            try:
                if c.type == "text":
                    s = _text(v)
                    if s is not None and (_CTRL.search(s) or len(s) > MAX_TEXT):
                        raise ValueError(
                            f"contains control characters or is longer than {MAX_TEXT} characters"
                        )
                    rec[c.name] = s
                elif c.type == "date":
                    rec[c.name] = parse_date(v)
                elif c.type == "datetime":
                    rec[c.name] = parse_datetime(v)
                else:
                    rec[c.name] = parse_amount(v)
            except ValueError as e:
                err(c.name, str(e))
                rec[c.name] = None
                continue
            if c.required and rec[c.name] is None:
                err(c.name, "required value is missing")
        if rec.get("claim_id") and not _ID.match(rec["claim_id"]):
            err("claim_id", "use 2-40 letters, digits or . _ / - (starting with a letter or digit)")
        if rec.get("policy_number") and not _ID.match(rec["policy_number"]):
            err("policy_number", "use 2-40 letters, digits or . _ / - (starting with a letter or digit)")
        if rec.get("hospital_id"):
            rec["hospital_id"] = rec["hospital_id"].upper()
            if rec["hospital_id"] not in ref.hospitals:
                err("hospital_id", f"unknown hospital (valid: {', '.join(sorted(ref.hospitals))})")
        if rec.get("procedure_code"):
            rec["procedure_code"] = rec["procedure_code"].upper()
            if rec["procedure_code"] not in ref.procedures:
                err("procedure_code", f"unknown procedure (valid: {', '.join(sorted(ref.procedures))})")
        if rec.get("claim_amount") is not None and not (0 < rec["claim_amount"] <= 1e9):
            err("claim_amount", "must be greater than 0 and at most 1,000,000,000")
        if rec.get("sum_insured") is not None and not (0 < rec["sum_insured"] <= 1e10):
            err("sum_insured", "must be greater than 0")
        adm, dis, sub = rec.get("admission_date"), rec.get("discharge_date"), rec.get("submission_date")
        if adm and dis:
            if dis < adm:
                err("discharge_date", "is before the admission date")
            elif (dis - adm).days > 365:
                err("discharge_date", "stay is longer than 365 days")
        if dis and sub and sub.date() < dis:
            err("submission_date", "is before the discharge date")
        if rec.get("claimant_dob") and adm and rec["claimant_dob"] > adm:
            err("claimant_dob", "is after the admission date")
        if rec.get("policy_start_date") and adm and rec["policy_start_date"] > adm:
            err("policy_start_date", "is after the admission date")
        cid = rec.get("claim_id")
        if cid:
            if cid in ref.taken_ids:
                err("claim_id", "this claim id already exists (warehouse, live feed or an earlier upload)")
            elif cid in seen_ids:
                err("claim_id", "appears more than once in this file")
        if row_errs:
            errors.extend(row_errs)
            bad_rows.add(rown)
            if len(rejected) < MAX_ERRORS_STORED:
                rejected.append({"row": rown, **{c.name: _text(raw.get(c.name)) for c in COLUMNS}})
            continue
        if cid:
            seen_ids.add(cid)
        rec["claim_id"] = cid or f"{id_prefix}-{rown:04d}"
        if not cid and rec["claim_id"] in ref.taken_ids:
            rec["claim_id"] = f"{id_prefix}-{rown:04d}-{len(accepted)}"
        rec["row_number"] = rown
        accepted.append(rec)
    return Validated(
        accepted=accepted,
        errors=errors[:MAX_ERRORS_STORED],
        errors_total=len(errors),
        warnings=sheet.warnings,
        rows_total=len({r for r, _ in sheet.rows} | bad_rows),
        rejected=rejected,
    )


# ------------------------------------------------------------------------------------------------ documents
def check_document(name: str, data: bytes) -> tuple[str, str]:
    """Validate one document by content. Returns (kind 'pdf'|'png'|'jpg', mime). Parses only; never executes."""
    if len(data) > MAX_DOCUMENT_BYTES:
        raise UploadRejected(
            413,
            f"'{display_name(name)}' is {len(data) / 1e6:.1f} MB; the limit is {MAX_DOCUMENT_BYTES // 2**20} MB per document",
        )
    if not data:
        raise UploadRejected(422, f"'{display_name(name)}' is empty")
    ext, kind = ext_of(name), sniff(data[:16])
    if ext not in DOC_EXT:
        raise UploadRejected(415, f"'{display_name(name)}': only PDF, PNG and JPG documents are accepted")
    want = "jpg" if ext in (".jpg", ".jpeg") else ext[1:]
    if kind != want:
        raise UploadRejected(415, f"'{display_name(name)}': the content is not a real {want.upper()} file")
    import pymupdf

    try:
        if kind == "pdf":
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass:
                    raise UploadRejected(422, f"'{display_name(name)}' is password protected")
                if not (1 <= doc.page_count <= MAX_PDF_PAGES):
                    raise UploadRejected(422, f"'{display_name(name)}' must have 1 to {MAX_PDF_PAGES} pages")
        else:
            pix = pymupdf.Pixmap(data)
            if (
                pix.width > MAX_IMAGE_SIDE
                or pix.height > MAX_IMAGE_SIDE
                or pix.width * pix.height > MAX_IMAGE_PIXELS
            ):
                raise UploadRejected(422, f"'{display_name(name)}' has too many pixels")
    except UploadRejected:
        raise
    except Exception as e:
        raise UploadRejected(
            422, f"'{display_name(name)}' could not be opened as a {kind.upper()} ({type(e).__name__})"
        ) from e
    return kind, MIME[kind]


# ------------------------------------------------------------------------------------------------ template
def template_csv() -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([c.name for c in COLUMNS])
    w.writerow([EXAMPLE_ROW[c.name] for c in COLUMNS])
    return buf.getvalue().encode("utf-8")


def template_xlsx() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "claims"
    ws.append([c.name for c in COLUMNS])
    ws.append([EXAMPLE_ROW[c.name] for c in COLUMNS])
    for cell in ws[1]:
        cell.font = openpyxl.styles.Font(bold=True)
    for i, c in enumerate(COLUMNS, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = max(14, len(c.name) + 2)
    info = wb.create_sheet("instructions")
    info.append(["column", "required", "type", "description", "example"])
    for c in COLUMNS:
        info.append([c.name, "yes" if c.required else "no", c.type, c.description, c.example])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_csv(header: list[str], rows: list[list]) -> bytes:
    """A CSV for download. Every text cell passes through safe_cell, so a value like =HYPERLINK(...) opens as text."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([safe_cell(h) for h in header])
    for r in rows:
        w.writerow([safe_cell(v) for v in r])
    return buf.getvalue().encode("utf-8")


def rejected_csv(rejected: list[dict], errors: list[dict]) -> bytes:
    """The rejected rows in the template layout plus the reasons, ready to fix and upload again (formula-safe)."""
    why: dict[int, list[str]] = {}
    for e in errors:
        why.setdefault(e["row"], []).append(f"{e['column']}: {e['reason']}")
    header = [c.name for c in COLUMNS] + ["original_row", "problems"]
    rows = [[r.get(c.name) for c in COLUMNS] + [r["row"], "; ".join(why.get(r["row"], []))] for r in rejected]
    return export_csv(header, rows)
