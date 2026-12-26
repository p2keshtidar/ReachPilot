"""'Zahnarzt samstags', 'Bar bis 2 Uhr': the hours on the map and on the website decide."""

import pytest

from reachpilot.agent.fit import check_fit, map_proof
from reachpilot.agent.skim import points
from reachpilot.instant import instant_profile
from reachpilot.profile import TargetProfile
from reachpilot.said import in_english
from reachpilot.sources.base import Candidate
from reachpilot.times import is_time, open_then, site_week, times_in


@pytest.mark.parametrize(
    ("text", "wish"),
    [
        ("Zahnarzt samstags in Berlin", "samstags geöffnet"),
        ("Tisch für 4 am Samstagabend in Köln", "samstags abends geöffnet"),
        ("Restaurant nach 22 Uhr in Mainz", "nach 22 Uhr geöffnet"),
        ("Fitnessstudio 24 Stunden Kassel", "rund um die Uhr geöffnet"),
        ("Bäckerei am Wochenende", "am Wochenende geöffnet"),
        ("Hausarzt mit Abendsprechstunde", "abends geöffnet"),
        ("Restaurant für 20 Personen", ""),
        ("Abendessen in Köln", ""),
        ("Hotel ab 50 Euro", ""),
    ],
)
def test_a_wish_about_the_time(text, wish):
    assert times_in(text) == wish and (is_time(wish) or not wish)


def test_a_craftsman_comes_to_you_so_his_hours_do_not_matter():
    assert times_in("Fensterputzer am Samstag in Kiel", visit=False) == "" and times_in("Notar samstags geöffnet", visit=False)
    p = instant_profile("Elektriker am Samstag in Kassel", "inquiry", "firms-person-handwerker-finden--elektriker")
    assert p.must_have == []
    p = instant_profile("Zahnarzt mit Abendsprechstunde in Mainz", "inquiry", "firms-person-praxis-finden--zahnarzt")
    assert p.must_have == ["abends geöffnet"]


@pytest.mark.parametrize(
    ("wish", "verdict", "hours"),
    [
        ("samstags geöffnet", "yes", "Karte: Samstag 09:00–13:00"),
        ("sonntags geöffnet", "no", "Karte: Sonntag geschlossen"),
        ("nach 17 Uhr geöffnet", "yes", "Karte: Montag 08:00–12:00, 14:00–18:00; Dienstag 08:00–12:00, 14:00–18:00"),
        ("montags abends geöffnet", "no", "Karte: Montag 08:00–12:00, 14:00–18:00"),
        ("am Wochenende geöffnet", "yes", "Karte: Samstag 09:00–13:00"),
    ],
)
def test_the_map_knows_the_hours(wish, verdict, hours):
    assert open_then(wish, {"opening_hours": "Mo-Fr 08:00-12:00,14:00-18:00; Sa 09:00-13:00"}) == {"verdict": verdict, "evidence": hours}


def test_a_bar_that_closes_after_midnight():
    assert open_then("bis 2 Uhr geöffnet", {"opening_hours": "Mo-Su 18:00-03:00"})["verdict"] == "yes"
    assert open_then("bis 2 Uhr geöffnet", {"opening_hours": "Mo-Su 18:00-23:00"})["verdict"] == "no"
    assert open_then("samstags geöffnet", {}) is None


def test_hours_as_a_website_writes_them():
    page = "Öffnungszeiten\nMontag – Freitag\n9:00 – 18:00 Uhr\nSamstag 10 – 14 Uhr\nSonntag Ruhetag\nTelefon 069 123456"
    assert site_week(page).days == [[(540, 1080)]] * 5 + [[(600, 840)], []]
    assert open_then("samstags geöffnet", {}, page) == {"verdict": "yes", "evidence": "Website: Samstag 10:00–14:00"}
    assert open_then("sonntags geöffnet", {}, page)["verdict"] == "no"
    assert site_week("Seit 1998-2004. Mo. bis So. 11.30 - 23.00 Uhr durchgehend warme Küche").days == [[(690, 1380)]] * 7
    week = site_week("Mo, Di, Do 8.00-12.00 und 14.00-18.00 Uhr Mi, Fr 8.00-13.00 Uhr").days
    assert week[0] == week[1] == week[3] == [(480, 720), (840, 1080)] and week[2] == week[4] == [(480, 780)] and not week[5]
    assert site_week("Rufen Sie uns an") is None


def test_who_is_closed_then_is_ruled_out_and_who_is_open_comes_first():
    p = TargetProfile(mode="inquiry", offer_summary="Zahnarzt samstags", industries=["Zahnarzt"], regions=["Mainz"], must_have=["samstags geöffnet"])

    def dentist(hours: str) -> Candidate:
        return Candidate(name="Praxis Beispiel", website="", source="openstreetmap", source_url="x", raw={"opening_hours": hours})

    open_, shut, silent = dentist("Mo-Sa 09:00-18:00"), dentist("Mo-Fr 09:00-18:00"), dentist("")
    assert [map_proof(p, c) for c in (open_, shut, silent)] == [1, -1, 0]
    assert points(p, "Praxis", open_.raw) == 1 and points(p, "Praxis", shut.raw) == -1
    assert check_fit(p, shut, "", None).rejected and not check_fit(p, open_, "", None).rejected


def test_times_in_english():
    assert in_english("samstags abends geöffnet") == "open on Saturdays in the evening"
    assert in_english("nach 20 Uhr geöffnet") == "open after 20:00" and in_english("am Wochenende geöffnet") == "open at the weekend"
    assert in_english("Karte: Samstag 09:00–13:00; Sonntag geschlossen") == "Map: Saturday 09:00–13:00; Sunday closed"


def test_other_wishes_beside_the_time_are_kept():
    def must(text: str, goal: str) -> list[str]:
        return instant_profile(text, "inquiry", f"firms-person-{goal}").must_have

    table, dentist = "tisch-reservieren--restaurant", "praxis-finden--zahnarzt"
    assert must("italienisches Resturant mit Terrasse sonntags offen in Mainz", table) == ["Terrasse", "sonntags geöffnet"]
    assert must("Zahnarzt mit Abendsprechstunde in Köln der Türkisch spricht", dentist) == ["Türkisch", "abends geöffnet"]
    assert must("Zahnarzt für Angstpatienten samstags geöffnet in Mainz", dentist) == ["Angstpatienten", "samstags geöffnet"]
    assert must("indisch vegan mit Lieferung Mainz", table) == ["Lieferung", "veganes Essen"]
    assert must("Friseur ohne Termin in Mainz", "friseur-oder-kosmetik-finden--friseur") == ["Besuch ohne Termin"]


def test_a_slip_in_the_hours_says_nothing():
    assert open_then("abends geöffnet", {"opening_hours": "Mo-Fr 12:00-12:00"}) is None
    assert open_then("rund um die Uhr geöffnet", {"opening_hours": "Mo-Su 00:00-24:00"})["verdict"] == "yes"
