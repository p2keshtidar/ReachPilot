"""Every word of a request counts. All of these were really lost before: 'Kinderarzt' brought any doctor, 'BMW Werkstatt' any garage."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from reachpilot.agent.fit import by_code, check_fit, map_proof
from reachpilot.app import create_app
from reachpilot.instant import instant_profile
from reachpilot.models import Campaign, FitResult, Organisation, Score
from reachpilot.named import asked, split_compound, town_in
from reachpilot.profile import TargetProfile
from reachpilot.settings import Settings
from reachpilot.sources.base import Candidate
from reachpilot.sources.exact import EXACT, is_other
from reachpilot.sources.own_map import OwnMap, write
from reachpilot.supplies import sold
from reachpilot.told import told
from reachpilot.views import proof_of

P = "firms-person-"


@pytest.mark.parametrize(
    ("goal", "text", "kinds", "town", "must"),
    [
        (P + "praxis-finden--facharzt", "Hautarzt in Darmstadt", ["Hautarzt"], "Darmstadt", []),
        (P + "praxis-finden", "orthopäde wiesbaden", ["Orthopäde"], "Wiesbaden", []),
        (P + "praxis-finden--hausarzt", "Hausarzt in Frankfurt der Farsi spricht", ["Hausarzt"], "Frankfurt", ["Farsi"]),
        (P + "praxis-finden--zahnarzt", "Zahnarzt für Angstpatienten in Mainz", ["Zahnarzt"], "Mainz", ["Angstpatienten"]),
        (P + "auto-oder-fahrrad-reparieren--auto", "BMW Werkstatt in Kassel", ["Werkstatt", "Autohaus"], "Kassel", ["BMW"]),
        (P + "auto-oder-fahrrad-reparieren--auto", "oldtimer werkstatt mainz", ["Werkstatt"], "Mainz", ["oldtimer"]),
        (P + "sportangebot-finden", "Tennis spielen in Offenbach", ["Tennisverein"], "Offenbach", []),
        (P + "tisch-reservieren--bar", "Cocktailbar in Mainz", ["Bar"], "Mainz", ["Cocktail"]),
        (P + "tier-versorgen--tierpension", "Katzenpension in Landshut", ["Tierpension"], "Landshut", ["Katzen"]),
        (P + "verlag-oder-buehne-finden--verlag", "Kinderbuch Verlag in Berlin", ["Verlag"], "Berlin", ["Kinderbuch"]),
        (P + "ausflug-planen--spiel-und-spannung", "minigolf marburg", ["Minigolf"], "Marburg", []),
        (P + "anwalt-finden", "türkischsprachiger Anwalt in Berlin für Scheidung", ["Anwalt"], "Berlin", ["türkisch", "Scheidung"]),
        (P + "ort-fuer-eine-feier--geburtstag", "Geburtstag auf der Kegelbahn in Dortmund", ["Kegelbahn", "Restaurant"], "Dortmund", ["Kegelbahn"]),
        ("firms-company-unternehmensberatung", "Beratung für Druckerei in Jena", ["Unternehmensberatung"], "Jena", ["Unternehmensberatung"]),
        ("firms-company-kunden-gewinnen", "Wir verkaufen Tabak an Shisha Bars in Frankfurt", ["Shisha-Bar"], "Frankfurt", []),
        ("firms-group-sponsoren-finden--fuer-den-sport", "Trikots für unsere Handballer in Hanau", ["Sportgeschäft", "Autohaus"], "Hanau", []),
    ],
)
def test_no_word_gets_lost(goal, text, kinds, town, must):
    mode = "sales" if "kunden" in goal else "inquiry"
    p = instant_profile(text, mode, goal)
    assert (p.industries[: len(kinds)], p.regions, p.must_have) == (kinds, [town], must)


def test_what_belongs_to_the_person_is_no_wish():
    wish = asked("Ich bin Hochzeitsfotografin in Trier und suche Floristen", [], "Trier")
    assert wish.kinds == ["Blumenladen"] and wish.details == []
    assert asked("Ich töpfere Tassen und suche Läden in Görlitz", ["Einzelhandel"], "Görlitz").details == []
    assert asked("Unser Zahnarzt ist weg, wir suchen einen Kinderarzt", ["Arztpraxis"]).kinds == ["Kinderarzt"]


def test_towns_without_a_little_word():
    assert town_in("Rohrbruch Notdienst Köln") == "Köln" and town_in("mathe nachhilfe 10. klasse wiesbaden") == "Wiesbaden"
    assert town_in("Essen gehen") == "" and town_in("Zahnarzt in Essen") == "Essen" and town_in("Kinderarzt") == ""


def test_compounds_come_apart():
    assert split_compound("Kinderbuchverlag") == ("kinderbuch", "verlag") and split_compound("Geigenunterricht")[0] == "geigen"
    assert split_compound("Bar") == ("", "")


@pytest.mark.parametrize(
    ("wish", "page", "yes"),
    [
        ("Geigenunterricht", "Unterricht für Klavier, Violine und Gitarre", True),
        ("Angstpatienten", "Behandlung unter Lachgas möglich", True),
        ("islamische", "Muslimische Bestattungen seit 1998", True),
        ("Hot Yoga", "Unser Hotel bietet Yoga", False),
        ("Eier", "Raum für jede Feier", False),
        ("Hund", "Seit hundert Jahren", False),
        ("Brunch", "Kein Brunch am Sonntag", False),
        ("SAP", "Saporito", False),
        ("BMW", "Wir reparieren alle Marken", False),
    ],
)
def test_a_page_says_it_in_its_own_words(wish, page, yes):
    assert bool(told(wish, page)) is yes
    checked = (by_code(wish, page) or {"verdict": "unknown"})["verdict"]
    assert checked == ("yes" if yes else "unknown") or "Kein" in page


@pytest.mark.parametrize(
    ("wish", "page", "yes"),
    [
        ("Schloss", "Montag geschlossen", False),
        ("Schloss", "Schlosserei Beispiel", False),
        ("Schloss", "Best Burger in town", False),
        ("Schloss", "Feiern in unserem Schlosssaal", True),
        ("Reptilien", "Schlangenbad", False),
        ("Reptilien", "Wir behandeln Schildkröten und Echsen", True),
        ("Reifen", "Wir begreifen Service als Aufgabe", False),
        ("Reifen", "Winterreifen ab 50 Euro", True),
        ("Reifen", "rote Streifen", False),
        ("Garten", "Kindergarten Sonne", False),
        ("nur für Frauen", "Umkleide Damen", False),
        ("nur für Frauen", "Fitness, ladies only", True),
        ("Java", "JavaScript", False),
        ("Hund", "Hunde sind auf unserem Gelände nicht zugelassen.", False),
        ("Hund", "Nicht nur Hunde sind willkommen", True),
        ("Terrasse", "Plätze mit oder ohne Terrasse", True),
        ("Schwimmkurs", "Sportschwimmer nutzen das Schwimmbecken", False),
        ("Schwimmkurs", "Kinderschwimmen ab vier Jahren", True),
        ("Wimpernverlängerung", "Wimpern- und Browlifting", False),
        ("Klaviertransport", "Pianohaus Beispiel", False),
        ("Kinderbuch", "Wir verlegen Bilderbücher", True),
        ("Dachterrasse", "Terrasse im Hof", False),
        ("Terrasse", "Dachterrasse mit Blick", True),
        ("Brunch", "Frühstück ab 9 Uhr", False),
        ("Gründung", "gegründet 1998", False),
        ("Kaffee", "Bei einer Tasse Kaffee", False),
        ("Schloss", "Zehn Minuten vom Schloss", False),
        ("Spanisch", "Deutsch | English | Español | Français | Italiano", False),
        ("Spanisch", "Wir sprechen Deutsch, English, Español, Français, Italiano", True),
    ],
)
def test_letters_inside_another_word_do_not_count(wish, page, yes):
    assert bool(told(wish, page)) is yes


def test_every_line_of_the_table_leads_somewhere():
    assert len(EXACT) > 180 and all(e.rules for e in EXACT.values() if e.words)
    eye = {"name": "Dr. Beispiel", "healthcare:speciality": "ophthalmology"}
    assert is_other(["Hausarzt"], eye) and not is_other(["Hausarzt"], {"name": "Dr. Beispiel"}) and not is_other(["Tennisverein"], eye)


def test_who_has_it_on_the_map_comes_along_from_far_away(tmp_path):
    rows = [("node", n, 50.0, 8.27, {"name": f"Garage {n}", "shop": "car_repair"}) for n in range(1, 30)]
    rows.append(("node", 99, 50.15, 8.27, {"name": "Autohaus Fern", "shop": "car_repair", "brand": "BMW"}))
    write(tmp_path / "cars.db", rows, [("Mainz", 50.0, 8.27, 200_000)])
    p = TargetProfile(mode="inquiry", offer_summary="x", industries=["Werkstatt"], regions=["Mainz"], radius_km=25, must_have=["BMW"])
    found = OwnMap(tmp_path / "cars.db").search(p, 5)
    assert found[0].name == "Autohaus Fern" and len(found) == 5 and map_proof(p, found[0]) == 1


def test_without_a_website_nothing_is_proven():
    p = TargetProfile(mode="inquiry", offer_summary="x", industries=["Arztpraxis"], must_have=["Farsi", "Platz für 40 Personen"])
    fit = check_fit(p, Candidate(name="Dr. Beispiel", source="openstreetmap", source_url="u"), "", None)
    assert [k["verdict"] for k in fit.criteria] == ["unknown", "unknown"] and proof_of(fit.criteria) == 0
    fit = check_fit(p, Candidate(name="Dr. Beispiel", source="openstreetmap", source_url="u"), "Sprachen: Deutsch, Persisch", None)
    assert proof_of(fit.criteria) == 2  # how many people fit in is hardly ever written down


def test_the_page_says_how_many_show_it(tmp_path):
    app = create_app(Settings(_env_file=None, demo=True, db_url=f"sqlite:///{tmp_path}/a.db", data_dir=str(tmp_path)))
    with TestClient(app) as client, Session(app.state.engine) as s:
        p = TargetProfile(mode="inquiry", offer_summary="Arzt", industries=["Arztpraxis"], regions=["Mainz"], must_have=["Farsi"])
        camp = Campaign(mode="inquiry", description="Arzt", profile_json=p.model_dump_json(), status="ready")
        s.add(camp)
        s.commit()
        for n, verdict in enumerate(("unknown", "yes", "unknown")):
            org = Organisation(campaign_id=camp.id, name=f"Praxis {n}", source="openstreetmap", source_url=f"u{n}", raw_json="{}")
            org.dedupe_key = org.name_key = f"p{n}"
            s.add(org)
            s.commit()
            fit = {"value": 0.5, "criteria": [{"text": "Farsi", "verdict": verdict, "evidence": ""}]}
            s.add_all([Score(organisation_id=org.id, value=0.9 - n / 10), FitResult(organisation_id=org.id, data_json=json.dumps(fit))])
        s.commit()
        page = client.get(f"/campaigns/{camp.id}").text
        assert "1 von 3 Treffern zeigen, was du willst: Farsi" in page and 'data-quick="proven"' in page
        assert page.index("Praxis 1") < page.index("Praxis 0")  # the one that shows it comes first, whatever the score says


def test_what_somebody_sells_finds_the_right_contracts():
    assert sold("Wir vermieten Bagger in Kassel") == "maschinen" and sold("Wir machen Musik") == ""
    p = instant_profile("Wir vermieten Bagger in Kassel", "sales", "firms-company-material-und-technik-liefern--an-baufirmen")
    assert p.supply == "maschinen" and p.industries == []


def test_if_nobody_nearby_has_it_the_nearest_ones_that_do_come_along(tmp_path, monkeypatch):
    from sqlmodel import Session, select

    from reachpilot.db import init_db
    from reachpilot.models import Campaign, FitResult, Organisation
    from reachpilot.pipeline import run_campaign
    from reachpilot.services import make_services
    from reachpilot.settings import Settings

    rows = [("node", n, 50.0, 8.27 + n / 1000, {"name": f"Café {n}", "amenity": "cafe"}) for n in range(1, 30)]
    rows.append(("node", 98, 50.05, 8.27, {"name": "Café Kalt", "amenity": "cafe", "kids_area": "no"}))
    rows.append(("node", 99, 50.3, 8.27, {"name": "Spielcafé Weit", "amenity": "cafe", "kids_area": "yes"}))
    write(tmp_path / "cafes.db", rows, [("Mainz", 50.0, 8.27, 200_000)])
    services = make_services(Settings(data_dir=str(tmp_path), demo=False))
    services.sources["openstreetmap"] = OwnMap(tmp_path / "cafes.db")
    services.llm = None
    concept = "firms-person-tisch-reservieren--fruehstueck-und-kaffee"
    p = TargetProfile(mode="inquiry", offer_summary="Café", industries=["Cafe"], regions=["Mainz"], radius_km=25, must_have=["Spielecke"])
    with Session(init_db(f"sqlite:///{tmp_path}/x.db")) as s:
        camp = Campaign(mode="inquiry", concept=concept, description="Café mit Spielecke", profile_json=p.model_dump_json(), status="running")
        s.add(camp)
        s.commit()
        run_campaign(s, camp.id, services)
        s.refresh(camp)
        found = {o.name: o.id for o in s.exec(select(Organisation))}
        assert "bis 50 km aber 1-mal" in camp.progress and "Spielcafé Weit" in found
        checked = {r.organisation_id: json.loads(r.data_json)["rejected"] for r in s.exec(select(FitResult)) if r.data_json}
        assert not checked[found["Spielcafé Weit"]] and checked.get(found.get("Café Kalt"), True)
