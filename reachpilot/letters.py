"""A letter by post, ready to print or as a Word file. For advertising this is the way that needs no consent (see send/policy.py)."""

import io
import re
from dataclasses import dataclass, field
from datetime import date

from reachpilot.addresses import lines
from reachpilot.desk import MONTHS
from reachpilot.me import Me

# where the address comes from and how to object: whoever writes unasked has to say both
OBJECTION = "Ihre Anschrift {source}. Wenn Sie keine weitere Post {who} möchten, genügt eine kurze Nachricht."
SOURCES = {"openstreetmap": "stammt aus der freien Karte OpenStreetMap", "website": "steht auf Ihrer Website", "csv": "liegt uns bereits vor"}
SOURCES |= {"vergabe": "stammt aus den öffentlichen Bekanntmachungen des Bundes", "cordis": "stammt aus der EU-Datenbank CORDIS"}
_SIGN_OFF = re.compile(r"\n+\s*Mit freundlichen Grüßen.*$", re.S)


@dataclass
class Letter:
    sender: Me
    to: list[str]
    subject: str
    paragraphs: list[str]
    day: str
    note: str = ""
    missing: list[str] = field(default_factory=list)


def build(
    me: Me,
    name: str,
    address: str,
    subject: str,
    body: str,
    mode: str,
    source: str = "",
    we: bool = False,
    today: date | None = None,
    person: str = "",
) -> Letter:
    """person: who should open the letter, from the imprint or entered by the user."""
    today = today or date.today()
    text = _SIGN_OFF.sub("", body.strip())
    note = ""
    if mode == "sales":
        note = OBJECTION.format(source=SOURCES.get(source, "ist öffentlich zugänglich"), who="von uns" if we else "von mir")
    missing = [] if me.street and me.city else ["sender"]
    return Letter(
        sender=me,
        to=[name, *([person] if person else []), *lines(address)],
        subject=subject,
        paragraphs=[" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()],
        day=f"{me.city + ', ' if me.city else ''}{today.day}. {MONTHS[today.month - 1]} {today.year}",
        note=note,
        missing=missing + ([] if address else ["address"]),
    )


def to_docx(letter: Letter) -> bytes:
    """Laid out for a window envelope (DIN 5008, form B): address field 45 mm from the top edge."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt

    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin, page.right_margin, page.top_margin, page.bottom_margin = Mm(25), Mm(20), Mm(27), Mm(20)
    style = doc.styles["Normal"]
    style.font.name, style.font.size = "Calibri", Pt(11)
    style.paragraph_format.space_after = Pt(0)

    def line(text: str, after: float = 0, bold: bool = False, small: bool = False, right: bool = False) -> None:
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        if small:
            run.font.size = Pt(8)
        if right:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p.paragraph_format.space_after = Pt(after)

    for x in letter.sender.address + letter.sender.reach:
        line(x, right=True)
    line(" · ".join(letter.sender.address), after=4, small=True)
    for i, x in enumerate(letter.to):
        line(x, after=36 if i == len(letter.to) - 1 else 0)
    line(letter.day, after=18, right=True)
    line(letter.subject, after=14, bold=True)
    for p in letter.paragraphs:
        line(p, after=10)
    line("Mit freundlichen Grüßen", after=36)
    line(letter.sender.name, after=0 if letter.sender.firm else 18)
    if letter.sender.firm:
        line(letter.sender.firm, after=18)
    if letter.note:
        line(letter.note, small=True)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
