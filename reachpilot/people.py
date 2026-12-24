"""Who decides there? German companies have to name their management in the imprint, and only that public line is read.

Names are copied, never guessed: a wrong name in a letter is worse than none. No other personal data is collected."""

import re

_ROLE = re.compile(
    r"(?P<gf>gesch(?:ä|ae)ftsf(?:ü|ue)hr(?:er(?:in(?:nen)?)?|ung|ende[rn]?(?: gesellschafter(?:in|innen)?)?)|managing directors?|\bceos?\b)"
    r"|(?P<vs>\bvorstand(?:smitglieder|svorsitzende[rn]?)?\b|executive board)"
    r"|(?P<in>\binhaber(?:in|innen)?\b|\bpraxisinhaber(?:in)?\b|\beigent(?:ü|ue)mer(?:in)?\b|\bowner\b)"
    r"|(?P<vt>vertreten durch|vertretungsberechtigte[rn]?|represented by|legal representatives?)",
    re.I,
)
LABEL = {"gf": "Geschäftsführung", "vs": "Vorstand", "in": "Inhaber", "vt": "laut Impressum"}
_TITLE = (
    r"(?:(?:Prof|Dr|Dipl|Ing|Kfm|Kffr|Inf|Inform|Phys|Chem|Oec|Wirtsch|med|jur|rer|nat|phil|oec|pol|h\.\s?c|habil|RA|StB|WP"
    r"|M\.?Sc|B\.?Sc|MBA|LL\.?M)\b\.?[\s-]*)*"
)
_WORD = r"[A-ZÄÖÜÉÇŞĞİ][a-zäöüßéèêáàóòçşğıñćčžš]+(?:[-'’][A-ZÄÖÜ][a-zäöüßéèáóç]+)*"
_NAME = re.compile(
    rf"(?:Herrn?\s+|Frau\s+)?({_TITLE}{_WORD}(?:\s+(?:[A-Z]\.|von|van|de|der|den|zu|vom|al|el|bin|{_WORD})){{0,3}}\s+{_WORD})"
    r"(?:,?\s+(?:MBA|M\.?Sc\.?|B\.?Sc\.?))?"
)
_RANK = re.compile(r"\s*\(?(?:vorsitz\w*|sprecher\w*|c[etfo]o|stellv\w*|dr|dipl\S*|mba|m\.?sc)\W*\)?\s*", re.I)
_NOT_A_NAME = set(
    """telefon telefax fax mobil mail kontakt amtsgericht registergericht handelsregister registernummer umsatzsteuer steuernummer sitz haftung inhalt
    inhalte verantwortlich verantwortliche gesellschaft gesellschafter gmbh verwaltung verwaltungs beteiligungs berlin hamburg deutschland germany
    straße strasse str platz weg allee postfach impressum datenschutz copyright angaben gemäß register gericht aufsichtsrat vorsitzender vorsitzende
    prokurist prokura team unsere unser unternehmen vertreten durch den die der das website webseite design konzept umsetzung bild bilder foto fotos
    leitung geschäftsführer geschäftsführerin geschäftsführung vorstand inhaber ust id nr hrb hra über service kunden stadt land amt kammer
    holding management group company services headquarters address phone email commercial court registration number limited tax vat chief executive
    officer director directors board members marketing vertrieb technik finanzen personal entwicklung produktion einkauf qualität ihr ihre jetzt mehr
    alle neue home karriere jobs news aktuelles leistungen produkte lösungen referenzen partner downloads""".split()
)
MOST = 3


def _name(chunk: str) -> str:
    """The name, if the whole chunk is one."""
    chunk = re.sub(r"\([^)]*\)", " ", chunk)
    chunk = " ".join(chunk.split()).strip(" .:–-")
    m = _NAME.fullmatch(chunk)
    if not m or any(w.strip(".,").lower() in _NOT_A_NAME for w in m[1].split()):
        return ""
    return m[1]


def decision_makers(text: str) -> list[tuple[str, str]]:
    """[('Max Muster', 'Geschäftsführung')] from the lines of an imprint, in their order."""
    out: dict[str, str] = {}
    for m in _ROLE.finditer(text):
        role = next(k for k, v in m.groupdict().items() if v)
        rest = text[m.end() : m.end() + 220]
        rest = re.sub(r"^[\s:*–\-(]*(?:in\)?|innen)?\s*(?:ist|sind|is|are|der|die|den|dem|durch)?\s*(?:\([^)\n]*\)\s*)?[:\-–)]?\s*", "", rest)
        misses = 0
        for chunk in re.split(r"[,;|/•·\n]|\s(?:und|and|sowie|&|\+)\s|\s[–-]\s", rest):
            if not chunk.strip():
                continue
            name = _name(chunk)
            if name:
                if role != "vt" or name not in out:
                    out[name] = LABEL[role] if out.get(name, LABEL["vt"]) == LABEL["vt"] else out[name]
            elif out and misses == 0 and _RANK.fullmatch(chunk):
                misses = 1
            else:
                break
        if len(out) >= MOST:
            break
    return list(out.items())[:MOST]


def with_titles(name: str) -> str:
    """'Dipl.-Ing. Max Muster' is written to as Max Muster, a doctorate stays."""
    doctor = "Dr. " if re.search(r"\bDr\b", name) else ""
    return doctor + re.sub(r"^(?:(?:Prof|Dr|Dipl|Ing|Kfm|Inf|Wirtsch|med|jur|rer|nat|oec|phil|pol|habil|h\.\s?c)\b\.?[\s-]*)+", "", name).strip()


def hello(person: str) -> str:
    """Whether somebody is addressed as Frau or Herr is not guessed from a first name."""
    return f"Guten Tag {with_titles(person)}," if person else "Guten Tag,"
