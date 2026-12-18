"""Email a case report (PDF attached) through the SMTP server set in .env. Python standard library only.

Safety:
* Off until SMTP_HOST and SMTP_FROM are set. The SMTP password never leaves the server (not in responses, logs or audit).
* Recipients are checked: plain addresses only (no names, no line breaks, so no extra headers can be smuggled in),
  at most MAX_RECIPIENTS, and only SMTP_ALLOWED_DOMAINS when that is set. Reports hold personal data.
* The subject and body are built by code from ids; the analyst's note is plain text and line breaks in it stay in the body.
"""

import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid

from ..config import Settings, get_settings
from ..models_sql import AgentRun

MAX_RECIPIENTS = 5
_ADDR = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$")


class EmailNotConfigured(RuntimeError):
    pass


class EmailFailed(RuntimeError):
    pass


def _allowed(s: Settings) -> list[str]:
    return [d.strip().lower().lstrip("@") for d in s.smtp_allowed_domains.split(",") if d.strip()]


def status(s: Settings | None = None) -> dict:
    """What the UI needs to know. Never includes the username or password."""
    s = s or get_settings()
    missing = [k for k, v in (("SMTP_HOST", s.smtp_host), ("SMTP_FROM", s.smtp_from)) if not v.strip()]
    return {
        "configured": not missing,
        "missing": missing,
        "from": s.smtp_from.strip() or None,
        "allowed_domains": _allowed(s),
        "max_recipients": MAX_RECIPIENTS,
    }


def check_recipients(raw: list[str], s: Settings | None = None) -> list[str]:
    """Clean, validated, de-duplicated addresses. Raises ValueError with a message the analyst can act on."""
    s = s or get_settings()
    out: list[str] = []
    for a in raw:
        a = (a or "").strip()
        if not a:
            continue
        if any(ch in a for ch in '\r\n\t ,;<>"') or not _ADDR.match(a) or len(a) > 254:
            raise ValueError(f"'{a[:60]}' is not a valid email address")
        local, domain = a.rsplit("@", 1)
        a = f"{local}@{domain.lower()}"
        if a not in out:
            out.append(a)
    if not out:
        raise ValueError("Give at least one email address")
    if len(out) > MAX_RECIPIENTS:
        raise ValueError(f"At most {MAX_RECIPIENTS} addresses per email")
    allowed = _allowed(s)
    if allowed:
        bad = [a for a in out if a.rsplit("@", 1)[1] not in allowed]
        if bad:
            raise ValueError(f"Email can only go to {', '.join(allowed)} addresses (not {', '.join(bad)})")
    return out


def build_message(
    s: Settings, run: AgentRun, to: list[str], note: str, user: str, pdf: bytes
) -> EmailMessage:
    m = EmailMessage()
    m["From"] = s.smtp_from.strip()
    m["To"] = ", ".join(to)
    m["Subject"] = f"Case report {run.claim_id} ({run.run_id})"
    m["Message-ID"] = make_msgid(domain=s.smtp_from.strip().rsplit("@", 1)[-1] or None)
    body = []
    if note:
        body += [f"Note from {user}:", note, ""]
    body += [
        f"The case report for claim {run.claim_id} (run {run.run_id}) is attached as a PDF.",
        f"Sent by {user} from the Fraud Analytics app.",
        "",
        "Scores rank claims for review and are built on synthetic data. They are not a finding of fraud: a person decides.",
        "This email contains claim details. Do not forward it to anyone who is not allowed to see them.",
    ]
    m.set_content("\n".join(body))
    m.add_attachment(
        pdf, maintype="application", subtype="pdf", filename=f"case_report_{run.claim_id}_{run.run_id}.pdf"
    )
    return m


def require_configured(s: Settings | None = None) -> None:
    st = status(s)
    if not st["configured"]:
        raise EmailNotConfigured(
            "Email is not set up on the server: set "
            + " and ".join(st["missing"])
            + " in .env (see .env.example)"
        )


def send(run: AgentRun, to: list[str], note: str, user: str, pdf: bytes, s: Settings | None = None) -> None:
    """Send through SMTP. Raises EmailNotConfigured or EmailFailed (the message never contains the password)."""
    s = s or get_settings()
    require_configured(s)
    msg = build_message(s, run, to, note, user, pdf)
    mode = s.smtp_security.strip().lower()
    if mode not in ("starttls", "ssl", "none"):
        raise EmailNotConfigured(f"SMTP_SECURITY must be starttls, ssl or none (not '{s.smtp_security}')")
    ctx = ssl.create_default_context()
    try:
        if mode == "ssl":
            server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds, context=ctx)
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
        with server:
            if mode == "starttls":
                server.starttls(context=ctx)
            if s.smtp_username:
                server.login(s.smtp_username, s.smtp_password)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        raise EmailFailed("The mail server refused the login: check SMTP_USERNAME and SMTP_PASSWORD") from e
    except smtplib.SMTPRecipientsRefused as e:
        raise EmailFailed(f"The mail server refused the address(es): {', '.join(e.recipients)}") from e
    except (smtplib.SMTPException, OSError) as e:
        raise EmailFailed(
            f"Could not send the email ({type(e).__name__}): check SMTP_HOST, SMTP_PORT and SMTP_SECURITY"
        ) from e
