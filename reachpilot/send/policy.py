"""Which channel to use, and whether a message may be sent automatically. This is the legal guard rail.

Advertising in Germany (§ 7 UWG): email needs prior consent, also towards firms, and so do messages on LinkedIn or Xing, which count
as electronic mail. Calls to firms need at least presumed consent: a concrete reason to believe that this firm wants the call. Sole traders
and freelancers have to agree beforehand, like consumers (European Court of Justice, 19 November 2026, C-528/25). A letter is allowed until
the recipient objects. Sources: section 7 UWG, IHK Region Stuttgart, IHK Darmstadt (4 December 2026). This is no legal advice."""

import re

from reachpilot.models import Contact, Message

UWG_REASON = (
    "Keine Einwilligung – Werbung per E-Mail ist ohne vorherige Einwilligung nach § 7 UWG unzulässig, auch an Firmen. "
    "Dasselbe gilt für Nachrichten über LinkedIn oder Xing. Schick einen Brief, oder markiere eine Einwilligung."
)
ALLOWED_EMAIL_BASIS = {
    "sales": {"consent", "existing_customer"},
    "inquiry": {"consent", "existing_customer", "inquiry_request"},
}


def _email_allowed(mode: str, c: Contact) -> bool:
    if c.kind != "email":
        return False
    return mode == "job_application" or c.legal_basis in ALLOWED_EMAIL_BASIS.get(mode, set())


def advice(mode: str, who: str, channel: str) -> tuple[str, str]:
    """What the user should know before using this channel (German, English)."""
    if mode == "sales":
        return {
            "letter": (
                "Ein Brief ist ohne Einwilligung erlaubt, bis der Empfänger widerspricht. Dann klicke auf „Nicht mehr kontaktieren“.",
                "A letter is allowed without consent until the recipient objects. Then click “Do not contact again”.",
            ),
            "call": (
                "Eine GmbH oder AG darfst du nur anrufen, wenn ein konkreter Grund dafür spricht, dass sie genau das will. Eine Nummer im Netz "
                "reicht nicht. Einzelunternehmer und Freiberufler müssen vorher zugestimmt haben (EuGH, 19. November 2026, C-528/25).",
                "You may only call a limited company if there is a concrete reason to believe that it wants exactly this. A number on a website "
                "is not enough. Sole traders and freelancers must have agreed beforehand (European Court of Justice, 19 November 2026, C-528/25).",
            ),
        }.get(
            channel,
            (
                "Werbung auf diesem Weg braucht eine Einwilligung, auch bei Firmen. Ohne Einwilligung schick lieber einen Brief.",
                "Advertising this way needs consent, also from firms. Without consent, better send a letter.",
            ),
        )
    if mode == "inquiry" and who != "person" and channel in ("email", "form", "linkedin"):
        return (
            "Geht es dabei um dein Geschäft oder eine Zusammenarbeit, kann auch eine Anfrage rechtlich Werbung sein. Im Zweifel nimm den Brief.",
            "If this is about your business or a cooperation, even a request can count as advertising. When in doubt, send a letter.",
        )
    return ("", "")


_LEGAL_PERSON = re.compile(r"\b(?:g?GmbH|mbH|AG|UG|SE|KG|KGaA|OHG|eG|e\.\s?G\.|e\.\s?V\.|AöR|KdöR|Stiftung)\b|\be\.\s?[GV]\.")


def is_legal_person(name: str) -> bool:
    """'Malerbetrieb Kaya' may be one man, 'Kaya Bau GmbH' is not. The difference decides whether a sales call can be allowed at all."""
    return bool(_LEGAL_PERSON.search(name))


def decide_channel(mode: str, contacts: list[Contact]) -> str:
    if any(_email_allowed(mode, c) for c in contacts):
        return "email"
    if mode == "sales":  # the only way that needs no consent
        return "letter"
    kinds = {c.kind for c in contacts}
    for channel, kind in (("form", "form"), ("call", "phone"), ("letter", "address")):
        if kind in kinds:
            return channel
    return "call"


def check_send(mode: str, message: Message, contact: Contact | None, batch_approved: bool) -> tuple[bool, str | None]:
    if message.channel != "email":
        return False, "Diesen Weg gehst du selbst: Brief drucken, anrufen oder Formular ausfüllen."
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
