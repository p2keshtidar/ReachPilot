"""Opening hours from the map and the round of visits planned with them."""

import json
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from reachpilot.app import create_app
from reachpilot.geo import km_between
from reachpilot.hours import holidays, is_open, odd_days, read
from reachpilot.settings import Settings
from reachpilot.tour import SHUT, Stop, centre_of, drawn, order_of, plan, point_of

MONDAY = date(2027, 1, 11)


def at(day: int, clock: str) -> datetime:
    return datetime.fromisoformat(f"{MONDAY + timedelta(days=day)}T{clock}")


@pytest.mark.parametrize(
    "text, day, clock, expected",
    [
        ("Mo-Fr 09:00-18:00; Sa 09:30-13:30; Su,PH off", 0, "09:00", True),
        ("Mo-Fr 09:00-18:00; Sa 09:30-13:30; Su,PH off", 0, "18:00", False),
        ("Mo-Fr 09:00-18:00; Sa 09:30-13:30; Su,PH off", 5, "13:00", True),
        ("Mo,Tu,Th 09:00-12:00,14:00-17:00; We,Fr 09:00-12:00", 1, "13:00", False),
        ("Mo,Tu,Th 09:00-12:00,14:00-17:00; We,Fr 09:00-12:00", 3, "14:30", True),
        ("Tu-Th 11:00-14:30, 17:00-23:00; Fr, Sa 11:00-14:30, 17:00-00:00; Mo, Su off", 4, "23:59", True),
        ("Fr,Sa 18:00-02:00", 6, "01:30", True),  # Saturday night still counts on Sunday morning
        ("Fr,Sa 18:00-02:00", 4, "01:30", False),
        ("Mo-Fr 08:00-12:00, Mo-Th 13:00-17:00", 0, "11:00", True),  # a comma adds
        ("Mo-Fr 08:00-18:00; We off", 2, "11:00", False),  # a semicolon replaces
        ("Sa-Mo 10:00-12:00", 0, "11:00", True),
        ("10:00-20:00", 6, "19:59", True),
        ("24/7", 6, "03:00", True),
        ('Mo-Fr 09:30-17:30; Su,PH off || "nach Vereinbarung"', 0, "10:00", True),
    ],
)
def test_plain_weeks_are_understood(text, day, clock, expected):
    assert is_open(read(text), at(day, clock)) is expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        '"nach Vereinbarung"',
        "Mo-Th",
        "Apr-Oct: Mo-Su 10:00-18:00",
        "Mo-Fr 18:00+",
        "Mo[1] 10:00-12:00",
        "SH off",
        "Mo-Fr 9-18",
        "off",
        "Mo-Fr 25:00-26:00",
    ],
)
def test_anything_else_gives_no_answer_instead_of_a_wrong_one(text):
    assert read(text) is None and is_open(read(text), at(0, "11:00")) is None


def test_holidays_are_not_normal_days():
    assert {date(2027, 3, 26), date(2027, 3, 29), date(2027, 5, 6), date(2027, 5, 17), date(2027, 10, 3)} < holidays(2027)
    good_friday = datetime(2027, 3, 26, 11)
    assert is_open(read("Mo-Fr 09:00-18:00"), good_friday) is None  # the map does not say
    assert is_open(read("Mo-Fr 09:00-18:00; PH off"), good_friday) is False
    assert is_open(read("Mo-Su,PH 09:00-18:00"), good_friday) is True
    assert is_open(read("Mo-Fr 09:00-18:00"), datetime(2026, 12, 24, 15)) is None
    odd = odd_days(date(2026, 12, 24))
    assert odd["2026-12-25"] is True and odd["2026-12-31"] is False and "2027-01-02" not in odd


def test_days_with_the_same_times_share_a_line():
    assert read("Mo-Fr 09:00-18:00; Sa 10:00-14:00").rows() == [(0, 4, "09:00–18:00"), (5, 5, "10:00–14:00"), (6, 6, "")]


CENTRE = (50.11, 8.68)


def stop(i: int, north: float, east: float, hours: str = "") -> Stop:
    return Stop(i, f"Haus {i}", (CENTRE[0] + north / 111, CENTRE[1] + east / 71), read(hours))


def test_the_order_saves_distance():
    around = [stop(1, 1, 0), stop(4, -1, 0), stop(2, 1, 1), stop(3, -1, 1)]
    t = plan(CENTRE, around, at(0, "10:00"), "bike", 10)
    assert [s.id for s in t.stops] in ([1, 2, 3, 4], [4, 3, 2, 1])
    assert 6 * 1.25 < t.km < 6 * 1.35 and t.minutes >= 4 * 10 and abs(t.end - at(0, "10:00") - timedelta(minutes=t.minutes)) < timedelta(minutes=1)
    assert all(a.at < b.at for a, b in zip(t.stops, t.stops[1:], strict=False))


def test_a_closed_door_is_worth_a_small_detour():
    early = stop(1, 0.2, 0, "Mo-Fr 11:00-18:00")
    others = [stop(2, 0.4, 0, "Mo-Fr 09:00-18:00"), stop(3, 0.6, 0, "Mo-Fr 09:00-18:00")]
    assert order_of(CENTRE, [early, *others], at(0, "10:00"), "walk", 30)[0].id != 1
    t = plan(CENTRE, [early, *others], at(0, "10:00"), "walk", 30)
    assert all(s.open for s in t.stops) and SHUT > 0


