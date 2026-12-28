"""What mappers note in one word proves a wish, and sometimes rules a place out."""

import pytest

from reachpilot.agent.fit import check_fit, known_of
from reachpilot.facts import denied, facts, in_english, on_map
from reachpilot.named import asked
from reachpilot.profile import TargetProfile
from reachpilot.said import in_english as in_said
from reachpilot.sources.base import Candidate
from reachpilot.sources.exact import EXACT, is_other
from reachpilot.sources.own_map import kinds_on_map


@pytest.mark.parametrize(
    ("wish", "tags", "yes", "no"),
    [
        ("Terrasse", {"outdoor_seating": "yes"}, "Karte: Außenplätze", ""),
        ("Dachterrasse", {"outdoor_seating": "yes"}, "", ""),
        ("mit Hund", {"dog": "leashed"}, "Karte: Hunde erlaubt", ""),
        ("Hund", {"dog": "no"}, "", "Karte: Hunde erlaubt: nein"),
        ("Hundeschule", {"dog": "no"}, "", ""),
        ("Spielecke", {"kids_area": "yes"}, "Karte: Spielecke", ""),
        ("Nichtraucher", {"smoking": "no"}, "Karte: Nichtraucher", ""),
        ("4 Sterne", {"stars": "4S"}, "Karte: ab 4 Sterne", ""),
        ("4 Sterne", {"stars": "3"}, "", ""),
        ("barrierefrei", {"wheelchair": "limited"}, "", ""),
        ("barrierefreies WC", {"toilets:wheelchair": "yes"}, "Karte: barrierefreies WC", ""),
        ("kostenlos", {"fee": "no"}, "Karte: kostenlos", ""),
        ("türkisch", {"language:tr": "yes"}, "Karte: Sprache Türkisch", ""),
        ("Privatrecht", {"operator:type": "private"}, "", ""),
        ("Krippe", {"min_age": "6 months"}, "Karte: unter 3 Jahren", ""),
        ("Biologie", {"organic": "only"}, "", ""),
    ],
)
def test_facts(wish, tags, yes, no):
    assert on_map(wish, tags) == yes and denied(wish, tags) == no


def test_the_table_is_complete_and_exists_in_english():
    assert len(facts()) > 170 and all(f.tags and f.german and f.english for f in facts())
    assert in_english("Karte: Hunde erlaubt: nein") == "Map: dogs allowed: no" and in_english("Karte: Sprache Türkisch") == "Map: language Turkish"


def test_the_website_beats_a_no_on_the_map():
    assert known_of("Hund", "Hunde sind herzlich willkommen", {"dog": "no"})["verdict"] == "yes"
    assert known_of("Hund", "Schönes Hotel", {"dog": "no"}) == {"verdict": "no", "evidence": "Karte: Hunde erlaubt: nein"}
    no = "Reisemobile, Wohnwagen und Hunde sind auf unserem Gelände nicht zugelassen."
    assert known_of("Hund", no, {}) == {"verdict": "no", "evidence": no}
    camp = TargetProfile(mode="inquiry", offer_summary="x", industries=["Campingplatz"], must_have=["Hund"])
    place = Candidate(name="Zeltplatz Beispiel", website="", source="openstreetmap", source_url="x", raw={})
    assert check_fit(camp, place, no, None).rejected
    assert check_fit(camp, place, "Bitte Hunde nicht frei laufen lassen", None).criteria[0]["verdict"] == "unknown"


