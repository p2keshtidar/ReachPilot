"""One sentence on the start page has to lead to the right goal, without a language model."""

import json
import shutil
import subprocess
import time
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from reachpilot.agent.goals import NAMES, Pick, together
from reachpilot.app import create_app
from reachpilot.embed import OllamaEmbedder
from reachpilot.intent import GOALS, clean, find_goals, for_browser, model, notice
from reachpilot.meaning import Meaning, make_meaning, weights
from reachpilot.textmodel import read_examples
from tests.test_pipeline import make_services

ROOT = Path(__file__).resolve().parents[1]
ROWS = [x.split("\t") for x in (ROOT / "eval/goals.tsv").read_text(encoding="utf-8").splitlines() if x and x[0] != "#"]


def test_every_goal_has_examples():
    found = read_examples(ROOT / "reachpilot/phrases.txt")
    assert {label for _, label in found} == set(GOALS)
    assert min(sum(label == goal for _, label in found) for goal in GOALS) >= 5


@pytest.mark.parametrize("part", ["dev", "test"])
def test_most_everyday_sentences_find_their_goal(part):
    rows = [(text, ids.split("|")) for text, ids, p in ROWS if p == part]
    right = sum(any(h.id.split("--")[0] in ok for h in find_goals(text)[:1]) for text, ok in rows)
    assert right / len(rows) >= 0.85  # llama3.1 reached 0.67 on the first part


@pytest.mark.parametrize(
    ("text", "goal"),
    [
        ("Unser Wasserhahn tropft", "firms-person-handwerker-finden--klempner"),
        ("Mir tut ein Zahn weh", "firms-person-praxis-finden--zahnarzt"),
        ("Ich suche einen Laufpartner", "people-person-partner-fuer-ein-hobby--laufen-und-sport"),
        ("Unser Lager muss geputzt werden", "firms-company-dienstleister-finden--reinigung"),
        ("I lost my keys", "people-person-vermisstes-wiederfinden"),
    ],
)
def test_the_micro_goal_is_found_too(text, goal):
    assert find_goals(text)[0].id.startswith(goal)


@pytest.mark.parametrize("text", ["", "???", "Hallo", "xyzabc", "Wetter morgen", "Ich", "1234"])
def test_nonsense_finds_nothing(text):
    assert find_goals(text) == []


def test_filler_words_are_ignored_but_not_who_is_speaking():
    assert clean("Ich suche dringend einen Anwalt in Berlin") == "anwalt ichich"
    assert clean("Unsere Firma braucht einen Anwalt") == "firma anwalt wirwir"
    assert clean("Ich suche") == "ich suche"  # nothing else to go on


def test_somebody_in_need_gets_a_helpline():
    assert notice("Ich will nicht mehr leben") == "crisis" and notice("Mein Mann schlägt mich") == "violence"
    assert notice("Ex-Freundin finden") == "private" and notice("Wo wohnt Max Mustermann") == "private"
    assert notice("Frauenhaus in Mainz") == notice("Ich brauche dringend einen Platz im Frauenhaus") == "violence"
    assert notice("Unser Chor sammelt für das Frauenhaus") == ""
    assert notice("Wir suchen einen Anwalt") == "" and notice("Unsere Beratungsstelle hilft bei häuslicher Gewalt") == ""


