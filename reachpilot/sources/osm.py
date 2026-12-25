"""Organisations from OpenStreetMap (Nominatim for the city, Overpass for the places)."""

import hashlib
import json
import logging
import math
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path

import httpx

from reachpilot.embed import fold
from reachpilot.geo import bearing, km_between
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

log = logging.getLogger(__name__)

# folded keyword -> Overpass tag filters
INDUSTRY_TAGS: dict[str, list[str]] = {
    "restaurant": ['["amenity"="restaurant"]'],
    "gastronom": ['["amenity"="restaurant"]', '["amenity"="cafe"]', '["amenity"="bar"]'],
    "cafe": ['["amenity"="cafe"]'],
    "bar": ['["amenity"="bar"]', '["amenity"="pub"]'],
    "hotel": ['["tourism"="hotel"]'],
    "baecker": ['["shop"="bakery"]'],
    "bakery": ['["shop"="bakery"]'],
    "friseur": ['["shop"="hairdresser"]'],
    "hairdresser": ['["shop"="hairdresser"]'],
    "arzt": ['["amenity"="doctors"]'],
    "praxis": ['["amenity"="doctors"]', '["amenity"="dentist"]'],
    "zahnarzt": ['["amenity"="dentist"]'],
    "apothek": ['["amenity"="pharmacy"]'],
    "anwalt": ['["office"="lawyer"]'],
    "kanzlei": ['["office"="lawyer"]', '["office"="tax_advisor"]'],
    "steuer": ['["office"="tax_advisor"]'],
    "immobil": ['["office"="estate_agent"]'],
    "makler": ['["office"="estate_agent"]'],
    "versicher": ['["office"="insurance"]'],
    "software": ['["office"="it"]', '["office"="company"]["name"~"soft",i]'],
    "it": ['["office"="it"]'],
    "werbeagentur": ['["office"="advertising_agency"]'],
    "agentur": ['["office"="advertising_agency"]', '["office"="it"]'],
    "marketing": ['["office"="advertising_agency"]'],
    "fitness": ['["leisure"="fitness_centre"]'],
    "auto": ['["shop"="car"]', '["shop"="car_repair"]'],
    "autoh": ['["shop"="car"]'],
    "werkstatt": ['["shop"="car_repair"]'],
    "aerzt": ['["amenity"="doctors"]'],
    "arztprax": ['["amenity"="doctors"]'],
    "kfz": ['["shop"="car_repair"]'],
    "handwerk": [
        '["craft"~"^(electrician|plumber|hvac|carpenter|joiner|painter|roofer|tiler|floorer|parquet_layer|builder|plasterer|glaziery|'
        'window_construction|metal_construction|tinsmith|scaffolder|insulation|handyman|stove_fitter|yes)$"]'
    ],  # the trades that work on a building: "craft" alone also means breweries, beekeepers and shoemakers
    "fliesenl": ['["craft"="tiler"]', '["craft"~"floorer|builder|yes"]["name"~"fliese",i]', '["shop"="tiles"]'],
    "bodenleg": ['["craft"~"floorer|parquet_layer|carpet_layer"]', '["shop"="flooring"]'],
    "glaser": ['["craft"="glaziery"]'],
    "fensterb": ['["craft"="window_construction"]'],
    "zimmerei": ['["craft"="carpenter"]'],
    "bauuntern": ['["craft"="builder"]', '["office"="construction_company"]'],
    "metallbau": ['["craft"~"metal_construction|blacksmith"]'],
    "geruestbau": ['["craft"="scaffolder"]'],
    "schornstein": ['["craft"="chimney_sweeper"]'],
    "raumausst": ['["craft"="upholsterer"]', '["shop"~"interior_decoration|curtain"]'],
    "steinmetz": ['["craft"="stonemason"]'],
    "schuhmach": ['["craft"="shoemaker"]', '["shop"="shoe_repair"]'],
    "schneider": ['["craft"~"tailor|dressmaker"]', '["shop"="tailor"]'],
    "elektronikr": ['["craft"="electronics_repair"]'],
    "elektri": ['["craft"="electrician"]'],
    "schreiner": ['["craft"~"joiner|carpenter|cabinet_maker"]'],
    "tischler": ['["craft"~"joiner|carpenter|cabinet_maker"]'],
    "event": ['["amenity"="events_venue"]', '["amenity"="nightclub"]'],
    "eventlocation": ['["amenity"="events_venue"]'],
    "location": ['["amenity"="events_venue"]'],
    "partylocation": ['["amenity"="events_venue"]', '["amenity"="nightclub"]'],
    "veranstalt": ['["amenity"="events_venue"]'],
    "club": ['["amenity"="nightclub"]'],
    "sportgesch": ['["shop"="sports"]'],
    "kosmetik": ['["shop"="beauty"]'],
    "supermarkt": ['["shop"="supermarket"]'],
    "blumen": ['["shop"="florist"]'],
    "catering": ['["craft"="caterer"]'],
    "bank": ['["amenity"="bank"]'],
    "physio": ['["healthcare"="physiotherapist"]'],
    "architekt": ['["office"="architect"]'],
    "reisebuero": ['["shop"="travel_agency"]'],
    "fahrschule": ['["amenity"="driving_school"]'],
    "zeitung": ['["office"="newspaper"]'],
    "presse": ['["office"="newspaper"]'],
    "radio": ['["amenity"="studio"]'],
    "bibliothek": ['["amenity"="library"]'],
    "gemeindezentr": ['["amenity"="community_centre"]'],
    "jugendzentr": ['["amenity"="community_centre"]'],
    "schule": ['["amenity"="school"]'],
    "kita": ['["amenity"="kindergarten"]'],
    "pflege": ['["social_facility"~"^(nursing_home|assisted_living|ambulatory_care)$"]'],  # not every youth club
    "einzelhandel": ['["shop"]'],
    "laden": ['["shop"]'],
    "notar": ['["office"="notary"]'],
    "klempner": ['["craft"="plumber"]'],
    "sanitaer": ['["craft"="plumber"]'],
    "heizungsb": ['["craft"="hvac"]'],
    "maler": ['["craft"="painter"]'],
    "dachdeck": ['["craft"~"roofer|tinsmith"]'],
    "gaertner": ['["craft"="gardener"]', '["shop"="garden_centre"]'],
    "schluesseld": ['["craft"~"locksmith|key_cutter"]', '["shop"="locksmith"]'],
    "hausverwalt": ['["office"="property_management"]'],
    "umzugsfirm": ['["office"="moving_company"]'],
    "energieberat": ['["office"~"energy_consultant|energy_supplier"]'],
    "psychotherap": ['["healthcare"="psychotherapist"]'],
    "hebamme": ['["healthcare"="midwife"]'],
    "tierarzt": ['["amenity"="veterinary"]'],
    "krankenh": ['["amenity"="hospital"]'],
    "fotograf": ['["craft"="photographer"]', '["shop"~"^photo"]'],
    "ferienwohn": ['["tourism"~"apartment|guest_house"]'],
    "jugendherb": ['["tourism"="hostel"]'],
    "schwimmb": ['["leisure"="water_park"]', '["leisure"="sports_centre"]["sport"="swimming"]'],
    "museum": ['["tourism"="museum"]'],
    "unternehmensb": ['["office"="consulting"]'],
    "coworking": ['["office"="coworking"]', '["amenity"="coworking_space"]'],
    "galerie": ['["tourism"="gallery"]', '["shop"="art"]'],
    "verlag": ['["office"="publisher"]', '["office"]["name"~"verlag",i]'],
    "buchhandl": ['["shop"="books"]'],
    "theater": ['["amenity"="theatre"]'],
    "hersteller": ['["man_made"="works"]'],
    "grosshandel": ['["shop"="wholesale"]', '["wholesale"]'],
    "behoerde": ['["office"="government"]', '["amenity"="townhall"]'],
    "stiftung": ['["office"="foundation"]'],
    "hofladen": ['["shop"="farm"]'],
    "druckerei": ['["craft"="printer"]', '["shop"~"copyshop|printing"]'],
    "reinigung": ['["craft"="cleaning"]', '["shop"="dry_cleaning"]'],
    "spedition": ['["office"~"logistics|courier"]'],
    "hochschul": ['["amenity"~"university|college"]'],
    "forschungs": ['["office"="research"]', '["amenity"="research_institute"]'],
    "personalverm": ['["office"="employment_agency"]'],
    "kirche": ['["amenity"="place_of_worship"]'],
    "sporthalle": ['["leisure"="sports_hall"]'],
    "sportverein": ['["club"="sport"]'],
    "verein": ['["club"]', '["office"="association"]'],
    "spielelad": ['["shop"="games"]'],
    "musikschul": ['["amenity"="music_school"]'],
    "tanzschul": ['["amenity"="dancing_school"]', '["leisure"="dance"]'],
    "sprachschul": ['["amenity"="language_school"]'],
    "nachhilfe": ['["office"="tutoring"]', '["amenity"="prep_school"]'],
    "ingenieur": ['["office"="engineer"]'],
    "fahrradl": ['["shop"="bicycle"]'],
    "optiker": ['["shop"="optician"]'],
    "uebersetzung": ['["office"="translator"]'],
    "tierheim": ['["amenity"="animal_shelter"]'],
    "bestatt": ['["shop"="funeral_directors"]'],
    "hundesch": ['["amenity"="animal_training"]'],
    "tierpens": ['["amenity"="animal_boarding"]'],
    "hundesal": ['["shop"="pet_grooming"]'],
    "zoohandl": ['["shop"="pet"]'],
    "waescher": ['["shop"~"laundry|dry_cleaning"]'],
    "wertstoff": ['["amenity"="recycling"]["recycling_type"="centre"]', '["amenity"="waste_transfer_station"]'],
    "secondh": ['["shop"~"second_hand|charity|antiques"]'],
    "autoverm": ['["amenity"="car_rental"]'],
    "werkzeugv": ['["shop"~"tool_hire|rental"]'],
    "fahrradv": ['["amenity"="bicycle_rental"]'],
    "bootsv": ['["amenity"="boat_rental"]'],
    "beratungsst": ['["social_facility"="outreach"]', '["healthcare"="counselling"]', '["office"="charity"]'],
    "zoo": ['["tourism"="zoo"]'],
    "freizeitp": ['["tourism"="theme_park"]'],
    "kino": ['["amenity"="cinema"]'],
    "escape": ['["leisure"="escape_game"]'],
    "bowling": ['["leisure"="bowling_alley"]'],
    "kletter": ['["sport"="climbing"]', '["leisure"="sports_centre"]["sport"~"climbing",i]'],
    "yogast": ['["sport"="yoga"]'],
    "reitst": ['["leisure"="horse_riding"]', '["sport"="equestrian"]'],
    "kampfsp": ['["sport"~"martial_arts|judo|karate|boxing"]', '["amenity"="dojo"]'],
    "camping": ['["tourism"="camp_site"]'],
    "moebel": ['["shop"~"furniture|kitchen|bed"]'],
    "modeg": ['["shop"~"clothes|shoes|boutique"]'],
    "weinhandl": ['["shop"="wine"]'],
    "spielzeug": ['["shop"="toys"]'],
    "musikg": ['["shop"="musical_instrument"]'],
    "baumarkt": ['["shop"~"doityourself|hardware"]'],
    "juwelier": ['["shop"~"jewelry|watches"]'],
    "investor": ['["office"]["name"~"ventures|capital|beteiligung|invest",i]', '["office"="financial"]'],
}