def test_the_start_is_found_from_a_match():
    place = {"km": 5.0, "deg": 90, "lat": 50.11, "lon": 8.75, "from": "Frankfurt am Main"}
    assert km_between(*centre_of(place), 50.11, 8.68) < 0.1
    assert km_between(*point_of({"km": 5.0, "deg": 90, "from": "Frankfurt am Main"}), 50.11, 8.75) < 4
    assert point_of({"km": 5.0, "deg": 90, "from": "Gibtesnichthausen"}) is None


def test_numbers_on_the_drawing_do_not_cover_each_other():
    dots = drawn([CENTRE, *[(50.12, 8.69)] * 4, (50.2, 8.8)])
    assert all((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 > 20**2 for i, a in enumerate(dots) for b in dots[:i])
    assert all(0 < v < 360 for d in dots for v in d)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(_env_file=None, db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0))) as c:
        page = c.post("/campaigns", data={"concept": "venue", "description": "Ich suche ein Restaurant in Frankfurt für 40 Personen."})
        c.post(f"{page.url}/start", data={"offer_summary": "Feier", "industries": "Restaurant", "regions": "Frankfurt am Main"})
        c.search = page.url.path
        yield c


def test_matches_know_when_they_are_open(client):
    page = client.get(client.search).text
    assert "data-week=" in page and "data-open-only" in page and 'id="open-words"' in page and f"{client.search}/tour" in page
    org = client.get(f"/api{client.search}").json()["organisations"][0]
    assert len(org["hours"]["days"]) == 7 and "Öffnungszeiten" in client.get(f"/orgs/{org['id']}").text


def test_round_of_visits(client):
    page = client.get(f"{client.search}/tour").text
    assert page.count("data-stop=") == page.count("data-spot=") >= 3 and "Besuchsrunde" in page
    first = int(page.split("without=")[1].split('"')[0])
    less = client.get(f"{client.search}/tour?without={first}&day=2027-01-12&at=11:30&way=car&stay=20&many=4&start=63065").text
    assert f'href="/orgs/{first}"' not in less and "mit dem Auto" in less and "11:30" in less and "63065" in less
    assert "kenne ich nicht" in client.get(f"{client.search}/tour?start=Gibtesnichthausen&day=krumm&many=99999&stay=x").text
    gpx = client.get(f"{client.search}/tour.gpx?without={first}")
    assert gpx.text.count("<rtept") >= 2 and "gpx" in gpx.headers["content-type"]
    ids = json.loads(page.split("data-body='")[1].split("'")[0])["ids"]
    today = date.today().isoformat()
    assert client.post("/api/visits", json={"ids": ids, "day": today}).json() == {"remembered": len(ids)}
    assert all(f"/orgs/{i}" in client.get("/today").text for i in ids)
    assert client.post("/api/visits", json={"ids": [999999], "day": today}).status_code == 404


def test_open_doors_are_called_first(client, monkeypatch):
    from reachpilot import ui_desk

    orgs = client.get(f"/api{client.search}").json()["organisations"]
    able = [o for o in orgs if any(c["kind"] == "phone" for c in o["contacts"]) and not (o["fit"] or {}).get("rejected")]
    last = able[-1]
    monkeypatch.setattr(ui_desk, "is_open", lambda week, at: True if week else None)
    monkeypatch.setattr(ui_desk, "campaign_view", lambda s, i, real=ui_desk.campaign_view: _only(real(s, i), last["id"]))
    assert last["name"] in client.get(f"{client.search}/calls").text.split("<h1")[1][:200]


def _only(view: dict, keep: int) -> dict:
    for o in view["organisations"]:
        o["hours"] = o["hours"] if o["id"] == keep else None
    return view


def test_a_better_day_is_suggested(client, monkeypatch):
    from reachpilot import ui_desk

    def shut_on_tuesday(session, campaign_id, real=ui_desk.campaign_view):
        view = real(session, campaign_id)
        for o in view["organisations"]:
            o["hours"] = read("Mo,We-Su 08:00-20:00")
        return view

    monkeypatch.setattr(ui_desk, "campaign_view", shut_on_tuesday)
    tuesday = client.get(f"{client.search}/tour?day=2027-01-12").text
    assert "hätten mehr Betriebe geöffnet" in tuesday and "dann geschlossen" in tuesday
    assert "dann geschlossen" not in client.get(f"{client.search}/tour").text  # nobody asked for a day: a good one is chosen


def test_the_result_page_can_be_touched(client):
    page = client.get(client.search).text
    assert "/static/play.js" in page and "/static/deck.js" in page and "data-deck" in page and 'id="deck"' in page
    far, outer = (float(page.split(f'data-{x}="')[1].split('"')[0]) for x in ("far", "outer"))
    assert far >= max(o["place"]["km"] for o in client.get(f"/api{client.search}").json()["organisations"]) and 0 < outer < 160
