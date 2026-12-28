"""Companies with a public occasion: a contract just won, a running research project, or a call for offers. See opendata.py."""

import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import httpx

from reachpilot.dedupe import slug
from reachpilot.embed import fold
from reachpilot.geo import at_town, km_between, place_from
from reachpilot.opendata import NOTICE_PAGE, PROJECT_PAGE, OpenData
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.supplies import SUPPLIES, fitting

log = logging.getLogger(__name__)
NOTICE = "https://oeffentlichevergabe.de/api/notices/{id}"
CPV = {  # kinds of businesses in the form -> beginnings of the European codes for contracts
    "Handwerk": "45 507 51",
    "Bauunternehmen": "45",
    "Elektriker": "4531 50711 4534",
    "Klempner": "4533",
    "Heizungsbau": "4533",
    "Maler": "4544",
    "Dachdecker": "45261",
    "Fliesenleger": "4543",
    "Bodenleger": "4543",
    "Glaser": "45441",
    "Fensterbau": "4542",
    "Schreiner": "4542 391",
    "Zimmerei": "45422 45261",
    "Metallbau": "4526267 4526268 4542 44212",
    "Gerüstbau": "452621",
    "Raumausstatter": "4542 395",
    "Gärtner": "773 451127",
    "Reinigung": "909",
    "Hausverwaltung": "703 7999 5070 9834",
    "Spedition": "60 63",
    "Umzugsfirma": "983",
    "Software": "72 48",
    "Werbeagentur": "793 7996",
    "Druckerei": "798 22",
    "Architekt": "712 7142 7124",
    "Ingenieurbüro": "713 7131 715",
    "Catering": "555 15",
    "Restaurant": "553",
    "Hotel": "551",
    "Unternehmensberatung": "794",
    "Anwalt": "791",
    "Steuerberater": "792",
    "Personalvermittlung": "796",
    "Autohaus": "341 34",
    "Werkstatt": "501",
    "Hersteller": "31 33 34 35 38 39 42 43 44",
    "Großhandel": "15 18 22 24 30 33 39",
    "Fotograf": "7996",
    "Übersetzungsbüro": "795",
    "Energieberatung": "7131",
    "Forschungsinstitut": "73",
    "Hochschule": "73 80",
    "Schule": "80",
    "Sprachschule": "80",
    "Pflegeeinrichtung": "85",
    "Versicherung": "665",
    "Bank": "66",
}


TITLES = {  # half of the notices carry a general code only, but the title names the trade
    "Maler": "maler|lackier|anstrich|tapezier|innenputz|wdvs",
    "Elektriker": "elektro|starkstrom|schwachstrom|beleuchtung|photovoltaik|pv-anlage",
    "Klempner": "sanitaer|klempner",
    "Heizungsbau": "heizung|lueftung|waermepumpe|kaelte|\\bhls\\b|\\btga\\b",
    "Dachdecker": "dachdeck|dachabdicht|dachsanier|dacharbeit",
    "Fliesenleger": "fliesen",
    "Bodenleger": "bodenbelag|bodenbelaege|estrich|parkett",
    "Glaser": "verglas|glaser|\\bglas|-glas",
    "Fensterbau": "fenster",
    "Schreiner": "tischler|schreiner|innentuer|holztuer",
    "Zimmerei": "zimmerer|zimmermann|holzbau|holzrahmen",
    "Metallbau": "metallbau|schlosser|stahlbau",
    "Gerüstbau": "geruest",
    "Gärtner": "gaertner|landschaftsbau|gruenpflege|baumpflege|gruenflaeche|pflanzarbeit",
    "Reinigung": "reinigung",
    "Software": "software|webseite|website|webanwendung|fachverfahren|\\bapp\\b",
    "Druckerei": "\\bdruck",
    "Catering": "verpflegung|mittagessen|catering",
    "Spedition": "transport|kurier|umzug",
    "Architekt": "architekt|objektplanung",
    "Ingenieurbüro": "tragwerk|fachplanung|ingenieur",
    "Unternehmensberatung": "beratung",
}


def in_trade(row, codes: list[str], industries: list[str]) -> bool:
    if industries and not codes:  # "Maschinenbau" has no code here: then its name has to stand in the title or in the name of the winner
        told = fold(f"{row['title']} {row['name']}")
        return any(fold(i)[:9] in told for i in industries)
    title, words = fold(row["title"]), "|".join(TITLES[i] for i in industries if i in TITLES)
    mine = bool(words) and bool(re.search(words, title))
    if mine or not codes or not any(row["cpv"].startswith(c) for c in codes):
        return mine or not codes
    # painting and glazing share a code: a title that names another trade decides
    others = "|".join(v for k, v in TITLES.items() if k not in industries)
    return any(i not in TITLES for i in industries) or not words or not re.search(others, title)


