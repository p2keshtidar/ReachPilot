import csv
import io
import mimetypes
import smtplib
from collections.abc import Callable
from email.message import EmailMessage
from pathlib import Path


class EmailChannel:
    """Sends through the user's own mailbox (SMTP with STARTTLS)."""

    def __init__(self, smtp_factory: Callable[[], object], sender: str, user: str, password: str) -> None:
        self.smtp_factory, self.sender, self.user, self.password = smtp_factory, sender, user, password

    @classmethod
    def from_settings(cls, s) -> "EmailChannel | None":
        if not s.smtp_host:
            return None
        return cls(lambda: smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30), s.smtp_sender, s.smtp_user, s.smtp_password)

    def send(self, to: str, subject: str, body: str, attachments: list[Path] | None = None) -> None:
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = self.sender, to, subject
        m.set_content(body)
        for path in attachments or []:
            ctype, _ = mimetypes.guess_type(path.name)
            main, sub = (ctype or "application/octet-stream").split("/", 1)
            m.add_attachment(path.read_bytes(), maintype=main, subtype=sub, filename=path.name)
        with self.smtp_factory() as smtp:
            smtp.starttls()
            if self.user:
                smtp.login(self.user, self.password)
            smtp.send_message(m)


def safe_cell(value) -> str:
    """A leading = + - @ would be run as a formula by spreadsheet programs. Phone numbers may keep their plus."""
    text = "" if value is None else str(value)
    risky = text[:1] in ("=", "@", "\t", "\r") or (text[:1] in ("+", "-") and not text[1:2].isdigit())
    return f"'{text}" if risky else text


def export_call_list(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["name", "phone", "website", "call_script"], delimiter=";", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: safe_cell(v) for k, v in r.items()})
    return buf.getvalue()
