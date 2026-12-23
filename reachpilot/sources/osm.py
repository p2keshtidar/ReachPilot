"""Organisations from OpenStreetMap (Nominatim for the city, Overpass for the places)."""

import math
import re
import time

import httpx

from reachpilot.embed import fold
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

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
    "handwerk": ['["craft"]'],
    "elektri": ['["craft"="electrician"]'],
    "schreiner": ['["craft"="carpenter"]'],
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
    "pflege": ['["amenity"="social_facility"]'],
    "einzelhandel": ['["shop"]'],
    "laden": ['["shop"]'],
}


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
)


def is_known_industry(name: str) -> bool:
    words = fold(name).replace("/", " ").replace("-", " ").split()
    return any(_matches(w, key) for w in words for key in INDUSTRY_TAGS)


def _matches(word: str, key: str) -> bool:
    """Short keys need the whole word: 'it' must not match 'italienisch', nor 'bar' 'barbershop'."""
    return word in {key, key + "s", key + "n", key + "en"} if len(key) <= 4 else word.startswith(key)


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371 * math.hypot(x, math.radians(lat2 - lat1))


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


class OSMSource:
    name = "openstreetmap"
    NOMINATIM = "https://nominatim.openstreetmap.org/search"
    OVERPASS = "https://overpass-api.de/api/interpreter"
    pauses = (5, 15, 30)  # seconds between attempts

    def __init__(self, client: httpx.Client, user_agent: str) -> None:
        self.client, self.headers = client, {"User-Agent": user_agent}

    def _geocode(self, place: str) -> tuple[float, float]:
        r = self.client.get(self.NOMINATIM, params={"q": place, "format": "json", "limit": "1"}, headers=self.headers, timeout=30)
        r.raise_for_status()
        hits = r.json()
        if not hits:
            raise ValueError(f"Ort nicht gefunden: {place}")
        return float(hits[0]["lat"]), float(hits[0]["lon"])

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

    def _overpass(self, query: str) -> httpx.Response:
        """The public server is often busy for a moment (429, 502, 504): wait and try again before giving up."""
        for pause in (*self.pauses, None):
            r = self.client.post(self.OVERPASS, data={"data": query}, headers=self.headers, timeout=90)
            if pause is None or (r.status_code != 429 and r.status_code < 500):
                break
            time.sleep(pause)
        r.raise_for_status()
        return r

    def _search_place(self, region: str, profile: TargetProfile) -> list[Candidate]:
        lat, lon = self._geocode(region)
        radius_m = min(profile.radius_km, 50) * 1000
        body = "".join(f"nwr{f}(around:{radius_m},{lat},{lon});" for f in osm_filters(profile.industries, profile.keywords))
        query = f"[out:json][timeout:60];({body});out center tags;"
        r = self._overpass(query)
        certain = any(is_known_industry(i) for i in profile.industries)
        out: list[Candidate] = []
        for el in r.json().get("elements", []):
            tags = el.get("tags", {})
            if not tags.get("name"):
                continue
            pos = el if "lat" in el else el.get("center") or {}
            out.append(
                Candidate(
                    name=tags["name"],
                    city=tags.get("addr:city", ""),
                    website=tags.get("website") or tags.get("contact:website"),
                    email=tags.get("email") or tags.get("contact:email"),
                    phone=tags.get("phone") or tags.get("contact:phone"),
                    source=self.name,
                    source_url=f"https://www.openstreetmap.org/{el['type']}/{el['id']}",
                    distance_km=round(_km(lat, lon, pos["lat"], pos["lon"]), 1) if "lat" in pos else None,
                    match="exact" if certain else "",
                    raw=tags,
                )
            )
        return out
