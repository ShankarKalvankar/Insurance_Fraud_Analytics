"""Case reports: render the stored Markdown report as a PDF, and send it to a person or team inside the app.

The report text can contain words that came from uploaded documents, so every piece of text is HTML-escaped before it
is laid out; nothing in it is interpreted as markup. PDFs are drawn with PyMuPDF (already a dependency).
"""

import html
import io
import re

import pymupdf
from sqlalchemy import select

from ..models_sql import AgentRun, ReportHandoff
from .audit_service import audit

# who a report can go to (the analyst may also type another name)
RECIPIENTS = ["SIU (Special Investigations Unit)", "Senior claims reviewer", "Medical reviewer", "Team lead"]
_CTRL = re.compile(r"[\x00-\x1f\x7f]")

_CSS = """
body { font-family: sans-serif; font-size: 10pt; line-height: 1.35; color: #111; }
h1 { font-size: 16pt; margin: 0 0 6pt 0; }
h2 { font-size: 12pt; margin: 12pt 0 4pt 0; color: #1e293b; }
p { margin: 0 0 4pt 0; }
ul { margin: 0 0 4pt 0; padding-left: 14pt; }
li { margin: 0 0 2pt 0; }
.meta { font-size: 8pt; color: #555; margin-bottom: 10pt; }
"""


def _inline(text: str) -> str:
    """**bold** and _italic_ on escaped text (same subset as the UI's Markdown component)."""
    out = []
    for part in re.split(r"(\*\*[^*]+\*\*|_[^_]+_)", text):
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append(f"<b>{html.escape(part[2:-2])}</b>")
        elif part.startswith("_") and part.endswith("_") and len(part) > 2:
            out.append(f"<i>{html.escape(part[1:-1])}</i>")
        else:
            out.append(html.escape(part))
    return "".join(out)


def report_html(md: str, meta: str = "") -> str:
    """The report's Markdown subset (#, ##, '- ' bullets, **bold**, _italic_) as escaped HTML."""
    out: list[str] = []
    bullets: list[str] = []

    def flush():
        if bullets:
            out.append("<ul>" + "".join(f"<li>{_inline(b)}</li>" for b in bullets) + "</ul>")
            bullets.clear()

    first_heading = True
    for raw in md.splitlines():
        line = raw.rstrip()
        if line.startswith("- "):
            bullets.append(line[2:])
            continue
        flush()
        if line.startswith("## "):
            out.append(f"<h2>{_inline(line[3:])}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{_inline(line[2:])}</h1>")
            if first_heading and meta:
                out.append(f'<p class="meta">{html.escape(meta)}</p>')
            first_heading = False
        elif line.strip():
            out.append(f"<p>{_inline(line.strip())}</p>")
    flush()
    return "<body>" + "".join(out) + "</body>"


def report_pdf(run: AgentRun) -> bytes:
    """A4 PDF of the run's case report."""
    when = (run.finished_at or run.started_at).strftime("%Y-%m-%d %H:%M UTC")
    meta = f"Run {run.run_id} · generated {when} · synthetic data · a person decides"
    story = pymupdf.Story(html=report_html(run.report or "", meta), user_css=_CSS)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    page = pymupdf.paper_rect("a4")
    where = page + (42, 42, -42, -42)
    more = True
    while more:
        dev = writer.begin_page(page)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    return buf.getvalue()


def clean(text: str, limit: int) -> str:
    return _CTRL.sub(" ", text or "").strip()[:limit]


def handoff_dict(h: ReportHandoff) -> dict:
    return {
        "id": h.id,
        "run_id": h.run_id,
        "claim_id": h.claim_id,
        "sent_to": h.sent_to,
        "note": h.note,
        "sent_by": h.sent_by,
        "sent_at": h.sent_at.isoformat(timespec="seconds"),
    }


def send(session, user: str, run: AgentRun, to: str, note: str) -> ReportHandoff:
    """Record that the report was sent to `to` (inside the app), and audit it. Raises ValueError for bad input."""
    if not run.report:
        raise LookupError("This run has no report yet")
    to, note = clean(to, 80), clean(note, 1000)
    if len(to) < 2:
        raise ValueError("Say who the report goes to")
    h = ReportHandoff(run_id=run.run_id, claim_id=run.claim_id, sent_to=to, note=note, sent_by=user)
    session.add(h)
    session.commit()
    audit(
        session,
        user,
        "report.send",
        "agent_run",
        run.run_id,
        run.claim_id,
        after={"sent_to": to, "note": note},
    )
    return h


def handoffs(session, run_id: str | None = None, claim_id: str | None = None, limit: int = 100) -> list[dict]:
    q = select(ReportHandoff)
    if run_id:
        q = q.where(ReportHandoff.run_id == run_id)
    if claim_id:
        q = q.where(ReportHandoff.claim_id == claim_id)
    return [handoff_dict(h) for h in session.scalars(q.order_by(ReportHandoff.sent_at.desc()).limit(limit))]


def timeline_events(session, claim_id: str) -> list[dict]:
    return [
        {
            "event_id": f"handoff-{h['id']}",
            "status": f"Report sent to {h['sent_to']} by {h['sent_by']}",
            "event_ts": h["sent_at"],
            "approved_amount": None,
            "source_system": "analyst",
        }
        for h in handoffs(session, claim_id=claim_id)
    ]
