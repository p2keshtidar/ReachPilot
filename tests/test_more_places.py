"""More places for every search: a second job board, a second way of mapping, twice the distance if there is little."""

import httpx

from reachpilot.profile import TargetProfile
from reachpilot.sources.arbeitnow import ArbeitnowSource, town_of
from reachpilot.sources.ba_jobs import BAJobSource
from reachpilot.sources.osm import ALSO, INDUSTRY_TAGS, osm_filters
from reachpilot.ui import _unread

JOBS = [
    ("Werkstudent (m/w/d) Softwareentwicklung", "Frankfurt am Main, Germany", False),
    ("Senior Software Engineer", "Frankfurt", False),
    ("Working Student Software Engineering", "Munich", False),
    ("Koch (m/w/d)", "Mainz", False),
    ("Software Developer", "Remote", True),
]


def board(calls):
    def answer(request):
        calls.append(str(request.url))
        page = int(request.url.params["page"])
        data = [
            {"title": t, "company_name": f"Firma {i}", "location": where, "remote": far, "url": f"https://jobs.example/{i}", "created_at": 1798170917,
             "description": "<p>Wir bauen <b>Software</b>.</p>"}
            for i, (t, where, far) in enumerate(JOBS)
        ]  # fmt: skip
        return httpx.Response(200, json={"data": data if page == 1 else []})

    return ArbeitnowSource(httpx.Client(transport=httpx.MockTransport(answer)))


def test_the_second_board_is_searched_on_this_computer():
    calls = []
    source = board(calls)
    p = TargetProfile(mode="job_application", offer_summary="x", job_titles=["Softwareentwicklung"], employment_type="Werkstudent")
    p.regions = ["Frankfurt am Main"]
    found = source.search(p, 50)
    assert [c.name for c in found] == ["Firma 0"] and found[0].distance_km < 10 and "Wir bauen" in found[0].description
    assert found[0].source_url == "https://jobs.example/0" and found[0].legal_basis == "job_posting"
    regular = source.search(p.model_copy(update={"employment_type": "Vollzeit", "remote_ok": True, "job_titles": ["Software Engineer"]}), 50)
    assert {c.name for c in regular} == {"Firma 1", "Firma 4"}  # no student job, nobody from Munich
    assert len(calls) == 8 and not any("Software" in c or "Frankfurt" in c for c in calls)  # fetched once, and nothing about the search is sent


def test_towns_in_english():
    assert town_of("Cologne, Germany") and town_of("Berlin Office") and town_of("Remote") is None and town_of("") is None


def test_little_nearby_means_looking_further():
    asked = []

    def answer(request):
        km = request.url.params["umkreis"]
        asked.append(km)
        many = 2 if km == "25" else 6
        jobs = [{"firma": f"F{i}", "referenznummer": f"r{i}", "stellenangebotsTitel": "Koch"} for i in range(many)]
        return httpx.Response(200, json={"ergebnisliste": jobs})

    source = BAJobSource(httpx.Client(transport=httpx.MockTransport(answer)))
    p = TargetProfile(mode="job_application", offer_summary="x", job_titles=["Koch"], regions=["Mainz"], radius_km=25)
    assert [c.name for c in source.search(p, 50)] == ["F0", "F1", "F2", "F3", "F4", "F5"] and asked == ["25", "50"]


def test_every_kind_is_looked_up_the_second_way_too():
    assert set(ALSO) <= set(INDUSTRY_TAGS) and '["healthcare"="dentist"]' in osm_filters(["Zahnarzt"], [])
    assert all(f.startswith("[") and f.endswith("]") for more in ALSO.values() for f in more)


def test_how_many_are_left():
    assert _unread("Start\nVorauswahl: die 40 besten von 259 werden genau geprüft\nFertig") == 219
    assert _unread("Vorauswahl: die 40 besten von 90\nVorauswahl: die 40 besten von 50 werden") == 10 and _unread("Fertig") == 0