def test_not_every_dancing_school_teaches_salsa():
    school = {"name": "Tanzschule Beispiel", "amenity": "dancing_school"}
    assert on_map("Tanzschule", school) == "Karte: Tanzschule" and on_map("Salsa", school) == ""
    assert on_map("Zahnspange", {"healthcare:speciality": "orthodontics"}) == "Karte: Kieferorthopäde"
    assert on_map("Rollstuhlsport", {"wheelchair": "yes"}) == "" and on_map("schnelles Internet", {"internet_access": "wlan"}) == ""
    assert on_map("Geschirrspüler", {"name": "Porzellan Beispiel", "shop": "houseware"}) == ""
    lawyer = {"office": "lawyer"}
    assert on_map("Anwalt", lawyer) == "Karte: Anwalt" and on_map("Fachanwalt", lawyer) == ""  # a title that only an exam gives
    assert asked("Salsa in Nürnberg", ["Tanzschule"], "Nürnberg").details == ["Salsa"]


def test_what_a_place_only_may_have_has_to_be_shown():
    assert kinds_on_map("Kegelbahn", {"sport": "9pin", "leisure": "bowling_alley"}) and not kinds_on_map("Kegelbahn", {"leisure": "bowling_alley"})
    assert not kinds_on_map("Solartechnik", {"craft": "electrician"}) and any("electrician" in r for r in EXACT["solartechnik"].rules)
    assert asked("Piercing in Erfurt", ["Friseur", "Kosmetikstudio"], "Erfurt").details == ["Piercing"]


def test_a_hotel_with_a_sauna_is_a_hotel():
    found = asked("4 Sterne Hotel mit Sauna in Weimar", ["Hotel", "Ferienwohnung"], "Weimar")
    assert found.kinds == ["Hotel"] and found.details == ["4 Sterne", "Sauna"]
    found = asked("Weihnachtsfeier mit Bowling in Kassel", ["Restaurant", "Eventlocation"], "Kassel", ["Weihnachtsfeier"])
    assert found.kinds == ["Bowlingbahn", "Restaurant", "Eventlocation"] and found.details == ["Bowling"]
    found = asked("Lastenrad Werkstatt Freiburg", ["Fahrradladen"], "Freiburg")
    assert found.kinds == ["Fahrradladen"] and found.details == ["Lastenrad"]  # and no workshop for cars


def test_a_family_doctor_is_no_dentist_and_no_test_centre():
    def other(**tags):
        return is_other(["Hausarzt"], tags | {"amenity": tags.get("amenity", "doctors")})

    assert other(name="Praxis Beispiel", amenity="dentist", **{"healthcare:speciality": "general;orthodontics"})
    assert other(name="Testzentrum Beispiel") and other(name="Praxis Beispiel", **{"healthcare:speciality": "chiropractic"})
    assert not other(name="Dr. Beispiel, Allgemeinmedizin und Kardiologie") and not other(name="Dr. Beispiel")
    assert is_other(["Kanuverleih"], {"name": "Kanu-Club Beispiel"}) and not is_other(["Kanuverleih"], {"name": "Kanuverleih Beispiel"})


def test_any_shop_without_a_proof_is_no_match():
    """'Persische Lebensmittel' used to bring the locksmith next door."""
    p = TargetProfile(mode="inquiry", offer_summary="x", industries=["Einzelhandel"], regions=["Mainz"], must_have=["Zinnfiguren"])

    def shop(name: str, **raw) -> Candidate:
        return Candidate(name=name, website="", source="openstreetmap", source_url=name, raw=raw)

    nothing = check_fit(p, shop("Schlüssel Beispiel", shop="locksmith"), "Schlüssel und Schlösser", None)
    assert nothing.rejected and in_said(nothing.reason) == "Not shown: Zinnfiguren"
    assert not check_fit(p, shop("Laden Beispiel"), "Zinnfiguren aus eigener Werkstatt", None).rejected
    exact = p.model_copy(update={"industries": ["Spielzeugladen"]})
    assert not check_fit(exact, shop("Spielzeug Beispiel"), "Puppen und Autos", None).rejected  # a toy shop may have them, that is worth a question
    persian = {"shop": "convenience", "origin": "afghan;indian;german;polish;persian"}
    assert on_map("persische", persian).startswith("Karte: persisch")  # the quote names what was asked for
