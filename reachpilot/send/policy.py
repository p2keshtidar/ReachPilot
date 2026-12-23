"""Which channel to use, and whether a message may be sent automatically. This is the legal guard rail."""

from reachpilot.models import Contact, Message

UWG_REASON = (
    "Keine Einwilligung – Werbe-E-Mails ohne vorherige Einwilligung sind nach § 7 UWG unzulässig "
    "(auch an Firmen). Nutze Anruf, Kontaktformular oder LinkedIn, oder markiere eine Einwilligung."
)
ALLOWED_EMAIL_BASIS = {
    "sales": {"consent", "existing_customer"},
    "inquiry": {"consent", "existing_customer", "inquiry_request"},
}


def _email_allowed(mode: str, c: Contact) -> bool:
    if c.kind != "email":
        return False
    return mode == "job_application" or c.legal_basis in ALLOWED_EMAIL_BASIS.get(mode, set())


def decide_channel(mode: str, contacts: list[Contact]) -> str:
    if any(_email_allowed(mode, c) for c in contacts):
        return "email"
    kinds = {c.kind for c in contacts}
    order = ("form", "call") if mode in ("job_application", "inquiry") else ("call", "form")
    for ch in order:
        if (ch == "call" and "phone" in kinds) or (ch == "form" and "form" in kinds):
            return ch
    return "linkedin"


def check_send(mode: str, message: Message, contact: Contact | None, batch_approved: bool) -> tuple[bool, str | None]:
    if message.channel != "email":
        return False, "Dieser Kanal wird manuell genutzt (anrufen, Formular ausfüllen, LinkedIn)."
    if contact is None or contact.kind != "email" or not contact.value:
        return False, "Keine E-Mail-Adresse"
    if mode == "job_application":
        approved = batch_approved or message.status == "approved"
        return (True, None) if approved else (False, "Nicht freigegeben")
    if contact.legal_basis not in ALLOWED_EMAIL_BASIS.get(mode, set()):
        return False, UWG_REASON
    if message.status != "approved":
        return False, "Nicht freigegeben"
    return True, None