def codes_for(industries: list[str], extra: list[str]) -> list[str]:
    """extra: codes the goal brings along, used when no kind of business is named."""
    known = {fold(k)[:7]: v for k, v in CPV.items()}
    return list(dict.fromkeys(c for i in industries for c in known.get(fold(i)[:7], "").split())) or extra


PATIENCE, ALONE = 5.0, 8.0  # seconds a search waits for archives that were never here: next to the map, and if there is no other source


class _OpenSource:
    name = ""
    kind = "notices"

    def __init__(self, data: OpenData, client: httpx.Client, locate=None) -> None:
        """locate: asks a map for towns that exist twice in Germany."""
        self.data, self.client, self.locate_town = data, client, locate

    def warm(self) -> None:
        self.data.update(self.kind)

    def search_quick(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        """Downloads take as long as the network wants. Only an order of a customer waits for the news of today."""
        if not profile.supply:
            self.data.beside(self.kind, PATIENCE if len(profile.sources) > 1 else ALONE)
        return self.search(profile, limit)

    def _centres(self, profile: TargetProfile) -> list[tuple[str, tuple[float, float]]]:
        out = []
        for region in profile.regions[:3]:
            point = at_town(region)
            if not point and self.locate_town:
                point = self.locate_town(region)
            if point:
                out.append((region, point))
        if not out:
            raise ValueError(f"Ort nicht gefunden: {', '.join(profile.regions) or '-'}")
        return out

    def count(self, profile: TargetProfile) -> int | None:
        """How many there are, while the user still fills in the form. None as long as the data are not on this computer."""
        return None if self.data.stale(self.kind) else self._count(profile)

    def _around(self, profile: TargetProfile, table: str, where: str = "", values: tuple = ()):
        """Rows within the radius, each with its place for the radar. A row near two towns comes once."""
        self.data.update(self.kind)
        seen = set()
        for region, centre in self._centres(profile):
            for row in self.data.near(table, *centre, profile.radius_km, where, values):
                key = tuple(row)
                if key not in seen and km_between(*centre, row["lat"], row["lon"]) <= profile.radius_km:
                    seen.add(key)
                    yield row, place_from(centre, (row["lat"], row["lon"]), region)


NEWS = 45  # days: a month and the time until everything is published


def _age(day: str) -> int:
    return max((date.today() - date.fromisoformat(day)).days, 0)


class AwardSource(_OpenSource):
    """Who has just won a public contract needs people, material, guarantees or partners for it."""

    name = "vergabe"

    def _firms(self, profile: TargetProfile) -> dict[str, list]:
        codes = codes_for(profile.industries, profile.trades)
        size = " and size in ('micro','small','medium')" if profile.small_only else ""
        firms: dict[str, list] = {}
        wanted = fitting(profile.supply) if profile.supply else lambda row: in_trade(row, codes, profile.industries)
        fresh = f" and day >= '{date.today() - timedelta(days=NEWS)}'" if profile.supply else ""  # who won in summer has bought already
        for row, place in self._around(profile, "award", f"person = 0{size}{fresh}"):
            if wanted(row):
                firms.setdefault(slug(row["name"].replace(" u. ", " und ")), []).append((row, place))
        return firms

    def _count(self, profile: TargetProfile) -> int:
        return len(self._firms(profile))

    def per_supply(self, profile: TargetProfile, days: int) -> dict[str, int]:
        """For every kind of offer: how many firms around the place won something in the last days that needs it."""
        rows = list(self._around(profile, "award", "person = 0 and day >= ?", ((date.today() - timedelta(days=days)).isoformat(),)))
        return {s.id: len({slug(r["name"]) for r, _ in rows if s.fits(r["title"], r["cpv"], r["value"] or 0)}) for s in SUPPLIES}

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        out = []
        for won in self._firms(profile).values():
            won.sort(key=lambda x: (x[0]["value"] > 0, x[0]["day"]), reverse=True)
            row, place = won[0]
            fresh = 1 - min(_age(row["day"]) / 90, 1)
            worth = min(max(math.log10(max(row["value"], 1)) - 4, 0) / 2.5, 1)  # 10,000 € counts little, three million fully
            near = 1 - min(place["km"] / max(profile.radius_km, 1), 1)
            occasion = {k: row[k] for k in ("title", "buyer", "value", "day")} | {
                "kind": "award",
                "link": NOTICE_PAGE.format(id=row["notice"]),
                "count": len({r["notice"] for r, _ in won}),
                "since": min(r["day"] for r, _ in won),
                "strength": round(0.4 * fresh + 0.3 * worth + 0.1 * min(len(won) / 3, 1) + 0.2 * near, 3),
            }
            out.append(
                Candidate(
                    name=nice_name(row["name"]),
                    city=town(row["city"]),
                    website=row["url"] or None,
                    source=self.name,
                    source_url=f"{occasion['link']}#{slug(row['name'])}",
                    distance_km=place["km"],
                    match="exact",
                    raw={"_place": place, "occasion": occasion, "about": row["about"], "size": row["size"], "postcode": row["postcode"]}
                    | {"notice": row["notice"], "version": row["version"]},
                )
            )
        return sorted(out, key=lambda c: -c.raw["occasion"]["strength"])[:limit]

    def enrich(self, cand: Candidate) -> None:
        """Street of the winner, which the monthly archive leaves out."""
        r = self.client.get(NOTICE.format(id=cand.raw["notice"]), params={"format": "ocds", "noticeVersion": cand.raw["version"]}, timeout=6)
        r.raise_for_status()
        for party in (r.json().get("releases") or [{}])[0].get("parties", []):
            if slug(party.get("name", "")) == slug(cand.name) and (street := (party.get("address") or {}).get("streetAddress")):
                cand.raw |= {"street": re.sub(r",\s*(?=\d)", " ", " ".join(street.split())), "city": cand.city}
                cand.website = cand.website or (party.get("contactPoint") or {}).get("url")


class CallSource(_OpenSource):
    """Public bodies that ask for offers: the only customers who want to be contacted by a stranger."""

    name = "ausschreibungen"

    def _calls(self, profile: TargetProfile) -> list[tuple]:
        codes = codes_for(profile.industries, profile.trades)
        found = {}
        for row, place in self._around(profile, "call", "day >= ?", ((date.today() - timedelta(days=self.DAYS)).isoformat(),)):
            if in_trade(row, codes, profile.industries):
                found.setdefault((row["name"], row["title"]), (row, place))
        return list(found.values())

    def _count(self, profile: TargetProfile) -> int:
        return len(self._calls(profile))

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        out = []
        for row, place in self._calls(profile):
            link = NOTICE_PAGE.format(id=row["notice"])
            fresh = 1 - min(_age(row["day"]) / self.DAYS, 1)
            near = 1 - min(place["km"] / max(profile.radius_km, 1), 1)
            occasion = {"kind": "call", "title": row["title"], "day": row["day"], "link": link, "strength": round(0.7 * fresh + 0.3 * near, 3)}
            out.append(
                Candidate(
                    name=buyer_name(row["name"]),
                    city=town(row["city"]),
                    title=None,
                    source=self.name,
                    source_url=link,
                    distance_km=place["km"],
                    raw={"_place": place, "occasion": occasion, "about": row["about"], "notice": row["notice"], "version": row["version"]},
                )
            )
        out.sort(key=lambda c: -c.raw["occasion"]["strength"])
        with ThreadPoolExecutor(max_workers=6) as pool:  # the archive leaves the deadlines out
            list(pool.map(self._deadline, out[: self.MOST]))
        today = date.today().isoformat()
        return [c for c in out if c.raw["occasion"].get("until", today) >= today][:limit]

    DAYS, MOST = 45, 40  # older calls are over; for so many the full notice is read

    def _deadline(self, cand: Candidate) -> None:
        """The deadline and the page with the documents, which only the full notice names."""
        try:
            r = self.client.get(NOTICE.format(id=cand.raw["notice"]), params={"format": "eforms", "noticeVersion": cand.raw["version"]}, timeout=5)
            r.raise_for_status()
            cand.raw["occasion"] |= deadline_in(r.text)
        except httpx.HTTPError as e:
            log.warning("no deadline for %s: %s", cand.source_url, e)


def deadline_in(xml: str) -> dict:
    """Last day for offers (or for applications to take part) and the address of the documents."""
    out: dict = {}
    for tag in ("TenderSubmissionDeadlinePeriod", "ParticipationRequestReceptionPeriod"):
        days = re.findall(rf"<cac:{tag}>.*?<cbc:EndDate>(\d{{4}}-\d\d-\d\d)", xml, re.S)
        if days:
            out["until"] = max(days)
            break
    urls = re.findall(r"<cac:CallForTendersDocumentReference>.*?<cbc:URI>(https?://[^<]+)</cbc:URI>", xml, re.S)
    if urls:
        out["documents"] = urls[0].replace("&amp;", "&")
    return out


class ResearchSource(_OpenSource):
    """Companies and institutes in EU research projects: they develop something, know funding, and look for the next project in time."""

    name = "cordis"
    kind = "projects"

    def _organisations(self, profile: TargetProfile) -> dict[str, list]:
        """Customers are companies. Whoever builds a consortium also wants universities and institutes, or only them."""
        learned = {"Hochschule", "Forschungsinstitut"} & set(profile.industries)
        where = "kind in ('HES','REC')" if learned else "kind in ('PRC','HES','REC')" if profile.mode == "inquiry" else "kind = 'PRC'"
        if profile.small_only and not learned:
            where = "kind = 'PRC' and sme = 1"
        found: dict[str, list] = {}
        for row, place in self._around(profile, "project", where):
            found.setdefault(row["org"], []).append((row, place))
        return found

    def _count(self, profile: TargetProfile) -> int:
        return len(self._organisations(profile))

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        today, out = date.today().isoformat(), []
        for projects in self._organisations(profile).values():
            projects.sort(key=lambda x: (x[0]["end"] >= today, x[0]["role"] == "coordinator", x[0]["money"]), reverse=True)
            row, place = projects[0]
            left = (date.fromisoformat(row["end"]) - date.today()).days
            soon = 1.0 if 0 <= left <= 365 else 0.7 if left > 365 else max(0.5 + left / 1460, 0.0)  # the next project is planned a year ahead
            near = 1 - min(place["km"] / max(profile.radius_km, 1), 1)
            lead = 1.0 if row["role"] == "coordinator" else 0.5
            occasion = {k: row[k] for k in ("title", "acronym", "role", "start", "end")} | {
                "kind": "research",
                "value": row["money"],
                "link": PROJECT_PAGE.format(id=row["id"]),
                "count": len(projects),
                "strength": round(0.5 * soon + 0.2 * lead + 0.1 * min(len(projects) / 3, 1) + 0.2 * near, 3),
            }
            words = "; ".join(dict.fromkeys(x["words"] for x, _ in projects[:5] if x["words"]))
            titles = "; ".join(x["title"] for x, _ in projects[:5])
            out.append(
                Candidate(
                    name=nice_name(row["name"]),
                    city=row["city"],
                    title=None,
                    website=row["url"] or None,
                    source=self.name,
                    source_url=f"{occasion['link']}#{row['org']}",
                    distance_km=place["km"],
                    match="exact",
                    raw={"_place": place, "occasion": occasion, "about": f"{titles}. {words}", "street": row["street"], "postcode": row["postcode"]}
                    | {"city": row["city"], "size": "small" if row["sme"] else ""},
                )
            )
        return sorted(out, key=lambda c: -c.raw["occasion"]["strength"])[:limit]


def town(city: str) -> str:
    """'Jahnstraße 7, Bad Arolsen' and 'Angern OT Bertingen': the town alone."""
    last = city.split(",")[-1] if any(c.isdigit() for c in city.split(",")[0]) else city.split(",")[0]
    return re.sub(r"\s+(?:OT|Ortsteil)\s.*$", "", last).strip()


def buyer_name(name: str) -> str:
    """'Landkreis Kassel - Der Kreisausschuss -' is the Landkreis Kassel."""
    short = re.split(r",? vertreten durch|,? vertr\. d|\s[-–]\s", name)[0].strip(" -–,")
    return short if len(short) > 3 else name


_FORMS = {"gmbh": "GmbH", "mbh": "mbH", "ggmbh": "gGmbH", "ag": "AG", "kg": "KG", "se": "SE", "ug": "UG", "ohg": "OHG", "eg": "eG", "ev": "e.V."}
_FORMS |= {"e.v.": "e.V.", "e.v": "e.V.", "co": "Co.", "co.": "Co.", "gesellschaft": "Gesellschaft", "kgaa": "KGaA", "dr": "Dr."}
_SMALL = {"fuer", "für", "und", "der", "die", "das", "des", "zur", "im", "in", "of", "for", "and", "mit", "von", "zu"}


def nice_name(name: str) -> str:
    """'BLAUDELTA GMBH' becomes 'Blaudelta GmbH'. Names that are written normally stay as they are."""
    name = name.replace("beschraenkt", "beschränkt")
    if name != name.upper():
        return " ".join(_FORMS[w.lower()] if w.lower() in ("gmbh", "mbh", "ggmbh") else w for w in name.split())
    words = []
    for i, w in enumerate(name.split()):
        low = w.lower()
        if low in _FORMS:
            words.append(_FORMS[low])
        elif i and low in _SMALL:
            words.append(low)
        else:
            words.append(w if len(w) <= 3 or any(c.isdigit() for c in w) else "-".join(p.capitalize() for p in w.split("-")))
    return " ".join(words).replace("beschraenkt", "beschränkt")
