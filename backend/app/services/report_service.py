"""Case reports: render the stored Markdown report as a PDF, and send it inside the app or by email.

The report text can contain words that came from uploaded documents, so every piece of text is HTML-escaped before it
is laid out; nothing in it is interpreted as markup. PDFs are drawn with PyMuPDF (already a dependency).
"""

import html
import io
import re

import pymupdf
from sqlalchemy import select

from ..models_sql import AgentRun, ReportHandoff
from . import email_service as ES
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


def clean(text: str, limit: int, keep_lines: bool = False) -> str:
    """Control characters become spaces. With keep_lines, line breaks survive (for an email note's body)."""
    if keep_lines:
        return "\n".join(_CTRL.sub(" ", x).rstrip() for x in (text or "").splitlines()).strip()[:limit]
    return _CTRL.sub(" ", text or "").strip()[:limit]


def handoff_dict(h: ReportHandoff) -> dict:
    return {
        "id": h.id,
        "run_id": h.run_id,
        "claim_id": h.claim_id,
        "sent_to": h.sent_to,
        "channel": h.channel or "app",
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


def email(session, user: str, run: AgentRun, to: list[str], note: str) -> ReportHandoff:
    """Email the report as a PDF, then record it like an in-app send (channel 'email') and audit it.

    Raises LookupError (no report), ValueError (bad addresses), ES.EmailNotConfigured, ES.EmailFailed. Nothing is
    recorded when sending fails."""
    if not run.report:
        raise LookupError("This run has no report yet")
    ES.require_configured()
    to = ES.check_recipients(to)
    note = clean(note, 1000, keep_lines=True)
    ES.send(run, to, note, user, report_pdf(run))
    h = ReportHandoff(
        run_id=run.run_id,
        claim_id=run.claim_id,
        sent_to=", ".join(to),
        channel="email",
        note=note,
        sent_by=user,
    )
    session.add(h)
    session.commit()
    audit(
        session,
        user,
        "report.email",
        "agent_run",
        run.run_id,
        run.claim_id,
        after={"to": to, "note": note},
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
            "status": (
                f"Report emailed to {h['sent_to']} by {h['sent_by']}"
                if h["channel"] == "email"
                else f"Report sent to {h['sent_to']} by {h['sent_by']}"
            ),
            "event_ts": h["sent_at"],
            "approved_amount": None,
            "source_system": "analyst",
        }
        for h in handoffs(session, claim_id=claim_id)
    ]
