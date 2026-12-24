"""Postal addresses: from map entries, from the text of an imprint, and split into lines for a letter."""

import re

from reachpilot.embed import fold

_TOWN = r"[A-ZÄÖÜ][\wäöüß\-]+(?:[ \-](?:am|an der|an|im|in|bei|ob der|vor der|v\.|der|[A-ZÄÖÜ(][\wäöüß\-)]+)){0,3}"
_CODE = re.compile(rf"(?:\bD[-\s])?(?<!\d)(\d{{5}})\s+({_TOWN})")
_HOUSE = re.compile(r"^(.*?[A-Za-zäöüÄÖÜß.])\s*(\d{1,4}\s?[a-zA-Z]?(?:\s?[-–/+]\s?\d{1,4}\s?[a-zA-Z]?)?)$")
_BEFORE = re.compile(r"^.*(?:\b(?:GmbH|mbH|AG|KG|UG|OHG|GbR|e\.\s?V\.|e\.\s?K\.|Inh\.|Inhaber\w*)(?:\s*\([^)]*\))?|:)\s+")  # a company name in front
_KIND = re.compile(r"(?i)(stra(ß|ss)e|str\.?|weg|platz|allee|gasse|ring|damm|ufer|markt|chaussee|steig|promenade|wall)$")
_NO_STREET = re.compile(r"(?i)^(tel|fon|fax|telefon|telefax|mobil|hrb|ust|steuer|konto|iban|blz|postfach|nr)\b")
_AFTER = re.compile(
    r"\s+(?:Telefon|Tel|Fon|Fax|Telefax|Mobil|Mail|E-Mail|Email|Deutschland|Germany|Kontakt|Vertreten|Handelsregister|Geschäftsführ\w*|Inhaber|Impressum|Web|USt)\b.*$"
)


def from_tags(tags: dict) -> str:
    """OpenStreetMap: addr:street, addr:housenumber, addr:postcode, addr:city."""
    town = " ".join(x for x in (tags.get("addr:postcode", ""), tags.get("addr:city", "")) if x)
    if not (tags.get("addr:street") and tags.get("addr:housenumber") and town):
        return ""
    return f"{tags['addr:street']} {tags['addr:housenumber']}, {town}"


def _street(before: str) -> str:
    """The end of the text in front of the postal code, if it looks like a street with a house number."""
    parts = [x.strip() for x in re.split(r"[,\n\r|·•;]+", before) if x.strip()]
    if len(parts) > 1 and re.fullmatch(r"\d{1,4}\s?[a-zA-Z]?", parts[-1]):  # the house number stands on a line of its own
        parts[-2:] = [f"{parts[-2]} {parts[-1]}"]
    last = " ".join(parts[-1].split()) if parts else ""
    found = _HOUSE.match(_BEFORE.sub("", last))
    if not found or _NO_STREET.match(found[1].strip()):
        return ""
    words = found[1].split()
    if len(words) > 3 and _KIND.search(words[-1]):  # "Trattoria Sole Berliner Straße": the name of the business comes first
        words = (
            words[-3:]
            if words[-3][:1].islower() or words[-3] in ("Am", "An", "Im", "In", "Zum", "Zur", "Auf", "Alte", "Große", "Kleine")
            else words[-2:]
        )
    street = " ".join(words)
    return f"{street} {found[2]}" if 2 < len(street) <= 45 and street[0].isalpha() and len(words) <= 5 else ""


def find_addresses(text: str) -> list[str]:
    """Every complete German address in a text, in order. An imprint often also names a web agency or an authority."""
    out = []
    for m in _CODE.finditer(text):
        if street := _street(text[max(0, m.start() - 90) : m.start()]):
            out.append(f"{street}, {m[1]} {_AFTER.sub('', ' '.join(m[2].split()))}")
    return list(dict.fromkeys(out))


def find_address(text: str, on_map: str = "", city: str = "") -> str:
    """on_map: what the map says about the place, which beats an address of somebody else in the imprint."""
    found = find_addresses(text)
    code = re.search(r"\b\d{5}\b", on_map)
    if code:
        return next((x for x in found if code[0] in x), on_map)
    near = [x for x in found if city and fold(city.split()[0]) in fold(x.rsplit(",", 1)[1])]
    return (near or found or [""])[0]


def lines(address: str) -> list[str]:
    """'Zeil 1, 60313 Frankfurt' as two lines."""
    return [x.strip() for x in address.rsplit(",", 1) if x.strip()]
