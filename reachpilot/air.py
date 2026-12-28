"""The town from above as it really looks. The survey offices of all sixteen states give their aerial photos away as open data, twenty centimetres
to a pixel, and so do Austria and Switzerland. No account and no key. An office learns which square of the map is looked at, nothing else.

Outside of its own state an office answers with white paper. At a border the page therefore lays the photos of two offices on top of each other."""

import math
import threading
import time
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import httpx

from reachpilot.geo import _codes, km_between

LEVELS = range(13, 20)  # a square of level 14 is about one and a half kilometres wide, one of level 17 about two hundred metres
SIDE = 768
KEEP_DAYS, MOST_FILES, MOST_BYTES = 90, 2500, 4_000_000
ROUND = 20037508.342789244  # half the way around the earth, in the metres of the map


@dataclass(frozen=True)
class Office:
    by: str  # how it wants to be named
    address: str
    layer: str = ""

    def url(self, z: int, x: int, y: int) -> str:
        if not self.layer:
            return self.address.format(z=z, x=x, y=y)
        side = 2 * ROUND / 2**z
        west, north = x * side - ROUND, ROUND - y * side
        return (
            f"{self.address}?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS={self.layer}&STYLES=&CRS=EPSG:3857&FORMAT=image/jpeg"
            f"&BBOX={west:.3f},{north - side:.3f},{west + side:.3f},{north:.3f}&WIDTH={SIDE}&HEIGHT={SIDE}"
        )


OFFICES = {
    "bw": Office("LGL-BW ({year}), dl-de/by-2-0", "https://owsproxy.lgl-bw.de/owsproxy/ows/WMS_LGL-BW_ATKIS_DOP_20_C", "IMAGES_DOP_20_RGB"),
    "by": Office("Bayerische Vermessungsverwaltung, CC BY 4.0", "https://geoservices.bayern.de/od/wms/dop/v1/dop20", "by_dop20c"),
    "bb": Office("© GeoBasis-DE/LGB, © Geoportal Berlin, dl-de/by-2-0", "https://isk.geobasis-bb.de/mapproxy/dop20c/service/wms", "bebb_dop20c"),
    "hb": Office("Landesamt GeoInformation Bremen, CC BY 4.0", "https://geodienste.bremen.de/wms_dop20_2023", "DOP20_2023_HB,DOP20_2023_BHV"),
    "hh": Office(
        "Freie und Hansestadt Hamburg, Landesbetrieb Geoinformation und Vermessung (LGV), dl-de/by-2-0",
        "https://geodienste.hamburg.de/wms_dop_zeitreihe_unbelaubt",
        "dop_zeitreihe_unbelaubt",
    ),
    "he": Office("Geobasisdaten © HVBG", "https://www.gds-srv.hessen.de/cgi-bin/lika-services/ogc-free-images.ows", "he_dop_rgb"),
    "mv": Office("© GeoBasis-DE/M-V {year}, CC BY 4.0", "https://www.geodaten-mv.de/dienste/adv_dop", "mv_dop"),
    "ni": Office("LGLN ({year}), CC BY 4.0", "https://opendata.lgln.niedersachsen.de/doorman/noauth/dop_wms", "ni_dop20"),
    "nw": Office("Geobasis NRW, dl-de/zero-2-0", "https://www.wms.nrw.de/geobasis/wms_nw_dop", "nw_dop_rgb"),
    "rp": Office(
        "© GeoBasis-DE / LVermGeoRP ({year}), dl-de/by-2-0, www.lvermgeo.rlp.de", "https://geo4.service24.rlp.de/wms/rp_dop20.fcgi", "rp_dop20"
    ),
    "sl": Office("© LVGL Saarland, dl-de/by-2-0", "https://geoportal.saarland.de/freewms/truedop", "sl_dop20_rgb"),
    "sn": Office("GeoSN, dl-de/by-2-0", "https://geodienste.sachsen.de/wms_geosn_dop-rgb/guest", "sn_dop_020"),
    "st": Office(
        "© GeoBasis-DE / LVermGeo LSA, dl-de/by-2-0",
        "https://www.geodatenportal.sachsen-anhalt.de/wss/service/ST_LVermGeo_DOP_WMS_OpenData/guest",
        "lsa_lvermgeo_dop20_2",
    ),
    "sh": Office("© GeoBasis-DE/LVermGeo SH/CC BY 4.0", "https://dienste.gdi-sh.de/WMS_SH_DOP20col_OpenGBD", "sh_dop20_rgb"),
    "th": Office("© GDI-Th, CC BY 4.0", "https://www.geoproxy.geoportal-th.de/geoproxy/services/DOP", "th_dop"),
    "at": Office("basemap.at, CC BY 4.0", "https://mapsneu.wien.gv.at/basemap/bmaporthofoto30cm/normal/google3857/{z}/{y}/{x}.jpeg"),
    "ch": Office("© swisstopo", "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg"),
}
# Which state a postal code lies in, as far as whole blocks go. 694 of 700 codes picked at random were right, the others lie at a border.
_STATES = """
sn 01067-01936 02601-02999 04103-04579 04641-04889 08056-09669
bb 01945-01998 03042-03253 04891-04938 10115-14712 14723-16949 17258-17291 17326-17326 17335-17335 17337-17337 19307-19356
st 06108-06548 06600-06928 14715-14715 29401-29416 38481-38489 38801-39649
th 04581-04639 06551-06578 07318-07989 36401-36469 37301-37359 96501-96529 98501-99998
mv 17033-17256 17301-17325 17327-17334 17336-17336 17348-19306 19357-19417 23921-23999
hh 20038-21170 22001-22111 22115-22143 22147-22769 27499-27499
sh 21465-21521 21524-21529 22113-22113 22145-22145 22801-22969 23538-23919 24103-25999 27498-27498
hb 27501-27580 28001-28779
ni 21202-21449 21522-21522 21601-21789 26121-27478 27607-27809 28784-29399 29431-31868 34331-34355 37001-37194 37197-37199 37401-37649
ni 37689-37691 37697-38479 38501-38729 48442-48465 48478-48480 48486-48488 48497-48531 49001-49459 49551-49849
nw 32001-33829 34401-34439 37651-37688 37692-37696 40001-48432 48466-48477 48481-48485 48489-48496 48541-48739 49461-49549 50101-51597
nw 51601-53359 53581-53604 53621-53949 57001-57489 58001-59966
he 34001-34329 34356-34399 34441-36399 37195-37195 37201-37299 55240-55252 59969-63699 63776-63776 64201-64753 64755-65325 65331-65388
he 65392-65556 65583-65620 65627-65627 65701-65936 68501-68519 68601-68649 69235-69239 69430-69434 69479-69488 69503-69509 69515-69518
rp 51598-51598 53401-53579 53614-53619 54181-55239 55253-56869 57501-57648 65326-65326 65391-65391 65558-65582 65621-65626 65629-65629
rp 66461-66509 66841-67829 76711-76891
bw 63928-63928 64754-64754 68001-68312 68520-68549 68701-69234 69240-69429 69435-69469 69489-69502 69510-69514 70001-74592 74595-76709
bw 77601-79879 88001-88099 88147-88147 88181-89198 89501-89619 97861-97877 97893-97895 97900-97900 97911-97999
by 63701-63774 63777-63927 63929-63939 74594-74594 80001-87789 88101-88146 88148-88179 89201-89449 90001-96489 97001-97859 97888-97892
by 97896-97896 97901-97909
sl 66001-66459 66511-66839
"""


