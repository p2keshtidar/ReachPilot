"""Orders of customers: which contract winners need what the customer sells, and that no firm is delivered twice."""

import json
from concurrent.futures import Future
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.agent.research import Reading
from reachpilot.app import create_app
from reachpilot.firm import Firm, Offer, save_firm
from reachpilot.models import Campaign, Contact, Message, Organisation
from reachpilot.pipeline import _with_address
from reachpilot.profile import TargetProfile
from reachpilot.settings import Settings
from reachpilot.sources.base import Candidate
from reachpilot.supplies import BY_ID, SUPPLIES
from reachpilot.web.fetcher import PageResult


@pytest.mark.parametrize(
    ("supply", "title", "cpv", "yes"),
    [
        ("geruest", "Dachdeckerarbeiten Grundschule", "45261210", True),
        ("geruest", "Estricharbeiten Rohbau", "45262300", False),
        ("krane", "Korrosionsschutz Stahlbau", "45223000", False),
        ("software-planung", "Objektplanung Neubau Rathaus", "71240000", True),
        ("reinigungsbedarf", "Unterhaltsreinigung Schulen", "90911200", True),
        ("reinigungsbedarf", "Dachdeckerarbeiten", "45261210", False),
        ("fahrzeuge", "Lieferung von Schulbüchern", "22112000", False),
        ("maschinen", "Gerüstbauarbeiten", "45262100", False),  # filed next to concrete
        ("entsorgung", "Metallbau, Treppen und Geländer", "45262670", False),
        ("personal", "Elektroarbeiten Rathaus", "45310000", True),
        ("personal", "Dachdichtungs- und Klempnerarbeiten", "45261410", False),  # agency workers are banned there
        ("statik", "Objektplanung Neubau Rathaus", "71240000", True),
        ("statik", "Fachplanung Elektro Rathaus", "71240000", False),
        ("it", "Weiterentwicklung einer Fachanwendung", "72262000", True),
        ("it", "Lieferung von Servern", "48820000", False),
        ("reinigungsbedarf", "Rattenbekämpfung im Stadtgebiet", "90923000", False),
    ],
)
def test_who_needs_what(supply, title, cpv, yes):
    assert BY_ID[supply].fits(title, cpv, 2_000_000) is yes


def test_every_kind_says_why():
    assert len(BY_ID) == len(SUPPLIES) and all(s.name and s.why.endswith(".") and s.codes for s in SUPPLIES)


@pytest.fixture
def desk(tmp_path):
    app = create_app(Settings(_env_file=None, demo=True, business=True, db_url=f"sqlite:///{tmp_path}/a.db", data_dir=str(tmp_path)))
    with TestClient(app) as client, Session(app.state.engine) as s:
        firm = Firm(name="Max Muster", firm="Muster GmbH", street="Musterweg 1", postcode="34117", city="Kassel")
        yield client, s, save_firm(s, firm)


def order(s, firm, **more):
    p = TargetProfile(mode="sales", offer_summary="Wir vermieten Bagger.", supply="maschinen", regions=["Kassel"])
    camp = Campaign(mode="sales", description="Bagger", profile_json=p.model_dump_json(), status="ready", sender_id=firm, **more)
    s.add(camp)
    s.commit()
    return camp


def win(s, camp, name, found):
    won = {"kind": "award", "title": "Rohbau", "buyer": "Stadt", "day": (date.today() - timedelta(days=3)).isoformat(), "strength": 0.9}
    org = Organisation(campaign_id=camp.id, name=name, source="vergabe", source_url=f"https://amt.example/{name}", found=found)
    org.raw_json, org.dedupe_key, org.name_key = json.dumps({"occasion": won}), name, name
    s.add(org)
    s.commit()


def test_a_firm_is_delivered_once(desk):
    client, s, firm = desk
    camp = order(s, firm)
    win(s, camp, "Alt Bau", "2026-11-01T10:00:00")
    assert "Alt Bau" in client.get(f"/campaigns/{camp.id}/report").text
    client.post(f"/api/orders/{camp.id}/delivered").raise_for_status()
    nothing = client.get(f"/campaigns/{camp.id}/report?new=1")
    assert nothing.status_code == 404 and "nichts dazugekommen" in nothing.text
    win(s, camp, "Neu Bau", "2099-01-01T10:00:00")
    page = client.get(f"/campaigns/{camp.id}/report?new=1").text
    assert "Neu Bau" in page and "Alt Bau" not in page and BY_ID["maschinen"].why in page
    assert "letters?new=1" in page and client.get(f"/campaigns/{camp.id}/letters?new=1").status_code == 404  # no address yet
    assert "<b>1 neu</b>" in client.get("/orders").text


