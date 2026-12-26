"""One wrong letter does not lead to an empty page, and right words stay as they are."""

import re
from pathlib import Path

import pytest

from reachpilot.instant import instant_profile
from reachpilot.intent import by_place, find_goals
from reachpilot.spelling import distance, mended, right


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("fahrad werkstat münster", "fahrrad werkstatt münster"),
        ("persiches Resturant", "persiches Restaurant"),
        ("Zahnartz in Kassel", "Zahnarzt in Kassel"),
        ("kinderazt in Mainz", "kinderarzt in Mainz"),
        ("Physioterapie", "Physiotherapie"),
        ("fitnesstudio", "fitnessstudio"),
        ("Hebame in Bonn", "Hebamme in Bonn"),
    ],
)
def test_typing_errors(typed, meant):
    assert mended(typed) == meant


@pytest.mark.parametrize("word", "Gynäkologin Boule Pilates Hüpfburg Kinderärzte Bäcker Notare Drohnenflug Schlagzeuglehrer".split())
def test_right_words_stay(word):
    assert mended(word) == word


def test_our_own_texts_are_left_alone():
    words = set(re.findall(r"[^\W\d_]{6,}", Path("README.md").read_text(encoding="utf-8")))
    assert sum(bool(right(w)) for w in words) <= 3


def test_distance():
    assert distance("zahnartz", "zahnarzt", 1) == 1 and distance("haus", "maus", 1) == 1 and distance("haus", "garten", 1) == 2


def test_the_form_understands_a_typing_error_and_keeps_what_was_typed():
    p = instant_profile("kinderazt in Mainz", "inquiry", "firms-person-praxis-finden--facharzt")
    assert p.industries == ["Kinderarzt"] and p.offer_summary == "kinderazt in Mainz"


@pytest.mark.parametrize(
    ("text", "goal"),
    [
        ("Irish Pub in Frankfurt", "firms-person-tisch-reservieren--bar"),
        ("persiches Resturant", "firms-person-tisch-reservieren--restaurant"),
        ("Stuckateur in Stuttgart", "firms-person-handwerker-finden"),
        ("Gynäkologin in Mannheim", "firms-person-praxis-finden--facharzt"),
        ("Waldkindergarten in Worms", "firms-person-betreuung-finden--kita-platz"),
        ("Comicladen in Hamburg", "firms-person-geschaeft-finden"),
        ("BMW Werkstatt in Kassel", "firms-person-auto-oder-fahrrad-reparieren--auto"),
        ("Hochzeit im Schloss für 80 Gäste", "firms-person-ort-fuer-eine-feier--hochzeit"),
    ],
)
def test_the_start_page_knows_what_a_named_place_is_for(text, goal):
    assert by_place(mended(text)) == goal and find_goals(text)[0].id.split("--")[0] == goal.split("--")[0]


@pytest.mark.parametrize("text", ["Software für Dachdecker", "Minijob als Kellner im Restaurant", "Wir liefern an Cafés", "Die Praxis schließt"])
def test_who_offers_something_does_not_look_for_the_place(text):
    assert by_place(text) == ""
