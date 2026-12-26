"""Whom an offer can reach, the searches made of it, and the texts of campaigns made before."""

import json
import re
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.app import create_app
from reachpilot.audience import Finder, audiences, load
from reachpilot.campaign import FORM, PHASES, Written, composed, dates, rejected, write
from reachpilot.campaign import run as run_campaign
from reachpilot.concepts import BY_ID
from reachpilot.llm.base import LLMError
from reachpilot.llm.fake import FakeLLM
from reachpilot.llm.ollama import OllamaLLM
from reachpilot.models import Campaign, Post
from reachpilot.social import PLATFORMS, Brief, bad_sentences
from reachpilot.sources.kinds import INDUSTRY_NAMES
from tests.test_pipeline import make_services

CAFE = Brief(
    goal="Wir eröffnen in Mainz ein Café mit Spielecke.",
    facts="Kuchen backen wir selbst.\nEs gibt einen Wickeltisch.\nGeöffnet Dienstag bis Sonntag von 9 bis 18 Uhr.\nEröffnung ist am 7. März.",
    voice="wir",
    platforms=["Instagram", "Aushang"],
    who="junge-eltern",
)
WHO = {a.id: a for a in audiences()}
PARENTS = WHO["junge-eltern"]


def test_the_catalogue_is_complete():
    assert len(WHO) == len(audiences()) >= 50
    for a in audiences():
        assert a.side in ("people", "firms") and a.you in ("du", "Sie") and len(a.needs) >= 6 and len(a.hooks) >= 2, a.id
        assert set(a.places) <= set(INDUSTRY_NAMES) and set(a.online) <= set(PLATFORMS), a.id
        assert (BY_ID[a.goal].door == "people") == (a.side == "people") and BY_ID[a.goal].mode != "audience", a.id
        assert all([*a.name, *a.when, *a.moves, *a.avoid]) and len(a.spots[0]) == len(a.spots[1]), a.id
        assert not re.search(r"\d", " ".join(a.hooks).replace("Ein", "")), a.id  # a hook claims nothing about the offer
        wrong = r"\b(?:Sie|Ihnen|Ihre?[nmr]?)\b" if a.you == "du" else r"\b(?:du|dir|dich|deine?[nmr]?|euch|eure?)\b"
        assert not re.search(wrong, " ".join(a.hooks)), a.id
    with pytest.raises(ValueError, match="marsmenschen"):
        load("= marsmenschen | Marsmenschen | Martians\nside=people")


def test_an_offer_finds_its_people_even_without_a_model():
    rows = [x.split("\t") for x in (Path(__file__).parents[1] / "eval/audiences.tsv").read_text(encoding="utf-8").splitlines() if x[0] != "#"]
    finder = Finder(None)
    right = sum(any(f.audience.id in ok.split("|") for f in finder.find(text)[:3]) for text, ok in rows)
    assert right / len(rows) >= 0.75
    best = finder.find("Wir eröffnen ein Café mit Spielecke und Wickeltisch")[0]
    assert best.audience.id == "junge-eltern" and "Spielplatz und Spielecke" in best.why


def test_a_model_that_fails_is_replaced_by_the_letters():
    class Broken:
        def embed(self, texts):
            raise ValueError("no model")

    assert Finder(Broken()).find("Hundeschule für Welpen")[0].audience.id == "hundehalter"

    class Meaning:  # knows that both sentences are about the same thing
        def embed(self, texts):
            return np.array([[1.0, 0.0] if "Pflegegrad" in t or "Oma" in t else [0.0, 1.0] for t in texts])

    assert Finder(Meaning()).find("Oma schafft es nicht mehr allein")[0].audience.id == "pflegende-angehoerige"


def test_the_dates_count_down_to_the_day_in_the_facts():
    assert dates(CAFE, date(2027, 1, 10)) == [date(2027, 2, 14), date(2027, 2, 28), date(2027, 3, 6)]
    assert dates(CAFE.model_copy(update={"facts": ""}), date(2026, 12, 25)) == [date(2026, 12, 29), date(2027, 1, 5), date(2027, 1, 12)]


def test_every_channel_gets_a_text_of_its_own():
    texts = {(c, p): composed(CAFE, PARENTS, c, p) for c in FORM for p in range(len(PHASES))}
    assert len(set(texts.values())) >= 20
    for (channel, phase), text in texts.items():
        assert not bad_sentences(text, f"{CAFE.goal}\n{CAFE.facts}\n" + "\n".join(PARENTS.hooks)), (channel, phase, text)
        assert len(text) <= PLATFORMS[channel].limit and "Café" in text or phase == 1, (channel, phase)
    assert composed(CAFE, PARENTS, "Instagram", 0) != composed(CAFE, WHO["geniesser"], "Instagram", 0)


