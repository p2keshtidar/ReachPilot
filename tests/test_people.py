"""Goals about people: the sentence tells of the user, not of the place that is looked for. Only what the questions of the goal know counts."""

import pytest

from reachpilot.choices import moved, state_of
from reachpilot.concepts import BY_ID, TREE
from reachpilot.instant import instant_profile
from reachpilot.intake import filled
from tests.test_choices import form

PEOPLE = [c for c in TREE if c.own_matter]
CLUBS = ["Verein", "Volkshochschule", "Gemeindezentrum"]
OLD_TIMES = ["Museum", "Bibliothek", "Seniorenheim", "Zeitung"]
SHOPS = ["Buchhandlung", "Geschenkeladen", "Feinkostladen"]


def read(concept: str, text: str):
    return instant_profile(text, BY_ID[f"people-{concept}"].mode, f"people-{concept}")


@pytest.mark.parametrize(
    ("concept", "text", "kinds", "must"),
    [
        # the user's own bakery, own café or own flat is nothing to look for
        ("company-offene-stelle-bekannt-machen", "Unsere Bäckerei in Fulda sucht eine Verkäuferin", ["Personalvermittlung", "Berufsschule"], []),
        ("company-freie-termine-fuellen", "Unser Kosmetikstudio in Soest hat Termine frei", ["Hotel", "Sportverein", "Fitnessstudio"], []),
        ("person-zeitzeugen-und-erinnerungen-finden", "Ich schreibe über das alte Kino in Zeitz", OLD_TIMES, []),
        ("company-vorbestellungen-sammeln", "Wir wollen für unser Kochbuch in Kassel Vorbestellungen sammeln", SHOPS, []),
        # what is asked for has to be shown, and brings its places along
        ("person-partner-fuer-ein-hobby", "Tennispartner in Frankfurt gesucht", [*CLUBS, "Tennisverein"], ["Tennis"]),
        ("person-partner-fuer-ein-hobby", "Ich laufe in Kassel und suche Leute, die mitlaufen", [*CLUBS, "Leichtathletik"], ["Laufen"]),
        # a place where people want to meet is looked for
        ("person-eigene-gruppe-gruenden", "Ich möchte in Weiden einen Lesekreis gründen, in einem Café", ["Cafe"], []),
        ("person-etwas-verkaufen-oder-suchen--verkaufen", "Ich verkaufe in Augsburg ein Kinderfahrrad", ["Fahrradladen"], ["Ankauf"]),
        ("person-ehrenamt-finden", "Ich möchte mittwochs in Kassel ehrenamtlich helfen", ["Gemeindezentrum", "Verein", "Stiftung"], ["Ehrenamt"]),
    ],
)
def test_a_sentence_about_oneself(concept, text, kinds, must):
    p = read(concept, text)
    assert p.must_have == must and p.industries == kinds
    after = filled(p, form(p))  # whoever changes nothing in the form gets the same search
    assert sorted(after.industries) == sorted(p.industries) and after.must_have == p.must_have and after.details == p.details


def test_what_was_typed_is_ticked_and_stands_in_the_message():
    p = read("person-vermisstes-wiederfinden", "Ich habe meinen Schlüssel und mein Handy in Kassel verloren")
    assert p.details == "Vermisst wird: Schlüssel, Handy" and state_of(p).chosen["q-was-wird-vermisst"] == ["Schlüssel", "Handy"]
    assert p.must_have == ["Fundbüro"] and "Schlüssel" not in p.nice_to_have  # no town hall has to show the key
    after = filled(p, form(p, was_wird_vermisst=["Brille"]))
    assert after.details == "Vermisst wird: Brille" and state_of(after).chosen["q-was-wird-vermisst"] == ["Brille"] and state_of(after).details == []


def test_an_answer_that_is_taken_back_takes_its_places_along():
    p = read("person-freunde-finden", "Ich koche gern und suche in Offenbach Leute für Kino")
    usual = BY_ID["people-person-freunde-finden"].industries
    assert p.industries == [*usual, "Kochschule", "Kino"] and state_of(p).kinds == [] and state_of(p).brought == ["Kochschule", "Kino"]
    assert filled(p, form(p, was_wollt_ihr_zusammen_machen=["Kino"])).industries == [*usual, "Kino"]
    assert filled(p, form(p, wo_triffst_du_gern_leute=["Cafe"])).industries == ["Cafe"]


@pytest.mark.parametrize("concept", [c.id for c in PEOPLE])
def test_every_example_is_understood_and_opens_the_same_form_again(concept):
    p = instant_profile(BY_ID[concept].example, "inquiry", concept)
    assert p is not None and p.industries
    after = filled(p, form(p))
    assert sorted(after.industries) == sorted(p.industries) and after.details == p.details and set(after.must_have) == set(p.must_have)


def test_another_sub_goal_keeps_the_answers_but_not_the_places_they_brought():
    p = read("person-freunde-finden", "Ich tanze gern und suche in Kassel Leute")
    assert "Tanzschule" in p.industries

    def to(sub: str):
        concept = f"people-person-freunde-finden--{sub}"
        return moved(p, concept, instant_profile(p.offer_summary, "inquiry", concept))

    assert "Tanzschule" in to("ab-60").industries and "Tanzen" in to("ab-60").nice_to_have  # that sub-goal asks for it too
    assert to("brieffreundschaft").industries == BY_ID["people-person-freunde-finden--brieffreundschaft"].industries


def test_a_small_word_is_no_town():
    assert read("group-veranstaltung-bewerben", "Unser Chor gibt ein Konzert in der Stadtkirche Darmstadt").regions == ["Darmstadt"]