# The same kind of place is often mapped in a second way. Without these every third dentist or guest house stays unseen.
ALSO: dict[str, list[str]] = {
    "hotel": ['["tourism"~"guest_house|motel"]'],
    "cafe": ['["shop"~"coffee|pastry"]["name"~"caf",i]'],
    "baecker": ['["shop"~"pastry|confectionery"]'],
    "arztprax": ['["healthcare"~"doctor|clinic|centre"]'],
    "zahnarzt": ['["healthcare"="dentist"]'],
    "apothek": ['["healthcare"="pharmacy"]'],
    "physio": ['["healthcare"~"physio",i]', '["healthcare"]["name"~"physio",i]', '["office"]["name"~"physio",i]'],
    "psychotherap": ['["healthcare"~"psycho",i]', '["healthcare"]["name"~"psychother",i]'],
    "hebamme": ['["healthcare"]["name"~"hebamme",i]'],
    "tierarzt": ['["healthcare"="veterinary"]'],
    "krankenh": ['["healthcare"="hospital"]', '["amenity"="clinic"]'],
    "pflege": ['["amenity"="nursing_home"]', '["healthcare"~"nurse|home_care"]', '["office"]["name"~"pflegedienst",i]'],
    "fitness": ['["leisure"="sports_centre"]["sport"~"fitness",i]'],
    "yogast": ['["leisure"~"fitness_centre|sports_centre"]["name"~"yoga",i]', '["shop"]["name"~"yoga",i]'],
    "kosmetik": ['["shop"~"cosmetics|massage"]', '["leisure"="spa"]'],
    "software": ['["office"~"software|telecommunication"]', '["office"]["name"~"software|informatik|digital",i]'],
    "werbeagentur": ['["office"~"graphic_design|marketing|web_design"]', '["office"]["name"~"werbe|agentur|design",i]'],
    "elektri": ['["shop"~"electrical|electronics"]["name"~"elektro",i]', '["office"="company"]["name"~"elektro",i]'],
    "klempner": ['["craft"~"hvac|heating_engineer"]["name"~"sanit|bad",i]', '["shop"~"bathroom_furnishing|plumbing"]'],
    "heizungsb": ['["craft"~"heating_engineer|plumber"]', '["office"="company"]["name"~"heizung",i]'],
    "maler": ['["craft"~"plasterer|paperhanger"]', '["shop"="paint"]'],
    "dachdeck": ['["office"="company"]["name"~"dach|bedachung",i]'],
    "schreiner": ['["shop"~"furniture|kitchen"]["name"~"schreiner|tischler",i]'],
    "bauuntern": ['["office"="company"]["name"~"bau",i]', '["craft"~"bricklayer|concrete"]'],
    "gaertner": ['["craft"~"landscap|tree",i]', '["office"="company"]["name"~"garten",i]'],
    "architekt": ['["office"="company"]["name"~"architekt",i]'],
    "anwalt": ['["office"]["name"~"rechtsanw",i]'],
    "steuer": ['["office"~"accountant|tax",i]', '["office"]["name"~"steuerber",i]'],
    "unternehmensb": ['["office"]["name"~"consult|unternehmensberat",i]'],
    "immobil": ['["office"]["name"~"immobil",i]'],
    "eventlocation": ['["amenity"~"conference_centre|exhibition_centre"]', '["building"]["name"~"festsaal|eventhalle",i]'],
    "catering": ['["shop"]["name"~"catering|partyservice",i]', '["office"]["name"~"catering",i]'],
    "kita": ['["amenity"="childcare"]'],
    "musikschul": ['["amenity"~"school|prep_school"]["name"~"musikschul",i]'],
    "tanzschul": ['["leisure"]["name"~"tanzschul|tanzstudio",i]'],
    "hersteller": ['["industrial"="factory"]', '["office"="company"]["name"~"fabrik|werk|maschinen|technik",i]'],
    "fotograf": ['["shop"~"photo",i]["name"~"foto|photo",i]', '["office"="photographer"]'],
    "reinigung": ['["office"="company"]["name"~"reinigung|cleaning",i]'],
    "umzugsfirm": ['["office"="company"]["name"~"umz[uü]g",i]', '["shop"="storage_rental"]'],
    "hausverwalt": ['["office"]["name"~"hausverwalt",i]'],
    "druckerei": ['["craft"="print_shop"]', '["shop"~"copyshop|printer",i]'],
    "sportverein": ['["club"]["sport"]', '["leisure"="sports_centre"]["name"~"verein|e.v|sv |tv |tsv",i]'],
    "werkstatt": ['["shop"~"tyres|car_parts"]["name"~"werkstatt|service",i]'],
    "fahrradl": ['["craft"="bicycle_repair"]', '["service:bicycle:repair"="yes"]["name"]'],
}
for _kind, _more in ALSO.items():
    INDUSTRY_TAGS[_kind] = [*INDUSTRY_TAGS[_kind], *(x for x in _more if x not in INDUSTRY_TAGS[_kind])]