@lru_cache(maxsize=1)
def _blocks() -> list[tuple[int, int, str]]:
    return sorted(
        (int(first), int(last), state)
        for state, *blocks in (line.split() for line in _STATES.strip().splitlines())
        for first, last in (block.split("-") for block in blocks)
    )


@lru_cache(maxsize=20000)
def _state(land: str, code: str) -> str:
    if land != "DE":
        return land.lower()
    n = int(code)
    return min(_blocks(), key=lambda b: 0 if b[0] <= n <= b[1] else min(abs(b[0] - n), abs(b[1] - n)))[2]


@lru_cache(maxsize=1)
def _reach() -> dict[str, tuple[float, float, float, float]]:
    """How far every state goes: south, north, west, east. A bank in Frankfurt can have a postal code of its own from Hamburg."""
    of: dict[str, tuple[list[float], list[float]]] = {}
    for key, (lat, lon, _) in _codes()[0].items():
        for values, v in zip(of.setdefault(_state(*key), ([], [])), (lat, lon), strict=True):
            values.append(v)
    ends = {state: [sorted(v)[round((len(v) - 1) * share)] for v in both for share in (0.02, 0.98)] for state, both in of.items()}
    return {state: (s - 0.25, n + 0.25, w - 0.35, e + 0.35) for state, (s, n, w, e) in ends.items()}


@lru_cache(maxsize=4000)
def offices(x: int, y: int) -> tuple[str, ...]:
    """Who has photographed a square of level 14, the most likely one first. Somebody else is asked only if a photo has white spots."""
    n = 2**14
    lat, lon = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 0.5) / n)))), (x + 0.5) / n * 360 - 180
    near = sorted((km_between(lat, lon, *p[:2]), key) for key, p in _codes()[0].items() if abs(p[0] - lat) < 0.25 and abs(p[1] - lon) < 0.4)
    likely = dict.fromkeys(_state(*key) for i, (km, key) in enumerate(near) if km < 12 or i < 3)
    ends = [(state, *_reach()[state]) for state in likely]
    return tuple(state for i, (state, s, n_, w, e) in enumerate(ends) if i == 0 or (s < lat < n_ and w < lon < e))[:4]


def credits() -> dict[str, str]:
    return {key: office.by.format(year=date.today().year) for key, office in OFFICES.items()}


class Air:
    def __init__(self, client: httpx.Client, folder: Path) -> None:
        self.client, self.folder = client, folder

    def photo(self, z: int, x: int, y: int, number: int = 0) -> tuple[str, bytes, int]:
        """A square of the map as a photo of the first, second ... office, which one it is, and how many more could be asked."""
        up = z - 14
        near = offices(x >> up, y >> up) if up >= 0 else offices(x << -up, y << -up)
        key, others = near[number], len(near) - 1 - number
        file = self.folder / f"{z}-{x}-{y}-{key}.jpg"
        try:
            if time.time() - file.stat().st_mtime < KEEP_DAYS * 86400:
                return key, file.read_bytes(), others
        except OSError:
            pass
        r = self.client.get(OFFICES[key].url(z, x, y), timeout=20)
        r.raise_for_status()
        if not r.headers.get("content-type", "").startswith("image/jpeg") or len(r.content) > MOST_BYTES:
            raise ValueError("no photo")  # an error message of the service
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            part = file.with_suffix(f".{threading.get_ident()}.part")
            part.write_bytes(r.content)
            part.replace(file)
            if x % 40 == 0:  # now and then is enough
                for old in sorted(self.folder.glob("*.jpg"), key=lambda f: -f.stat().st_mtime)[MOST_FILES:]:
                    old.unlink(missing_ok=True)
        except OSError:
            pass  # shown all the same, only not kept
        return key, r.content, others