def test_the_letter_says_where_the_address_comes_from(desk):
    client, s, firm = desk
    camp = order(s, firm)
    win(s, camp, "Alt Bau", "2026-11-01T10:00:00")
    s.add(Message(organisation_id=1, channel="email", subject="Rohbau", body="Guten Tag,\n\nwir vermieten Bagger."))
    s.add(Contact(organisation_id=1, kind="address", value="Weg 1, 55116 Mainz", source_url="https://www.openstreetmap.org/node/1"))
    s.commit()
    page = client.get(f"/campaigns/{camp.id}/letters").text
    assert "stammt aus der freien Karte OpenStreetMap" in page and "Muster GmbH" in page


def test_looking_at_the_matches_does_not_deliver_them(desk):
    client, s, firm = desk
    camp = order(s, firm, watch=True)
    win(s, camp, "Alt Bau", "2026-11-01T10:00:00")
    client.get(f"/campaigns/{camp.id}")
    s.refresh(camp)
    assert camp.seen and not camp.delivered


class Awards:
    def per_supply(self, profile, days):
        return {s.id: 40 if s.id == "baustoffe" else 2 for s in SUPPLIES}


def test_the_numbers_are_there_before_the_first_customer(tmp_path):
    app = create_app(Settings(_env_file=None, demo=True, business=True, db_url=f"sqlite:///{tmp_path}/a.db", data_dir=str(tmp_path)))
    with TestClient(app) as client, Session(app.state.engine) as s:
        app.state.services.sources["vergabe"] = Awards()
        page = client.get("/orders?region=Kassel").text
        assert page.count('class="supply') == len(SUPPLIES) and "Wer ist der Kunde?" in page and 'type="radio"' not in page
        assert page.index("Baustoffe liefern") < page.index("Baumaschinen")  # the richest first
        save_firm(s, Firm(name="Max Muster", firm="Muster GmbH", offers=[Offer(name="Bagger", pitch="Wir vermieten Bagger.")]))
        page = client.get("/orders?region=Kassel").text
        assert page.count('type="radio"') == len(SUPPLIES) and ">Wir vermieten Bagger.</textarea>" in page


def test_who_has_no_address_gives_way_to_the_next_best():
    def read(text="", broken=False):
        job = Future()
        job.set_exception(OSError("weg")) if broken else job.set_result(Reading([PageResult("https://bau.example", True, text)]))
        return job

    cands = [Candidate(name=n, city="Mainz", source="vergabe", source_url=n) for n in "ABCDE"]
    cands[3].raw = {"street": "Weg 1", "postcode": "55116", "city": "Mainz"}  # from the notice itself
    readings = [read(), read("Bau GmbH, Hauptstraße 5, 55116 Mainz"), read(broken=True), read(), read("Feldweg 2, 55118 Mainz")]
    ranked = list(zip(cands, readings, strict=True))
    assert [c.name for c, _ in _with_address(reversed(ranked), cands, 3, {})] == ["B", "D", "E"]
    assert [c.name for c, _ in _with_address(ranked, cands, 5, {})] == ["B", "D", "E", "A", "C"]  # too few: then without a letter


def test_a_new_order_is_searched_for_the_customer(desk, monkeypatch):
    client, s, firm = desk
    started = []
    monkeypatch.setattr("reachpilot.ui_orders.run_in_background", lambda app, number: started.append(number))
    form = {"firm": firm, "supply": "maschinen", "region": "Kassel", "km": 80, "pitch": "Wir vermieten Bagger und Radlader."}
    r = client.post("/orders", data=form, follow_redirects=False)
    camp = s.exec(select(Campaign)).one()
    p = TargetProfile.model_validate_json(camp.profile_json)
    assert r.status_code == 303 and started == [camp.id] and camp.sender_id == firm
    assert (p.supply, p.regions, p.radius_km, p.sources) == ("maschinen", ["Kassel"], 80, ["awards"])
    for wrong in ({"supply": "quatsch"}, {"firm": 99}, {"region": " "}, {"pitch": "kurz"}):
        assert client.post("/orders", data=form | wrong).status_code == 422