# Names offered in the form. Each one leads to real map categories (checked by a test).
INDUSTRY_NAMES = (
    "Restaurant",
    "Cafe",
    "Bar",
    "Hotel",
    "Bäckerei",
    "Catering",
    "Friseur",
    "Kosmetikstudio",
    "Fitnessstudio",
    "Arztpraxis",
    "Zahnarzt",
    "Physiotherapie",
    "Apotheke",
    "Pflegeeinrichtung",
    "Anwalt",
    "Steuerberater",
    "Architekt",
    "Immobilienmakler",
    "Versicherung",
    "Bank",
    "Software",
    "Werbeagentur",
    "Autohaus",
    "Werkstatt",
    "Fahrschule",
    "Handwerk",
    "Elektriker",
    "Schreiner",
    "Einzelhandel",
    "Supermarkt",
    "Sportgeschäft",
    "Blumenladen",
    "Reisebüro",
    "Eventlocation",
    "Club",
    "Schule",
    "Kita",
    "Zeitung",
    "Radio",
    "Bibliothek",
    "Gemeindezentrum",
    "Notar",
    "Klempner",
    "Heizungsbau",
    "Maler",
    "Dachdecker",
    "Fliesenleger",
    "Bodenleger",
    "Glaser",
    "Fensterbau",
    "Zimmerei",
    "Bauunternehmen",
    "Metallbau",
    "Gerüstbau",
    "Schornsteinfeger",
    "Raumausstatter",
    "Steinmetz",
    "Schuhmacher",
    "Schneider",
    "Elektronikreparatur",
    "Gärtner",
    "Schlüsseldienst",
    "Hausverwaltung",
    "Umzugsfirma",
    "Energieberatung",
    "Psychotherapie",
    "Hebamme",
    "Tierarzt",
    "Krankenhaus",
    "Fotograf",
    "Ferienwohnung",
    "Jugendherberge",
    "Schwimmbad",
    "Museum",
    "Unternehmensberatung",
    "Coworking",
    "Galerie",
    "Verlag",
    "Buchhandlung",
    "Theater",
    "Hersteller",
    "Großhandel",
    "Behörde",
    "Stiftung",
    "Hofladen",
    "Druckerei",
    "Reinigung",
    "Spedition",
    "Hochschule",
    "Forschungsinstitut",
    "Personalvermittlung",
    "Kirche",
    "Sporthalle",
    "Sportverein",
    "Verein",
    "Spieleladen",
    "Musikschule",
    "Tanzschule",
    "Sprachschule",
    "Nachhilfe",
    "Ingenieurbüro",
    "Fahrradladen",
    "Optiker",
    "Übersetzungsbüro",
    "Tierheim",
    "Investor",
    "Bestatter",
    "Hundeschule",
    "Tierpension",
    "Hundesalon",
    "Zoohandlung",
    "Wäscherei",
    "Wertstoffhof",
    "Secondhand",
    "Autovermietung",
    "Werkzeugverleih",
    "Fahrradverleih",
    "Bootsverleih",
    "Beratungsstelle",
    "Zoo",
    "Freizeitpark",
    "Kino",
    "Escape-Room",
    "Bowlingbahn",
    "Kletterhalle",
    "Yogastudio",
    "Reitstall",
    "Kampfsportschule",
    "Campingplatz",
    "Möbelhaus",
    "Modegeschäft",
    "Weinhandlung",
    "Spielzeugladen",
    "Musikgeschäft",
    "Baumarkt",
    "Juwelier",
)