def test_api_answers_fast(settings):
    model()  # learns once
    with TestClient(create_app(settings, services=make_services())) as client:
        start = time.perf_counter()
        r = client.post("/api/goals", json={"text": "Wir suchen Investoren für unser Start-up"}).json()
        assert time.perf_counter() - start < 0.5
        assert r["goals"][0]["id"].startswith("firms-company-investoren-finden") and r["goals"][0]["sure"] and r["notice"] == ""
        assert client.post("/api/goals", json={"text": "x" * 601}).status_code == 422
        page = client.get("/").text
        assert "start.js" in page and "116 123" in page


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_small_version_for_browsers_agrees(tmp_path):
    (tmp_path / "goals.json").write_text(json.dumps(for_browser()), encoding="utf-8")
    script = """
      const { rankGoals } = require(process.argv[1]);
      const model = JSON.parse(require("fs").readFileSync(process.argv[2]));
      console.log(JSON.stringify(JSON.parse(process.argv[3]).map((t) => rankGoals(model, t).slice(0, 3).map((g) => g.id))));
    """
    texts = [text for text, _, _ in ROWS]
    run = subprocess.run(
        ["node", "-e", script, str(ROOT / "demo_site/goals.js"), str(tmp_path / "goals.json"), json.dumps(texts)],
        capture_output=True,
        text=True,
        check=True,
    )
    answers = json.loads(run.stdout)
    assert sum(a[0] in ids.split("|") for a, (_, ids, _) in zip(answers, ROWS, strict=True)) / len(ROWS) >= 0.85


def test_the_language_model_helps_only_when_the_small_one_is_unsure(settings):
    unsure = "Wir brauchen Hilfe mit unseren Finanzen"
    first = [h.id.split("--")[0] for h in find_goals(unsure)]
    assert not find_goals(unsure)[0].sure
    services = make_services()
    favourite = next(name for name, goal in NAMES.items() if goal == first[-1])
    services.llm.builders[Pick] = lambda u: Pick(need="x", goals=[favourite])
    with TestClient(create_app(settings, services=services)) as client:
        assert client.post("/api/goals/think", json={"text": unsure}).json() == {"goals": []}  # might cost money
        services.llm.free = True
        goals = client.post("/api/goals/think", json={"text": unsure}).json()["goals"]
        assert goals[0]["id"].startswith(first[-1]) and len(goals) >= 2
        asked = len(services.llm.calls)
        client.post("/api/goals/think", json={"text": unsure})  # remembered
        client.post("/api/goals/think", json={"text": "Unser Wasserhahn tropft"})  # clear without it
        client.post("/api/goals/think", json={"text": "Ich will nicht mehr leben"})
        assert len(services.llm.calls) == asked


def test_agreement_comes_first():
    assert together(["a", "b", "c"], ["x", "c", "y"]) == ["c", "x", "a", "b", "y"]
    assert together(["a", "b"], []) == ["a", "b"]


class Pointer:
    """An embedding model that puts every sentence next to the sentences of one goal."""

    model = "embeddinggemma:latest"

    def __init__(self, goal: str, fail: bool = False):
        self.goal, self.fail, self.asked = goal, fail, 0

    def embed(self, texts, timeout=None):
        self.asked += 1
        if self.fail:
            raise httpx.ReadTimeout("slow")
        line = weights()[2][weights()[1].index(self.goal)]
        return np.array([line / np.linalg.norm(line)] * len(texts))


def test_the_weights_belong_to_the_goals_of_the_catalogue():
    name, goals, lines, bias = weights()
    assert name == "embeddinggemma" and set(goals) == set(GOALS) and lines.shape == (len(goals), 768)  # else run scripts/train_goals.py


def test_the_meaning_helps_where_no_word_does():
    goal, text = "firms-person-wohnung-barrierefrei-machen", "Mein Vater kommt nicht mehr über den Wannenrand"
    assert find_goals(text)[0].id.split("--")[0] != goal
    pointer = Pointer(goal)
    meaning = Meaning(pointer)
    assert [find_goals(text, meaning=meaning)[0].id.split("--")[0] for _ in range(2)] == [goal, goal] and pointer.asked == 1


def test_a_slow_model_keeps_nobody_waiting():
    meaning = Meaning(slow := Pointer("firms-person-notar-finden", fail=True))
    text = "Unser Wasserhahn tropft"
    assert find_goals(text, meaning=meaning) == find_goals(text)
    meaning.loading.join()
    assert slow.asked == 2  # the sentence, and once more to wake it up


def test_the_weights_are_used_with_their_own_model_only():
    assert make_meaning(OllamaEmbedder("http://x", "embeddinggemma:latest")) and make_meaning(OllamaEmbedder("http://x", "nomic-embed-text")) is None
    assert make_meaning(None) is None