def test_the_language_model_may_not_invent_anything():
    good = "Regen? Bei uns in Mainz spielen die Kinder in der Ecke vom Café, und ihr trinkt den Kaffee warm."
    assert rejected("Wir haben 40 Sitzplätze im Café und einen Garten.", CAFE, PARENTS, "Instagram")
    assert rejected("Herzlich willkommen in unserem Café in Mainz für alle.", CAFE, PARENTS, "Instagram")
    assert rejected("Schönes Wetter heute, findet ihr nicht auch, liebe Leute?", CAFE, PARENTS, "Instagram")  # says nothing about the café
    llm = FakeLLM({Written: lambda u: Written(text="Unser Café hat 200 Sorten Tee aus Mainz." if "erster Versuch" not in u else good)})
    assert write(CAFE, PARENTS, "Instagram", 0, llm) == good
    with pytest.raises(LLMError):
        write(CAFE, PARENTS, "Instagram", 0, FakeLLM({Written: lambda u: Written(text="Unser Café hat 200 Sorten Tee aus Mainz.")}))


@pytest.fixture
def app(settings):
    with TestClient(create_app(settings, services=make_services())) as c:
        yield c


def test_what_the_user_changed_stays(app):
    with Session(app.app.state.engine) as s:
        camp = Campaign(mode="audience", concept=PARENTS.goal, description="x", status="running", profile_json=CAFE.model_dump_json())
        s.add(camp)
        s.commit()

        def answer(u):  # while the model writes, somebody edits the first text
            with Session(app.app.state.engine) as other:
                first = other.exec(select(Post).order_by(Post.id)).first()
                first.text = "Mein Text"
                other.add(first)
                other.commit()
            return Written(text="Die Kinder spielen in unserem Café, und der Kaffee bleibt warm.")

        run_campaign(s, camp.id, FakeLLM({Written: answer}))
    with Session(app.app.state.engine) as s:
        posts = list(s.exec(select(Post).order_by(Post.id)))
        assert len(posts) == 6 and posts[0].text == "Mein Text" and "Kaffee bleibt warm" in posts[1].text
        assert s.exec(select(Campaign)).one().status == "ready"


def test_from_a_sentence_to_searches(app):
    page = app.get("/audience", params={"text": "Wir eröffnen in Mainz ein Café mit Spielecke und Wickeltisch"}).text
    assert "Eltern mit kleinen Kindern" in page and 'value="Mainz"' in page and "Passt, weil sie das suchen:" in page
    assert app.post("/audience/start", data={"text": "Ein Café", "place": "Mainz"}).status_code == 422
    assert app.post("/audience/start", data={"text": "Ein Kassensystem", "who": "gastronomie"}).status_code == 422  # a search needs a town
    form = {"text": "Wir eröffnen ein Café mit Spielecke", "place": "Mainz", "who": ["junge-eltern", "gastronomie"]}
    done = app.post("/audience/start", data=form)
    assert "/projects/" in str(done.url) and "Eltern mit kleinen Kindern" in done.text and "Restaurants und Cafés" in done.text
    with Session(app.app.state.engine) as s:
        made = list(s.exec(select(Campaign).order_by(Campaign.id)))
        assert [c.concept for c in made] == [PARENTS.goal, WHO["gastronomie"].goal] and s.exec(select(Post)).first() is None
        assert json.loads(made[0].profile_json)["industries"] == PARENTS.places
    assert 'id="doors" open' in app.get(f"/campaigns/{made[0].id}").text
    assert app.get("/audience?lang=en").text.count("tag") > 50 and 'href="/audience"' in app.get("/").text


def test_places_are_counted_on_the_map(app):
    assert app.get("/api/audience/near", params={"kind": "Kita", "place": "Mainz"}).json()["many"] >= 0
    assert app.get("/api/audience/near", params={"kind": "Ufo", "place": "Mainz"}).status_code == 404


def test_a_model_with_weak_german_only_reads_and_chooses(app):
    llm = OllamaLLM("http://127.0.0.1:1", "llama3.1:latest")  # would fail if it were asked
    assert llm.weak_writer and not OllamaLLM("http://x", "ministral-3:8b").weak_writer
    with Session(app.app.state.engine) as s:
        s.add(Campaign(id=7, mode="audience", concept=PARENTS.goal, description="x", status="running", profile_json=CAFE.model_dump_json()))
        s.commit()
        run_campaign(s, 7, llm)
        assert s.get(Campaign, 7).status == "ready" and len(s.exec(select(Post)).all()) == 6