def is_known_industry(name: str) -> bool:
    words = fold(name).replace("/", " ").replace("-", " ").split()
    return any(_matches(w, key) for w in words for key in INDUSTRY_TAGS)


def _matches(word: str, key: str) -> bool:
    """Short keys need the whole word: 'it' must not match 'italienisch', nor 'bar' 'barbershop'."""
    word = word.replace("laeden", "laden").replace("haeuser", "haus")
    return word in {key, key + "s", key + "n", key + "en"} if len(key) <= 4 else word.startswith(key)


def osm_filters(industries: list[str], keywords: list[str]) -> list[str]:
    filters: list[str] = []
    for ind in industries:
        f = fold(ind)
        for key, tags in INDUSTRY_TAGS.items():
            words = f.replace("/", " ").replace("-", " ").split()
            if any(_matches(w, key) for w in words):
                filters += [t for t in tags if t not in filters]
    if not filters:  # unknown industry: search names of offices/shops/companies
        for kw in (industries or keywords)[:3]:
            safe = re.sub(r"[^\w \-]", ".", kw)
            for base in ('["office"]', '["shop"]', '["craft"]'):
                filters.append(f'{base}["name"~"{safe}",i]')
    return filters


def single_tags(filters: list[str]) -> list[tuple[str, str]]:
    """The address search knows only one value at a time: 'craft ~ roofer|tinsmith' becomes two questions."""
    out: list[tuple[str, str]] = []
    for f in filters:
        if m := re.fullmatch(r'\["([\w:]+)"(?:=|~)"\^?\(?([\w:|]+)\)?\$?"\]', f):
            out += [(m[1], v) for v in m[2].split("|")]
        elif f == '["shop"]':
            out += [("shop", v) for v in ("gift", "interior_decoration", "clothes", "books")]
    return list(dict.fromkeys(out))


