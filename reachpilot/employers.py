"""What kind of organisation is it, and how big? Names tell a lot, and many postings state the number of staff themselves."""

import re
from functools import lru_cache
from pathlib import Path

from reachpilot.embed import fold

MOST_STAFF = 1000  # above that, "small and medium-sized" no longer fits
PUBLIC_WISH = re.compile(r"behoerde|oeffentlich\w* (?:dienst|traeger|hand|einrichtung)|verwaltung")  # the user wants no public bodies
_PUBLIC = re.compile(
    r"^(?:stadt|gemeinde|landkreis|kreis|bezirk|samtgemeinde|markt|freistaat|land|der senator|die senatorin|freie und hansestadt|bundesrepublik)\b"
    r"|\b(?:\w*stadtverwaltung|gemeindeverwaltung|kreisverwaltung|landratsamt|\w*(?:landes|bundes|bezirks|jugend|gesundheits|finanz)amt|bundesanstalt"
    r"|landesanstalt|landesbetrieb|\w*ministerium|\w*behoerde|polizei\w*|bundeswehr\w*|agentur fuer arbeit|jobcenter\w*|\w*universitaet\w*"
    r"|\w*hochschule\w*|\w*klinik\w*|krankenhaus\w*|fraunhofer\w*|max-planck\w*|helmholtz\w*|leibniz\w*|forschungszentrum|studierendenwerk"
    r"|sozialversicherung|rentenversicherung|krankenkasse|handwerkskammer|industrie- und handelskammer|ihk|hwk|kirche\w*|kirchenkreis|erzbistum"
    r"|bistum|diakonie\w*|caritas\w*|arbeiterwohlfahrt|awo|drk|deutsches rotes kreuz|malteser|johanniter\w*|lebenshilfe|schulverbund|abwasserverband"
    r"|zweckverband)\b"
    r"|\b(?:kdoer|aoer|k\.? ?d\.? ?oe\.? ?r|a\.? ?oe\.? ?r|e\.? ?v)\b\.?"
)
_STAFF = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[. ]\d{3})+|\d{2,6})\s*\+?\s*"
    r"(?:(?:engagiert|fest|hoch|qualifiziert|motiviert|zufrieden|weltweit|aktiv)\w*\s+)*"
    r"(?:\*?mitarbeit\w*|beschaeftigt\w*|kolleg\w*|angestellte\w*|koepfe\w*|teammitglied\w*|employees|people|colleagues)"
)


def is_public_body(name: str) -> bool:
    return bool(_PUBLIC.search(" ".join(fold(name).split())))


@lru_cache(maxsize=1)
def _corporations() -> re.Pattern:
    lines = (Path(__file__).parent / "corporations.txt").read_text(encoding="utf-8").splitlines()
    names = [x.strip() for line in lines if not line.startswith("#") for x in line.split(";") if x.strip()]
    return re.compile(rf"^(?:die |der )?(?:{'|'.join(re.escape(x) for x in sorted(names, key=len, reverse=True))})(?![\w-])")


def is_corporation(name: str) -> bool:
    return bool(_corporations().search(fold(name)))


def staff_in(text: str) -> tuple[int, str]:
    """The largest number of staff a text states, with the sentence: '12 Kollegen im Team, weltweit 14.000 Mitarbeitende' means 14,000."""
    most, quote = 0, ""
    for sentence in re.split(r"(?<=[!?])\s+|(?<=[a-zäöüß)]\.)\s+|\n+", text):
        for m in _STAFF.finditer(fold(sentence)):
            number = int(re.sub(r"\D", "", m[1]))
            if number > most and not 1900 <= number <= 2035:  # "seit 1998 Mitarbeiter ..." is a year
                most, quote = number, " ".join(sentence.split()).strip(" -•*")[:200]
    return most, quote
