"""Every search asks for what fits it, and every answer acts on the search, the proof or the message."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reachpilot.app import create_app
from reachpilot.choices import BLOCKS, HOWS, _english, answered, moved, questions_of, read, same, shown, state_of
from reachpilot.concepts import TREE, get
from reachpilot.food import kitchen_of
from reachpilot.instant import instant_profile
from reachpilot.intake import filled, tally
from reachpilot.said import in_english, speaker
from reachpilot.sources.kinds import INDUSTRY_NAMES
from reachpilot.sources.own_map import OwnMap, write
from reachpilot.told import told
from tests.test_pipeline import make_services

SEARCHES = [c for c in TREE if c.mode != "audience"]
TABLE, LAWYER, JOB = "firms-person-tisch-reservieren--restaurant", "firms-person-anwalt-finden", "firms-person-stelle-finden"


def profile(text, concept):
    return instant_profile(text, get(concept).mode, concept)


def form(p, **answers):
    """What the browser sends when the form is opened and these answers are given. Keys: the question without 'q-'."""
    s = state_of(p)
    typed = {
        "offer_summary": [p.offer_summary],
        "industries": [", ".join(s.kinds)],
        "regions": [", ".join(p.regions)],
        "must_have": ["\n".join(s.must)],
    }
    typed |= {
        "nice_to_have": [", ".join(s.nice)],
        "exclusions": [", ".join(s.no)],
        "details": ["\n".join(s.details)],
        "radius_km": [str(p.radius_km)],
    }
    given = dict(s.chosen)
    for q in questions_of(p.concept, p.mode):
        if q.how == "time" and s.chosen[q.key]:
            given |= {f"{q.key}-day": [s.chosen[q.key][0]], f"{q.key}-hour": [s.chosen[q.key][1]]}
    return typed | given | {f"q-{k.replace('_', '-')}": v for k, v in answers.items()}


# --- the table of questions


@pytest.mark.parametrize("concept", [c.id for c in SEARCHES])
def test_every_search_has_questions_of_its_own(concept):
    questions = questions_of(concept)
    assert len(questions) >= 2 and len({q.key for q in questions}) == len(questions)
    assert all(q.how in HOWS and bool(q.choices) == (q.how not in ("time", "seats", "note")) for q in questions)
    kinds = [c.word for q in questions if q.how == "kind" for c in q.choices]
    assert all(k in INDUSTRY_NAMES or kitchen_of(k) for k in [*kinds, *(k for q in questions for c in q.choices for k in c.kinds)])


def test_the_table_fits_the_goals_and_is_complete_in_english():
    names = {c.id.split("-", 1)[1] for c in SEARCHES}
    assert set(BLOCKS) <= names and {n for n in names if "--" not in n} <= set(BLOCKS)
    for name, block in BLOCKS.items():
        assert block.dropped <= {q.text for q in BLOCKS[name.split("--")[0]].questions}, name
    said = {q.text for b in BLOCKS.values() for q in b.questions} | {c.label for b in BLOCKS.values() for q in b.questions for c in q.choices}
    assert said == set(_english())


def test_every_answer_in_own_words_has_a_name_in_the_message():
    for c in SEARCHES:
        said = [q.said for q in questions_of(c.id) if q.how == "note"]
        assert all(said) and len(set(said)) == len(said), c.id  # "Budget: 8.000 €", and never twice the same name
        assert not any(set(x) & set(":?!.") for x in said), c.id


def test_an_answer_from_before_the_names_is_found_again():
    p = profile("Anwalt in Köln", LAWYER).model_copy(update={"details": "Gibt es eine Frist? bis Montag\nIch habe schon einen Bescheid."})
    s = state_of(p)
    assert s.chosen["q-gibt-es-eine-frist"] == ["bis Montag"] and s.details == ["Ich habe schon einen Bescheid."]
    assert filled(p, form(p, gibt_es_eine_frist=["bis Montag"])).details.splitlines()[0] == "Frist: bis Montag"


def test_a_mistake_in_the_table_names_its_line():
    with pytest.raises(ValueError, match="Zeile 2"):
        read("[person-x]\nWas? | wie | dies; das")
    with pytest.raises(ValueError, match="Zeile 1"):
        read("@a: @b")


def test_a_sub_goal_asks_its_own_questions_first_and_no_kind_twice():
    table = [q.text for q in questions_of(TABLE)]
    assert table[:3] == ["Welche Küche?", "Oder ein bestimmtes Gericht?", "Wann?"] and table[-1].startswith("An welchem Datum")
    bar = [q.text for q in questions_of("firms-person-tisch-reservieren--bar")]
    assert "Welche Küche?" not in bar and bar[0] == "Wo?"
    assert not any(q.how == "kind" for q in questions_of("firms-person-handwerker-finden--elektriker"))  # the sub-goal says it already
    assert "Welches Rechtsgebiet?" not in [q.text for q in questions_of(f"{LAWYER}--mietrecht")]
    assert [q.how for q in questions_of("offers")] == ["note"] * 3  # a search from before the goals


# --- what is typed is chosen already


@pytest.mark.parametrize(
    ("text", "concept", "chosen"),
    [
        ("persiches Resturant in Frankfurt", TABLE, {"welche-kueche": ["Persisches Restaurant"]}),
        ("italienisch mit Terrasse samstags abends in Köln", TABLE, {"was-ist-dir-wichtig": ["Terrasse"], "wann": ["samstags", "abends"]}),
        ("vegan essen in Bonn", TABLE, {"welches-essen": ["veganes Essen"]}),
        ("türkischsprachiger Anwalt in Berlin für Scheidung", f"{LAWYER}--familienrecht", {"worum-genau": ["Scheidung"]}),
        ("Geigenunterricht in Kassel", "firms-person-kurs-oder-schule-finden--musikunterricht", {"welches-instrument": ["Geige"]}),
        ("Hausarzt in Frankfurt der Farsi spricht", "firms-person-praxis-finden--hausarzt", {"welche-sprache": ["Persisch"]}),
        ("Pflegefachkraft in Mainz, ohne Nachtdienst", JOB, {"was-soll-nicht-sein": ["Nachtdienst"]}),
        ("Eigentumswohnung in Offenbach", "firms-person-wohnung-oder-haus-finden--kaufen", {"was-suchst-du": ["Eigentumswohnung"]}),
        ("4 Sterne Hotel mit Sauna in Weimar", "firms-person-reise-planen--unterkunft", {"wie-viele-sterne": ["4 Sterne"]}),
        ("Tagungsraum für 100 Personen in Kassel", "firms-company-ort-fuer-eine-veranstaltung--seminar", {"fuer-wie-viele-personen": ["100"]}),
        ("Geburtstag auf der Kegelbahn in Dortmund", "firms-person-ort-fuer-eine-feier--geburtstag", {"wo-moechtest-du-feiern": ["Kegelbahn"]}),
    ],
)
def test_the_form_is_filled_with_what_was_typed(text, concept, chosen):
    s = state_of(profile(text, concept))
    assert {k: s.chosen[f"q-{k}"] for k in chosen} == chosen
    assert not set(s.must) & {w for words in s.chosen.values() for w in words}


def test_nothing_changed_means_the_same_search():
    """For every request of the evaluation: whoever opens the form and starts gets exactly what they typed."""
    for line in Path("eval/searches.tsv").read_text(encoding="utf-8").splitlines():
        goal, sub, text = (line.split("\t") + ["", "", ""])[:3]
        concept = next((c.id for c in TREE if c.id.startswith(f"{goal}--") and c.micro[0] == sub), goal)
        if line.startswith("#") or not text or (p := profile(text, concept)) is None:
            continue
        after = filled(p, form(p))
        assert sorted(after.industries) == sorted(p.industries), text
        assert set(after.must_have) == set(p.must_have), text
        assert all(any(same(n, a) for a in [*after.nice_to_have, *after.must_have]) for n in p.nice_to_have), text


def test_the_same_wish_in_other_words():
    assert same("Hunde", "Hund") and same("Geigenunterricht", "Geige") and same("Cocktail", "Cocktails") and same("Farsi", "Persisch")
    assert not same("Brunch", "Frühstück") and not same("Unternehmensberatung", "Organisationsentwicklung")  # only one way round


# --- what an answer does


def test_a_kitchen_takes_the_place_of_any_restaurant():
    p = profile("Restaurant in Frankfurt", TABLE)
    assert p.industries == ["Restaurant"] and state_of(p).kinds == []
    after = filled(p, form(p, welche_kueche=["Persisches Restaurant", "Libanesisches Restaurant"]))
    assert after.industries == ["Persisches Restaurant", "Libanesisches Restaurant"]


def test_the_usual_places_are_no_ticks_somebody_has_to_take_away():
    friends = "people-person-freunde-finden"
    p = profile("Freunde finden in Kassel", friends)
    usual = ["Gemeindezentrum", "Sportverein", "Volkshochschule", "Spieleladen"]
    assert p.industries == usual and state_of(p).kinds == [] and state_of(p).chosen["q-wo-triffst-du-gern-leute"] == []
    assert filled(p, form(p)).industries == usual
    assert filled(p, form(p, wo_triffst_du_gern_leute=["Kletterhalle"])).industries == ["Kletterhalle"]
    assert filled(p, form(p, was_wollt_ihr_zusammen_machen=["Tanzen"])).industries == [*usual, "Tanzschule"]  # an answer brings its places along


def test_a_hobby_has_to_be_shown_and_leads_to_its_clubs():
    p = profile("Partner für ein Hobby in Kassel", "people-person-partner-fuer-ein-hobby")
    after = filled(p, form(p, welches_hobby=["Tennis", "Schach"]))
    assert after.must_have == ["Tennis oder Schach"] and after.industries[-2:] == ["Tennisverein", "Schachverein"]


def test_one_of_several_languages_is_enough():
    p = profile("Anwalt in Köln", LAWYER)
    after = filled(p, form(p, welche_sprache_soll_der_anwalt_sprechen=["Türkisch", "Arabisch", "Persisch"], was_ist_dir_wichtig=["Fachanwalt"]))
    assert after.must_have == ["Fachanwalt", "Türkisch oder Arabisch oder Persisch"]
    assert after.details == "Wichtig ist mir: Fachanwalt, Türkisch, Arabisch oder Persisch"
    assert told(after.must_have[1], "Wir sprechen Deutsch und Arabisch") and not told(after.must_have[1], "Wir sprechen Deutsch")
    again = state_of(after)
    assert again.chosen["q-welche-sprache-soll-der-anwalt-sprechen"] == ["Türkisch", "Arabisch", "Persisch"] and again.details == []


def test_time_people_and_notes():
    p = profile("Restaurant in Mainz", TABLE)
    given = form(p, wann_day=["freitags"], wann_hour=["um 19 Uhr"], fuer_wie_viele_personen=["12"])
    given["q-an-welchem-datum-und-zu-welchem-anlass"] = ["12. März, Geburtstag"]
    after = filled(p, given)
    assert after.must_have == ["freitags um 19 Uhr geöffnet", "Platz für 12 Personen"]
    assert after.details.splitlines() == [
        "Wir sind 12 Personen",
        "Datum und Anlass: 12. März, Geburtstag",
        "Wichtig ist mir: am liebsten freitags um 19 Uhr",
    ]
    s = state_of(after)
    assert s.chosen["q-wann"] == ["freitags", "um 19 Uhr"] and s.chosen["q-fuer-wie-viele-personen"] == ["12"] and s.details == []
    few = filled(p, form(p, fuer_wie_viele_personen=["4"]))  # a table for four stands everywhere, so it is no demand
    assert few.must_have == [] and few.details == "Wir sind 4 Personen"
    assert filled(p, form(p, fuer_wie_viele_personen=["viele"], wann_hour=["irgendwann"])).must_have == []


def test_a_job_without_night_shifts():
    p = profile("Pflegefachkraft in Mainz", JOB)
    after = filled(p, form(p, was_soll_nicht_sein=["Nachtdienst", "Zeitarbeit"], was_ist_dir_wichtig=["Homeoffice"]))
    assert after.must_have == ["Ohne Nachtdienst"] and after.exclusions == ["Nachtdienst", "Zeitarbeit"]
    assert after.own_wishes() == ["Homeoffice"] and after.details == ""  # an application does not begin with wishes


def test_a_chosen_wish_counts_even_if_the_goal_brings_it_along():
    concept = "firms-group-sponsoren-finden"
    p = profile("Unser Chor in Hanau sucht Sponsoren", concept)
    assert "Spenden" in p.nice_to_have and "Spenden" not in p.own_wishes()
    assert "Spenden" in filled(p, form(p, was_passt_zu_euch=["Spenden"])).own_wishes()


def test_the_kind_means_what_it_means_when_it_is_typed():
    concept = "firms-person-ort-fuer-eine-feier--geburtstag"
    p = profile("Geburtstag in Bonn", concept)
    after = filled(p, form(p, wo_moechtest_du_feiern=["Kegelbahn"]))
    assert after.industries[0] == "Kegelbahn" and "Restaurant" in after.industries and "Kegelbahn" in after.must_have  # with a lane
    assert state_of(after).chosen["q-wo-moechtest-du-feiern"] == ["Kegelbahn"]
    both = filled(p, form(p, wo_moechtest_du_feiern=["Kegelbahn", "Cafe"]))
    assert both.industries == ["Cafe", "Kegelbahn"] and "Kegelbahn" not in both.must_have  # a café without one is fine too


def test_an_answer_brings_along_who_has_it():
    p = profile("Maschine leihen in Stuttgart", "firms-person-etwas-leihen-oder-mieten--werkzeug-und-maschinen")
    after = filled(p, form(p, was_brauchst_du=["Minibagger"]))
    assert "Baumaschinenverleih" in after.industries and after.must_have == ["Minibagger"]
    own = filled(p, form(p, wen=["Baumarkt"], was_brauchst_du=["Minibagger"]))
    assert own.industries == ["Baumarkt"]  # whoever chooses the kind of place gets this one only
    shops = profile("Lebensmittel in Frankfurt", "firms-person-geschaeft-finden")
    assert filled(shops, form(shops, lebensmittel_aus_welcher_kueche=["türkisch"])).industries == ["Lebensmittelladen", "Supermarkt"]
    cook = profile("Catering in Frankfurt", "firms-person-dienstleister-fuer-die-feier--catering")
    persian = filled(cook, form(cook, welche_kueche=["Persisch"]))
    assert persian.industries == ["Catering", "Persisches Restaurant"] and persian.must_have[-2:] == ["Persisch", "Catering"]
    car = profile("Werkstatt in Kassel", "firms-person-auto-oder-fahrrad-reparieren--auto")
    assert filled(car, form(car, welche_marke=["BMW"])).industries == ["Werkstatt", "Autohaus"]


def test_the_field_of_law_of_the_goal_stays_without_a_line_of_its_own():
    p = profile("Anwalt in Bonn, Eigenbedarf", f"{LAWYER}--mietrecht")
    assert "Mietrecht" in p.must_have and "Mietrecht" not in state_of(p).must
    assert "Mietrecht" in filled(p, form(p, worum_genau=["Mietminderung"])).must_have


def test_another_sub_goal_keeps_what_was_chosen():
    p = profile("Restaurant mit Terrasse in Bonn", TABLE)
    now = filled(p, form(p, welche_kueche=["Persisches Restaurant"], was_ist_dir_wichtig=["Terrasse", "Hund"]))
    to = "firms-person-tisch-reservieren--bar"
    bar = moved(now, to, instant_profile("Restaurant mit Terrasse in Bonn", "inquiry", to))
    assert bar.concept == to and bar.industries == ["Bar"] and bar.must_have == ["Terrasse", "Hund"] and bar.regions == ["Bonn"]
    law = moved(profile("Anwalt in Köln für Mietrecht", f"{LAWYER}--mietrecht"), f"{LAWYER}--erbrecht", None)
    assert law.must_have == ["Erbrecht"] and law.industries == ["Anwalt"]


def test_wishes_read_well_in_both_languages():
    assert shown("Türkisch oder Arabisch oder Persisch") == "Türkisch, Arabisch oder Persisch"
    assert speaker("de")("Zimmer frei oder nicht oder doch") == "Zimmer frei oder nicht oder doch"  # only words of the form
    assert in_english("Türkisch oder Arabisch") == "Turkish or Arabic" and in_english("Hund") == "dogs allowed"
    assert in_english("Ohne Nachtdienst") == "no night shifts"


# --- the page and the numbers beside the choices


@pytest.fixture
def own_map(tmp_path):
    places = [
        ("node", 1, 50.11, 8.68, {"name": "Shiraz", "amenity": "restaurant", "cuisine": "persian", "outdoor_seating": "yes"}),
        ("node", 2, 50.12, 8.68, {"name": "Teheran Grill", "amenity": "restaurant", "cuisine": "persian"}),
        ("node", 3, 50.12, 8.69, {"name": "Da Enzo", "amenity": "restaurant", "cuisine": "italian", "outdoor_seating": "yes", "diet:vegan": "yes"}),
        ("node", 4, 50.12, 8.67, {"name": "HNO-Praxis am Main", "amenity": "doctors"}),
        ("node", 5, 50.12, 8.66, {"name": "Dr. Beispiel", "amenity": "doctors"}),
        ("node", 6, 51.31, 9.48, {"name": "Isfahan", "amenity": "restaurant", "cuisine": "persian"}),
    ]
    write(tmp_path / "places.db", places, [("Frankfurt am Main", 50.11, 8.68, 770_000), ("Kassel", 51.31, 9.48, 200_000)])
    return OwnMap(tmp_path / "places.db")


def test_the_number_beside_every_choice(own_map):
    p = profile("Restaurant in Frankfurt", TABLE)
    counted = tally(filled(p, form(p, was_ist_dir_wichtig=["Terrasse"])), own_map)
    assert counted["places"] == 3 and counted["proven"] == 2
    assert counted["kinds"]["Persisches Restaurant"] == 2 and counted["kinds"]["Griechisches Restaurant"] == 0
    assert counted["wishes"]["Terrasse"] == 2 and counted["wishes"]["veganes Essen"] == 1 and "separater Raum" not in counted["wishes"]
    assert tally(p.model_copy(update={"regions": []}), own_map) == {} == tally(p, None)
    assert tally(p.model_copy(update={"regions": ["Nirgendwo"]}), own_map) == {}
    assert "places" not in tally(p.model_copy(update={"industries": []}), own_map)  # nobody is chosen yet: that is no empty map
    assert tally(p.model_copy(update={"sources": ["awards"]}), own_map) == {}  # there no map is asked
    two = tally(p.model_copy(update={"regions": ["Frankfurt am Main", "Kassel"]}), own_map)
    assert two["places"] == 4 and two["proven"] is None


def test_an_ear_doctor_is_not_any_doctor(own_map):
    p = profile("HNO-Arzt in Frankfurt", "firms-person-praxis-finden--facharzt")
    assert p.industries == ["HNO-Arzt"] and [c.name for c in own_map.search(p, 10)] == ["HNO-Praxis am Main"]


@pytest.fixture
def client(settings, own_map):
    services = make_services()
    services.quick, services.sources = True, {"openstreetmap": own_map}
    with TestClient(create_app(settings, services=services)) as c:
        yield c


def checked(page: str) -> list[str]:
    return re.findall(r'<input type="(?:checkbox|radio)" name="q-[\w-]+" value="([^"]+)" checked>', page)


def test_the_page_shows_the_choices_and_acts_on_them(client):
    page = client.post(
        "/campaigns", data={"concept": "firms-person-tisch-reservieren", "description": "persisches Restaurant mit Terrasse in Frankfurt"}
    )
    assert (
        checked(page.text) == ["Persisches Restaurant", "Terrasse"] and "Welche Küche?" in page.text and 'aria-pressed="true">Restaurant' in page.text
    )
    url = str(page.url)
    counted = client.post(
        url.replace("/campaigns", "/api/campaigns") + "/choices",
        data={"industries": "", "regions": "Frankfurt am Main", "q-welche-kueche": "Italienisches Restaurant"},
    )
    assert counted.json()["places"] == 1 and counted.json()["kinds"]["Persisches Restaurant"] == 2
    answers = {
        "offer_summary": "Tisch in Frankfurt",
        "regions": "Frankfurt am Main",
        "q-welche-kueche": "Persisches Restaurant",
        "q-welches-essen": "veganes Essen",
    }
    client.post(f"{url}/start", data=answers)
    data = client.get(url.replace("/campaigns", "/api/campaigns")).json()
    assert data["profile"]["industries"] == ["Persisches Restaurant"] and data["profile"]["must_have"] == ["veganes Essen"]
    assert {o["name"] for o in data["organisations"]} == {"Shiraz", "Teheran Grill"}
    again = client.post(f"{url}/refine")
    assert checked(again.text) == ["Persisches Restaurant", "veganes Essen"]


def test_another_sub_goal_brings_other_questions(client):
    page = client.post("/campaigns", data={"concept": "firms-person-tisch-reservieren", "description": "Restaurant mit Terrasse in Frankfurt"})
    url, form_ = str(page.url), {"offer_summary": "Restaurant mit Terrasse in Frankfurt", "regions": "Frankfurt", "q-was-ist-dir-wichtig": "Hund"}
    bar = client.post(f"{url}/goal", data=form_ | {"to": "firms-person-tisch-reservieren--bar"})
    assert str(bar.url) == url and "Cocktails" in bar.text and "Welche Küche?" not in bar.text and "Hund" in checked(bar.text)
    assert client.post(f"{url}/goal", data=form_ | {"to": JOB}).status_code == 404
    client.post(f"{url}/start", data=form_ | {"industries": "Bar"})
    assert client.post(f"{url}/goal", data=form_ | {"to": "firms-person-tisch-reservieren"}).status_code == 409


def test_the_page_in_english(client):
    page = client.post("/campaigns", data={"concept": "firms-person-tisch-reservieren", "description": "Restaurant in Frankfurt"})
    english = client.get(f"{page.url}?lang=en").text
    assert (
        "Which cuisine?" in english
        and "<em>Persian</em>" in english
        and ">at 19:00<" in english
        and "How many people" in english.replace("For how many people", "How many people")
    )
    assert 'value="Persisches Restaurant"' in english  # what is looked for stays German


def test_a_form_that_lacks_the_place_keeps_every_answer(client):
    page = client.post("/campaigns", data={"concept": LAWYER, "description": "Anwalt in Frankfurt"})
    r = client.post(
        f"{page.url}/start",
        data={"offer_summary": "Anwalt", "regions": "", "q-welches-rechtsgebiet": ["Mietrecht", "Erbrecht"], "q-gibt-es-eine-frist": "bis Mai"},
    )
    assert r.status_code == 422 and checked(r.text) == ["Mietrecht", "Erbrecht"] and 'value="bis Mai"' in r.text


def test_answered_needs_no_question():
    p = profile("Restaurant in Mainz", TABLE).model_copy(update={"concept": "", "mode": "inquiry"})
    assert answered(p, {}, p).industries == p.industries
