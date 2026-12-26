"""The picture above the questions and the pictures on the answers: whoever adds an answer or a goal sees here what is still missing."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reachpilot import pictures
from reachpilot.app import create_app
from reachpilot.choices import BLOCKS
from reachpilot.concepts import TREE
from tests.test_pipeline import make_services

ROOT = Path(pictures.__file__).parent
SPRITE = set(re.findall(r'<symbol id="([^"]+)"', (ROOT / "static/pictures.svg").read_text(encoding="utf-8")))
DRAWN = set(re.findall(r"{% macro (\w+)\(", (ROOT / "templates/_worlds.html").read_text(encoding="utf-8")))
ANSWERS = [(b, q, c) for b in BLOCKS.values() for q in b.questions for c in q.choices]


def test_every_answer_has_a_picture_except_makes_of_cars():
    without = {q.text for _, q, c in ANSWERS if not pictures.picture(c, q.text)}
    assert all("Marke" in q for q in without), without


def test_every_picture_is_in_the_file_the_browser_loads():
    wanted = {pictures.picture(c, q.text) for _, q, c in ANSWERS} - {"", "-"} | set(pictures.EXTRA)
    assert not wanted - SPRITE, "run scripts/build_pictures.py"


def test_every_goal_has_a_drawn_world():
    assert DRAWN >= set(pictures.WORLDS)
    street = tuple(pictures.WORLDS["street"].goals)  # also what a goal gets that nobody put anywhere
    goals = [k.split("-", 1)[-1] for k in (c.id for c in TREE)]
    assert goals and not [g for g in goals if pictures.world_of(f"x-{g}").name == "street" and not g.startswith(street)]


@pytest.mark.parametrize("world", pictures.WORLDS.values(), ids=lambda w: w.name)
def test_answers_lie_inside_the_picture_and_not_on_each_other(world):
    assert all(5 <= x <= 95 and 5 <= y <= 90 for x, y in [*world.spots, *world.own.values()])
    near = [(a, b) for i, a in enumerate(world.spots) for b in world.spots[i + 1 :] if abs(a[0] - b[0]) < 12 and abs(a[1] - b[1]) < 24]
    assert len(world.spots) >= 6 and not near


def test_a_language_is_greeted_and_a_kitchen_is_not():
    turkish = [(q, c) for _, q, c in ANSWERS if c.label == "Türkisch"]
    assert {pictures.hello(c, q.text) for q, c in turkish} == {"Merhaba", ""}


def test_ready_answers_speak_both_languages():
    assert pictures.READY and all(len(pair) == 2 and all(pair) for _, r in pictures.READY for pair in r.answers)
    assert any(r.date for r in pictures.ready_for("An welchem Datum, und zu welchem Anlass?"))


@pytest.mark.parametrize(("goal", "world"), [("tisch-reservieren", "table"), ("handwerker-finden", "house"), ("umziehen", "truck")])
def test_the_form_shows_the_world_of_its_search(settings, goal, world):
    services = make_services()
    services.quick = True
    with TestClient(create_app(settings, services=services)) as client:
        page = client.post("/campaigns", data={"concept": f"firms-person-{goal}", "description": "in Frankfurt"}).text
    assert f'data-world="{world}"' in page and "/static/pictures.svg" in page and 'src="/static/world.js' in page
