"""Build the two sample files for the Upload page from a few of the 24 live arrivals (read-only on the warehouse):
new claim ids (UPL-SAMPLE-nnn) and dates moved 30 days forward, so they are not duplicates of the originals.

    .venv/bin/python backend/scripts/make_upload_sample.py

Writes samples/upload_sample_claims.csv (all valid) and samples/upload_sample_with_errors.csv (deliberate mistakes).
"""

import csv
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ROOT
from app.db import duck
from app.services import upload_validation as V

PICK = [  # live arrivals: one clear High, a spread of others
    "DEMO-CLM-011549",
    "DEMO-CLM-011548",
    "DEMO-CLM-011552",
    "DEMO-CLM-011555",
    "DEMO-CLM-011560",
    "DEMO-CLM-011566",
]
SHIFT = timedelta(days=30)


def main() -> None:
    con = duck()
    try:
        raw = con.execute(
            """select clm_no, policy_ref, hospital_code, procedure_code, doa, dod, submitted_at,
                      regexp_replace(claimed_amount, 'Rs\\.|/-|,|\\s', '', 'g') as amt, treating_doctor, claimant_name,
                      claimant_dob, diagnosis_code from live.tpa_claims_raw where clm_no in (select unnest(?)) order by clm_no""",
            [PICK],
        ).df()
    finally:
        con.close()
    rows = []
    for i, r in enumerate(raw.itertuples(), start=1):
        rows.append(
            {
                "claim_id": f"UPL-SAMPLE-{i:03d}",
                "policy_number": r.policy_ref,
                "hospital_id": r.hospital_code,
                "procedure_code": r.procedure_code,
                "admission_date": (r.doa + SHIFT).date().isoformat(),
                "discharge_date": (r.dod + SHIFT).date().isoformat(),
                "submission_date": (r.submitted_at + SHIFT).strftime("%Y-%m-%d %H:%M:%S"),
                "claim_amount": r.amt,
                "treating_doctor": r.treating_doctor,
                "claimant_name": r.claimant_name,
                "claimant_dob": r.claimant_dob.date().isoformat(),
                "diagnosis_code": r.diagnosis_code,
                "sum_insured": "",
                "policy_start_date": "",
            }
        )
    base = rows[0]
    rows.append(  # a policy that is not in the warehouse: scored with defaults and marked "limited data"
        {
            **base,
            "claim_id": f"UPL-SAMPLE-{len(rows) + 1:03d}",
            "policy_number": "NEW-POLICY-0001",
            "claimant_name": "Asha Verma",
            "claimant_dob": "",
            "claim_amount": "142000",
            "procedure_code": "PROC-GEN-APPX",
            "hospital_id": "H02",
            "diagnosis_code": "K35.8",
            "treating_doctor": "",
            "admission_date": "2026-12-10",
            "discharge_date": "2026-12-13",
            "submission_date": "2026-12-14",
        }
    )
    out = ROOT / "samples"
    out.mkdir(exist_ok=True)
    cols = [c.name for c in V.COLUMNS]

    def write(name: str, data: list[dict]) -> None:
        with open(out / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
            w.writeheader()
            w.writerows(data)

    write("upload_sample_claims.csv", rows)
    bad = [
        {**r, "claim_id": r["claim_id"].replace("SAMPLE", "ERRDEMO")} for r in rows
    ]  # own ids: both files can be used
    bad[1]["admission_date"] = "13/12/2026"  # wrong date format
    bad[2]["hospital_id"] = "H99"  # unknown hospital
    bad[3]["claim_amount"] = "-5000"  # negative amount
    bad[4]["discharge_date"] = "2026-01-01"  # before admission
    bad[5]["policy_number"] = ""  # missing required value
    bad.append({**rows[0]})  # same claim_id twice
    write("upload_sample_with_errors.csv", bad)
    print(f"wrote {len(rows)} valid rows and {len(bad)} rows (with 6 mistakes) to {out}")


if __name__ == "__main__":
    main()
