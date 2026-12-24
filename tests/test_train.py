"""Practising a conversation: the other side, and a review that only says what can be found in it."""

import pytest
from fastapi.testclient import TestClient

from reachpilot.app import create_app
from reachpilot.llm.base import LLMError
from reachpilot.settings import Settings
from reachpilot.talk import practice
from reachpilot.train import GOODBYE, MOODS, SCENES, SPARE, Line, Reply, clearer, fillers, reply, review, weak


class Model:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def complete(self, system, user, schema):
        self.asked.append((system, user))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def me(text, seconds=0):
    return Line(me=True, text=text, seconds=seconds)


def you(text):
    return Line(me=False, text=text)


GOOD = [
    you("Guten Tag, was kann ich für Sie tun?"),
    me("Guten Tag, hier ist Alex Demo. Ich suche jemanden, der drei Zimmer streicht.", 5),
    you("Wann denn?"),
    me("Im März. Wie läuft das bei Ihnen ab?", 3),
    you("Wir kommen vorbei."),
    me("Gern am Donnerstag. Vielen Dank, auf Wiederhören.", 3),
]


def test_a_good_call_meets_every_point():
    r = review(SCENES["call"], GOOD)
    assert all(p["met"] for p in r.points) and r.fillers == {}
    assert next(p for p in r.points if p["key"] == "ask")["quote"] == "Im März. Wie läuft das bei Ihnen ab?"
    numbers = dict(r.numbers)
    assert numbers["Eigene Fragen"] == "1" and 100 < int(numbers["Wörter pro Minute"]) < 170


def test_what_is_missing_comes_with_advice():
    r = review(SCENES["call"], [you("Ja bitte?"), me("Ähm, haben Sie eigentlich vielleicht offen?")])
    missing = {p["key"]: p["tip"] for p in r.points if not p["met"]}
    assert set(missing) == {"hello", "why", "ask", "step", "thanks"} and all(missing.values())
    assert r.fillers == {"aehm": 1, "eigentlich": 1, "vielleicht": 1}


@pytest.mark.parametrize("scene", SCENES.values(), ids=list(SCENES))
def test_every_scene_can_start_in_every_mood(scene):
    assert set(scene.openings) == set(MOODS) and len(scene.aims) == 5
    assert all(
        t[0] and t[1] for t in [scene.title, scene.hint, *scene.openings.values(), *(a.tip for a in scene.aims), *(a.said for a in scene.aims)]
    )


def test_clearer_adds_nothing():
    said = "Ähm, hallo, hier ist Alex Demo, ich wollte eigentlich mal fragen, ob Sie vielleicht irgendwie Zimmer streichen."
    assert clearer(said) == "Hallo, hier ist Alex Demo, ich wollte fragen, ob Sie Zimmer streichen."
    assert clearer("Guten Tag, ich möchte einen Termin.") == "" and fillers("Ich möchte einen Termin.") == {}
    assert weak([me(said), me("Ich möchte bitte einen Termin am Montag.")]) == [said]


def test_the_other_side_answers_and_ends():
    scene, start = SCENES["call"], [you("Ja bitte?"), me("Hier ist Alex, ich suche einen Maler.")]
    model = Model(Reply(say="You: Wie viele Zimmer sind es denn?", over=True))
    r = reply(scene, "busy", start, "You are Malerbetrieb Buntwerk.", model)
    assert r.say == "Wie viele Zimmer sind es denn?" and r.over is False  # nobody hangs up after one sentence
    assert "Buntwerk" in model.asked[0][0] and "short of time" in model.asked[0][0]
    broken = reply(scene, "critical", start, "", Model(LLMError("weg")))
    assert broken.say == SPARE["critical"][0]
    again = reply(scene, "busy", [you("Wie viele?"), *start], "", Model(Reply(say="Wie viele?")))
    assert again.say in SPARE["busy"]  # never the same question twice
    bye = reply(scene, "friendly", [*GOOD], "", Model())
    assert bye.say == GOODBYE["friendly"] and bye.over


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(_env_file=None, db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0))) as c:
        yield c


def test_the_whole_way(client):
    page = client.post("/campaigns", data={"concept": "venue", "description": "Ich suche ein Restaurant in Frankfurt für 40 Personen."})
    client.post(f"{page.url}/start", data={"offer_summary": "Feier", "industries": "Restaurant", "regions": "Frankfurt am Main"})
    org = client.get(f"/api{page.url.path}").json()["organisations"][0]
    assert f"/train?org={org['id']}" in client.get(f"/orgs/{org['id']}").text
    text = client.get(f"/train?org={org['id']}").text
    assert f"Anruf bei {org['name']}" in text and f"{org['name']}, guten Tag!" in text
    talk = {
        "scene": "call",
        "mood": "friendly",
        "org": org["id"],
        "lines": [{"me": False, "text": "Hallo?"}, {"me": True, "text": "Guten Tag, hier ist Alex."}],
    }
    assert client.post("/api/train/line", json=talk).json()["say"]
    assert client.post("/api/train/review", json=talk).json()["points"][0]["met"]
    assert client.post("/api/train/line", json=talk | {"lines": []}).status_code == 422
    assert client.post("/api/train/line", json=talk | {"scene": "gibtesnicht"}).status_code == 404


def test_the_assistant_offers_it(client):
    assert practice("Lass uns das Vorstellungsgespräch üben") == "interview" and practice("Wir suchen einen Raum zum Üben") == ""
    assert client.post("/api/talk", json={"text": "Ich will den Anruf üben"}).json()["go"] == "/train"