class OSMSource:
    name = "openstreetmap"
    NOMINATIM = "https://nominatim.openstreetmap.org/search"
    REVERSE = "https://nominatim.openstreetmap.org/reverse"
    OVERPASS = "https://overpass-api.de/api/interpreter"
    gap_s = 1.1  # the public server allows one request per second
    pauses = (5, 15, 30)  # seconds between attempts

    KEEP_DAYS, KEEP_FILES = 7, 60  # shops do not move every week, and the public map server is often slow

    def __init__(self, client: httpx.Client, user_agent: str, cache: Path | None = None) -> None:
        """cache: folder for answers of the map server. A repeated search then starts at once and spares the server."""
        self.client, self.headers, self.cache = client, {"User-Agent": user_agent}, cache
        self._turn, self._next = threading.Lock(), 0.0
        self._busy: dict[str, threading.Lock] = {}

    def _kept(self, question: str, ask: Callable[[], list]) -> list:
        """The answer from the folder, or a new one. Two threads with the same question share one request."""
        if self.cache is None:
            return ask()
        name = hashlib.sha256(question.encode()).hexdigest()[:24]
        file = self.cache / f"{name}.json"
        with self._busy.setdefault(name, threading.Lock()):
            try:
                if time.time() - file.stat().st_mtime < self.KEEP_DAYS * 86400:
                    return json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            answer = ask()
            if answer:  # nothing found can also mean a hiccup of the server
                try:
                    self.cache.mkdir(parents=True, exist_ok=True)
                    part = file.with_suffix(".part")
                    part.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
                    part.replace(file)
                    for old in sorted(self.cache.glob("*.json"), key=lambda f: -f.stat().st_mtime)[self.KEEP_FILES :]:
                        old.unlink(missing_ok=True)
                except OSError as e:
                    log.warning("map cache not written: %s", e)
            return answer

    def warm(self, profile: TargetProfile) -> None:
        """Asks the map while the user still checks the form. Only the place and the kind of business are sent, as in the search itself."""
        for region in profile.regions[:3]:
            self._elements(region, profile)

    def is_town(self, name: str) -> bool:
        """'in Teilzeit' names no town, 'in Freiburg' does. The answer is kept and used again by the search."""
        try:
            self._geocode(name)
            hits = self._kept(f"place {name}", list)
        except ValueError:
            return False
        except httpx.HTTPError:
            return True  # without the map the user decides in the form
        return hits[0].get("class") in ("place", "boundary", None)

    def _geocode(self, place: str) -> tuple[float, float]:
        def ask() -> list:
            r = self.client.get(self.NOMINATIM, params={"q": place, "format": "json", "limit": "1"}, headers=self.headers, timeout=30)
            r.raise_for_status()
            return r.json()

        hits = self._kept(f"place {place}", ask)
        if not hits:
            raise ValueError(f"Ort nicht gefunden: {place}")
        return float(hits[0]["lat"]), float(hits[0]["lon"])

    def position(self, place: str) -> tuple[float, float] | None:
        """Where a town lies, for sources that have no map of their own."""
        try:
            return self._geocode(place)
        except (httpx.HTTPError, ValueError):
            return None

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        if not profile.regions:
            raise ValueError("Kein Ort angegeben")
        found: dict[str, Candidate] = {}
        for region in profile.regions[:3]:
            for c in self._search_place(region, profile):
                old = found.get(c.source_url)
                if old is None or (c.distance_km or 0) < (old.distance_km or 0):
                    found[c.source_url] = c
        return sorted(found.values(), key=lambda c: c.distance_km or 0)[:limit]

    def locate(self, cand: Candidate) -> str:
        """The address at the position on the map, for entries that do not carry one. At most one request per second."""
        place = cand.raw.get("_place") or {}
        if "lat" not in place:
            return ""
        with self._turn:
            time.sleep(max(0.0, self._next - time.monotonic()))
            self._next = time.monotonic() + self.gap_s
            try:
                r = self.client.get(
                    self.REVERSE, params={"lat": place["lat"], "lon": place["lon"], "format": "json", "zoom": "18"}, headers=self.headers, timeout=10
                )
                r.raise_for_status()
                a = r.json().get("address") or {}
            except (httpx.HTTPError, ValueError):
                return ""
        town = next((a[k] for k in ("city", "town", "village", "municipality") if a.get(k)), "")
        return (
            f"{a['road']} {a['house_number']}, {a['postcode']} {town}"
            if a.get("road") and a.get("house_number") and a.get("postcode") and town
            else ""
        )

    def _overpass(self, query: str) -> httpx.Response:
        """The public server is often busy for a moment (429, 502, 504): wait and try again before giving up."""
        for pause in (*self.pauses, None):
            r = self.client.post(self.OVERPASS, data={"data": query}, headers=self.headers, timeout=90)
            if pause is None or (r.status_code != 429 and r.status_code < 500):
                break
            time.sleep(pause)
        r.raise_for_status()
        return r

    def search_quick(self, profile: TargetProfile, limit: int, patience: float = 2.5) -> list[Candidate]:
        """The full map if it answers in time. Otherwise a smaller selection at once, while the full answer is kept for the next search."""
        answer: Future[list[Candidate]] = Future()

        def ask() -> None:
            try:
                answer.set_result(self.search(profile, limit))
            except BaseException as e:
                answer.set_exception(e)

        threading.Thread(target=ask, daemon=True).start()
        try:
            return answer.result(timeout=patience)
        except Exception as e:  # too slow or too busy
            log.info("map not ready: %s", type(e).__name__)
        found: dict[str, Candidate] = {}
        for region in profile.regions[:2]:
            for c in self._selection(region, profile):
                found.setdefault(c.source_url, c)
        if len(found) < 5:  # a rare trade: worth a few more seconds, but nobody waits for a minute
            try:
                return answer.result(timeout=4 if found else 11)
            except TimeoutError:
                if not found:
                    raise TimeoutError("die Karte antwortet gerade nicht, versuch es in einer Minute noch einmal") from None
            except Exception as e:
                if not found:
                    raise
                log.info("map gave up: %s", e)
        return sorted(found.values(), key=lambda c: c.distance_km or 0)[:limit]

    def _selection(self, region: str, profile: TargetProfile) -> list[Candidate]:
        """Up to 40 places per kind from the address search, which answers within a second."""
        lat, lon = self._geocode(region)
        elements: list[dict] = []
        wide = min(profile.radius_km, 25)  # a box around the place itself: with its name alone Freiburg in Switzerland answers too
        north, east = wide / 111, wide / (111 * math.cos(math.radians(lat)))
        box = f"{lon - east:.4f},{lat + north:.4f},{lon + east:.4f},{lat - north:.4f}"
        for key, value in single_tags(osm_filters(profile.industries, profile.keywords))[:4]:
            with self._turn:
                time.sleep(max(0.0, self._next - time.monotonic()))
                self._next = time.monotonic() + self.gap_s
                ask = {"q": f"[{key}={value}]", "viewbox": box, "bounded": "1", "limit": "40"}
                ask |= {"format": "jsonv2", "extratags": "1", "addressdetails": "1"}
                try:
                    r = self.client.get(self.NOMINATIM, params=ask, headers=self.headers, timeout=8)
                    r.raise_for_status()
                    hits = r.json()
                except (httpx.HTTPError, ValueError) as e:
                    log.warning("selection failed: %s", e)
                    continue
            for x in hits:
                a = x.get("address") or {}
                town = next((a[k] for k in ("city", "town", "village", "municipality") if a.get(k)), "")
                tags = {
                    "addr:street": a.get("road"),
                    "addr:housenumber": a.get("house_number"),
                    "addr:postcode": a.get("postcode"),
                    "addr:city": town,
                }
                tags = {k: v for k, v in tags.items() if v} | (x.get("extratags") or {}) | {"name": x.get("name") or "", "_partial": "yes"}
                if x.get("osm_type") and "lat" in x:
                    elements.append({"type": x["osm_type"], "id": x["osm_id"], "lat": float(x["lat"]), "lon": float(x["lon"]), "tags": tags})
        return [c for c in self._candidates(region, profile, lat, lon, elements) if (c.distance_km or 0) <= profile.radius_km]

    def _elements(self, region: str, profile: TargetProfile) -> tuple[float, float, list[dict]]:
        lat, lon = self._geocode(region)
        radius_m = min(profile.radius_km, 50) * 1000
        body = "".join(f"nwr{f}(around:{radius_m},{lat},{lon});" for f in osm_filters(profile.industries, profile.keywords))
        query = f"[out:json][timeout:60];({body});out center tags;"
        return lat, lon, self._kept(query, lambda: self._overpass(query).json().get("elements", []))

    def _search_place(self, region: str, profile: TargetProfile) -> list[Candidate]:
        return self._candidates(region, profile, *self._elements(region, profile))

    def _candidates(self, region: str, profile: TargetProfile, lat: float, lon: float, elements: list[dict]) -> list[Candidate]:
        certain = any(is_known_industry(i) for i in profile.industries)
        out: list[Candidate] = []
        for el in elements:
            tags = el.get("tags", {})
            if not tags.get("name"):
                continue
            pos = el if "lat" in el else el.get("center") or {}
            km = round(km_between(lat, lon, pos["lat"], pos["lon"]), 1) if "lat" in pos else None
            place = {}
            if km is not None:
                place = {"km": km, "deg": bearing(lat, lon, pos["lat"], pos["lon"]), "from": region, "lat": pos["lat"], "lon": pos["lon"]}
            out.append(
                Candidate(
                    name=tags["name"],
                    city=tags.get("addr:city", ""),
                    website=tags.get("website") or tags.get("contact:website"),
                    email=tags.get("email") or tags.get("contact:email"),
                    phone=tags.get("phone") or tags.get("contact:phone"),
                    source=self.name,
                    source_url=f"https://www.openstreetmap.org/{el['type']}/{el['id']}",
                    distance_km=km,
                    match="exact" if certain else "",
                    raw=tags | ({"_place": place} if place else {}),
                )
            )
        return out
