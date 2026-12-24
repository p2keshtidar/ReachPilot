import json
import time
from pathlib import Path

import httpx
import respx

from reachpilot.dedupe import dedupe_key, merge_candidates
from reachpilot.profile import TargetProfile
from reachpilot.sources.ba_jobs import BAJobSource
from reachpilot.sources.base import Candidate
from reachpilot.sources.csv_import import CSVSource
from reachpilot.sources.osm import OSMSource, osm_filters

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text())


@respx.mock
def test_ba_jobs_parsed():
    route = respx.get(BAJobSource.URL).mock(return_value=httpx.Response(200, json=load("ba_jobs.json")))
    p = TargetProfile(
        mode="job_application", offer_summary="Werkstudent", job_titles=["Werkstudent Software"], regions=["Frankfurt am Main"], radius_km=30
    )
    cands = BAJobSource(httpx.Client()).search(p, limit=10)
    req = route.calls[0].request
    assert req.headers["X-API-Key"] == "jobboerse-jobsuche"
    assert req.url.params["was"] == "Werkstudent Software" and req.url.params["umkreis"] == "30"
    assert [c.name for c in cands] == ["Beispiel Software GmbH", "Musterdaten AG"]
    assert cands[0].title == "Werkstudent Softwareentwicklung (m/w/d)" and cands[0].city == "Frankfurt am Main"
    assert cands[0].source_url.endswith("10001-1234567890-S")
    # the posting URL is not the company website (often a shared applicant-tracking domain)
    assert cands[0].website is None and cands[0].raw["job_url"] == "https://karriere.beispiel-software.de/jobs/42"


@respx.mock
def test_osm_parsed():
    respx.get(OSMSource.NOMINATIM).mock(return_value=httpx.Response(200, json=load("nominatim.json")))
    over = respx.post(OSMSource.OVERPASS).mock(return_value=httpx.Response(200, json=load("overpass.json")))
    p = TargetProfile(mode="sales", offer_summary="Website", industries=["Restaurants"], regions=["Frankfurt am Main"])
    cands = OSMSource(httpx.Client(), user_agent="t").search(p, limit=10)
    assert [c.name for c in cands] == ["Trattoria Sole", "Grüne Soße Stube"]  # unnamed element skipped
    assert cands[0].phone == "+49 69 123456" and cands[1].email == "info@gruene-sosse.example"
    assert "amenity" in over.calls[0].request.content.decode()
    assert cands[0].source_url == "https://www.openstreetmap.org/node/1"


def test_osm_filters_known_and_unknown():
    assert '["amenity"="restaurant"]' in osm_filters(["Gastronomie / Restaurant"], [])
    unknown = osm_filters(["Windkraft"], ["Windkraft"])
    assert any('["name"~"Windkraft",i]' in f for f in unknown)


def test_csv_with_legal_basis():
    cands = CSVSource(FIX / "orgs.csv").search(TargetProfile(offer_summary="x"), limit=10)
    assert cands[0].legal_basis == "existing_customer" and cands[0].email == "einkauf@nord.example"
    assert cands[1].legal_basis == "none" and cands[1].phone == "030 1234"


def c(**kw):
    base = dict(name="X", city="", source="t", source_url="u")
    base.update(kw)
    return Candidate(**base)


def test_dedupe_domain():
    a = c(name="Müller IT", website="https://www.Müller-IT.de/kontakt")
    b = c(name="Mueller IT GmbH", website="http://mueller-it.de")
    assert dedupe_key(a) == dedupe_key(b) == "mueller-it.de"


def test_dedupe_name_city():
    a = c(name="Bäckerei Müller GmbH", city="Frankfurt")
    b = c(name="Baeckerei Mueller", city="frankfurt")
    assert dedupe_key(a) == dedupe_key(b)


def test_merge_fills_missing():
    a = c(name="Firma A", city="Mainz")
    b = c(name="Firma A GmbH", city="Mainz", email="info@a.example")
    merged = merge_candidates([a, b])
    assert len(merged) == 1 and merged[0].email == "info@a.example" and merged[0].name == "Firma A"


def test_shared_ats_domain_not_used_for_dedupe():
    a = c(name="Firma Eins", city="Köln", website="https://jobs.smartrecruiters.com/FirmaEins/1")
    b = c(name="Firma Zwei", city="Köln", website="https://jobs.smartrecruiters.com/FirmaZwei/2")
    assert dedupe_key(a) != dedupe_key(b)


@respx.mock
def test_the_map_is_asked_once(tmp_path):
    respx.get(OSMSource.NOMINATIM).mock(return_value=httpx.Response(200, json=[{"lat": "50", "lon": "8"}]))
    shop = {"type": "node", "id": 1, "lat": 50.0, "lon": 8.0, "tags": {"name": "Sole"}}
    asked = respx.post(OSMSource.OVERPASS).mock(return_value=httpx.Response(200, json={"elements": [shop]}))
    p = TargetProfile(offer_summary="x", industries=["Restaurant"], regions=["X"])
    source = OSMSource(httpx.Client(), "t", tmp_path / "map")
    source.warm(p)
    assert [c.name for c in source.search(p, 5)] == ["Sole"]
    assert [c.name for c in OSMSource(httpx.Client(), "t", tmp_path / "map").search(p, 5)] == ["Sole"]
    assert asked.call_count == 1


@respx.mock
def test_a_slow_map_gives_a_selection_at_once(tmp_path):
    cafe = {"osm_type": "node", "osm_id": 7, "lat": "50.01", "lon": "8.0", "name": "Sole", "extratags": {"website": "https://sole.example"}}
    cafe["address"] = {"road": "Am Markt", "house_number": "3", "postcode": "55116", "city": "Mainz"}
    far = cafe | {"osm_id": 8, "lat": "52.0"}

    def nominatim(request):
        if request.url.params["q"] == "Mainz":
            return httpx.Response(200, json=[{"lat": "50", "lon": "8"}])
        assert request.url.params["q"] == "[amenity=restaurant]" and request.url.params["bounded"] == "1"
        return httpx.Response(200, json=[cafe | {"osm_id": i} for i in range(6)] + [far])

    def overpass(request):
        time.sleep(0.6)
        return httpx.Response(200, json={"elements": []})

    respx.get(OSMSource.NOMINATIM).mock(side_effect=nominatim)
    respx.post(OSMSource.OVERPASS).mock(side_effect=overpass)
    p = TargetProfile(offer_summary="x", industries=["Restaurant"], regions=["Mainz"], radius_km=10)
    found = OSMSource(httpx.Client(), "t", tmp_path).search_quick(p, 50, patience=0.1)
    assert len(found) == 6 and found[0].website == "https://sole.example" and found[0].raw["addr:street"] == "Am Markt" and found[0].raw["_partial"]
