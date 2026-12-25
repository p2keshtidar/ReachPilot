"""Kitchens: 'persiches Resturant' has to find Persian restaurants, not the forty nearest restaurants."""

import pytest

from reachpilot.agent.fit import check_fit
from reachpilot.facts import in_english, on_map
from reachpilot.food import kitchen_of, narrowed, on_the_menu, rules, serves
from reachpilot.instant import instant_profile
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.sources.kinds import osm_filters
from reachpilot.sources.own_map import OwnMap, matches, write


@pytest.mark.parametrize(
    ("said", "kinds"),
    [
        ("italienisch", ["Italienisches Restaurant"]),
        ("persiches Resturant", ["Persisches Restaurant"]),  # as really typed
        ("Wir suchen einen guten Italiener in Köln", ["Italienisches Restaurant"]),
        ("asiatisch oder mexikanisch", ["Asiatisches Restaurant", "Mexikanisches Restaurant"]),
        ("nicht italienisch, lieber thailändisch", ["Thailändisches Restaurant"]),
        ("chinesich für 8 Personen am Samstag", ["Chinesisches Restaurant"]),
        ("Restaurant mit persischer Küche", ["Persisches Restaurant"]),
        ("Steakhaus", ["Steak-Restaurant"]),
        ("gutbürgerlich mit Biergarten", ["Deutsches Restaurant"]),
        ("Fisch essen in Hamburg", ["Fisch-Restaurant"]),
        ("Eine türkische Familie sucht ein Restaurant für 40 Personen", ["Restaurant"]),
        ("Die Karte sollte auf Deutsch sein", ["Restaurant"]),
        ("gemütlich und ruhig, gern am Main", ["Restaurant"]),
    ],
)
def test_what_people_want_to_eat(said, kinds):
    assert narrowed(["Restaurant"], said) == kinds


def test_what_a_seller_says_about_himself_is_no_wish():
    assert narrowed(["Restaurant"], "Wir sind ein italienischer Weinhändler und beliefern Restaurants", freely=False) == ["Restaurant"]
    assert narrowed(["Restaurant"], "Wir verkaufen Öl an italienische Restaurants", freely=False) == ["Italienisches Restaurant"]


def test_only_places_to_eat_have_a_kitchen():
    assert narrowed(["Bäckerei"], "türkisch") == ["Bäckerei"] and narrowed(["Persisches Restaurant"], "persisch") == ["Persisches Restaurant"]
    assert narrowed(["Imbiss", "Bäckerei"], "türkisch") == ["Türkischer Imbiss", "Bäckerei"]
    assert kitchen_of("Pizzeria") is None and kitchen_of("Sushi-Restaurant").word == "Sushi" and rules("Zahnarzt") == ()


def test_the_question_to_the_map():
    persian = osm_filters(["Persisches Restaurant"], [])

    def found(**tags):
        return any(matches(r, {"amenity": "restaurant", "name": "Haus"} | tags) for r in persian)

    assert found(cuisine="persian") and found(cuisine="international; persian") and found(name="Restaurant Teheran")
    assert not found(cuisine="italian") and not found() and not found(name="Miranda") and not found(cuisine="persian", amenity="school")


@pytest.fixture
def town(tmp_path):
    def place(n, name, **tags):
        return ("node", n, 50.0 + n / 1000, 8.27, {"name": name, "amenity": "restaurant"} | tags)

    rows = [place(1, "Zur Post"), place(2, "Rimini", cuisine="italian"), place(3, "Barg", cuisine="persian;grill", outdoor_seating="yes")]
    write(tmp_path / "eat.db", rows, [("Mainz", 50.0, 8.27, 200_000)])
    return OwnMap(tmp_path / "eat.db")


def test_the_whole_way_from_two_words_to_the_place(town):
    p = instant_profile("persiches Resturant", "inquiry", "firms-person-tisch-reservieren--restaurant")
    assert p.industries == ["Persisches Restaurant"]
    p.regions = ["Mainz"]
    assert [c.name for c in town.search(p, 50)] == ["Barg"] and town.count(p) == 1


def test_a_diet_is_a_need_wherever_it_stands():
    goal = "firms-person-tisch-reservieren--restaurant"

    def needs(text):
        return instant_profile(text, "inquiry", goal).must_have

    assert needs("indisch, vegan") == ["veganes Essen"] and needs("Wir sind zu viert, einer von uns isst vegetarisch") == ["vegetarisches Essen"]
    assert needs("vegan oder vegetarisch") == ["veganes Essen oder vegetarisches Essen"]
    assert needs("Restaurant mit veganem Essen") == ["veganes Essen"] and needs("griechisch") == []


def test_the_map_proves_a_wish_without_a_website():
    cand = Candidate(
        name="Barg", source="openstreetmap", source_url="u", raw={"cuisine": "persian;grill", "outdoor_seating": "yes", "wheelchair": "no"}
    )
    p = TargetProfile(mode="inquiry", offer_summary="Essen", industries=["Persisches Restaurant"], must_have=["persisches Resturant", "Terrasse"])
    fit = check_fit(p, cand, "", None)
    assert [(k["verdict"], k["evidence"]) for k in fit.criteria] == [("yes", "Karte: persisch, Grill"), ("yes", "Karte: Außenplätze")]
    assert not fit.rejected and on_map("barrierefrei", cand.raw) == "" and serves("italienisch", cand.raw) == ""


def test_both_languages():
    raw = {"cuisine": "coffee_shop;persian", "diet:vegan": "yes"}
    assert on_the_menu(raw) == "Kaffee, persisch" and on_the_menu(raw, english=True) == "coffee shop, persian"
    assert in_english(on_map("veganes Essen", raw)) == "Map: vegan food"
