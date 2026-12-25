"""One question to all matches: the model only points at a line, so the quote is always real."""

import json

import httpx
import numpy as np
import pytest
import respx
from fastapi.testclient import TestClient
from sqlmodel import Session

from reachpilot.agent.research import Reading
from reachpilot.app import create_app
from reachpilot.ask_all import Answer, Choice, answer, closest, keep, passages
from reachpilot.llm.fake import FakeLLM
from reachpilot.models import Campaign, Organisation, Score
from reachpilot.profile import TargetProfile
from reachpilot.settings import Settings
from reachpilot.web.fetcher import Fetcher, PageResult

HOURS = """Öffnungszeiten
Montag bis Freitag
9:00 bis 18:00 Uhr, mittags durchgehend geöffnet
Samstag
9:00 bis 13:00 Uhr
Wir reparieren auch E-Bikes."""
SAUSAGE = """Unsere Wurst zur Party, dazu Senf und Brot aus der Nachbarschaft, solange der Vorrat reicht
Wild aus der Region, vakuumiert und portioniert für die Küche"""


def site(*texts):
    return Reading([PageResult(f"https://rad.example/{n}", ok=True, text=t) for n, t in enumerate(texts)])


SITE = site(HOURS, "Öffnungszeiten\nUnser Team")


class Meaning:
    """Texts with a word in common are close to each other."""

    def embed(self, texts, timeout=None):
        words = ("samstag", "bike", "preis", "party")
        rows = [[1.0 * (w in t.lower()) for w in words] + [0.2] for t in texts]
        return np.array([np.array(r) / np.linalg.norm(r) for r in rows])


def points_at(word, verdict):
    """A model that names the first line with this word."""

    def choose(user):
        lines = user.split("Lines:\n")[1].splitlines()
        return Choice(line=next((int(x.split(".")[0]) for x in lines if word in x), 0), verdict=verdict)

    return FakeLLM({Choice: choose})


def test_a_day_stays_with_its_hours():
    parts = passages(SITE)
    assert any("Samstag | 9:00 bis 13:00 Uhr" in text for text, _ in parts) and {u for _, u in parts} == {p.url for p in SITE.pages}
    assert passages(Reading()) == []


def test_the_answer_is_a_real_line_of_the_website():
    a = answer(7, "Radhaus", "Haben sie samstags offen?", SITE, points_at("Samstag", "yes"), Meaning())
    assert (a.id, a.verdict, a.url) == (7, "yes", "https://rad.example/0") and "9:00 bis 13:00 Uhr" in a.quote


def test_nobody_is_asked_about_what_no_line_mentions():
    class Never:
        def complete(self, *a):
            raise AssertionError("no line has to do with it")

    assert answer(1, "Radhaus", "Machen sie Partyservice?", SITE, Never(), Meaning()).verdict == "unknown"
    assert answer(1, "Radhaus", "Machen sie Partyservice?", Reading(), Never(), Meaning()).verdict == "unread"


def test_a_model_that_wants_to_please_is_not_believed():
    game = answer(1, "Fleischerei", "Bieten sie Partyservice an?", site(SAUSAGE), points_at("Wild", "yes"), Meaning())
    nowhere = FakeLLM({Choice: lambda u: Choice(line=99, verdict="yes")})
    assert game.verdict == answer(1, "Radhaus", "Haben sie samstags offen?", SITE, nowhere, Meaning()).verdict == "unknown"


def test_how_much_needs_a_number():
    question = "Wie teuer ist eine Inspektion?"
    dear = site("Der Preis der Inspektion hängt vom Aufwand ab, frag uns einfach danach")
    law = site("Preise nach der Gebührenordnung, siehe https://www.gesetze.example/goz1987/index.html im Internet")
    cheap = site("Preis der Inspektion: 69 Euro inklusive Reinigung der Kette und Probefahrt")
    told = [answer(1, "Radhaus", question, s, points_at("Preis", "yes"), None).verdict for s in (dear, law, cheap)]
    assert told == ["unknown", "unknown", "told"]  # a model that says "yes" to it means the line, not the word


def test_words_alone_find_the_line_too():
    shown, best = closest("Reparieren sie E-Bikes?", passages(SITE), None)
    assert best > 0.3 and any("E-Bikes" in passages(SITE)[i][0] for i in shown)


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(_env_file=None, demo=True, db_url=f"sqlite:///{tmp_path}/a.db", data_dir=str(tmp_path)))
    with TestClient(app) as c:
        yield c


def search_with(client, names):
    with Session(client.app.state.engine) as s:
        p = TargetProfile(mode="inquiry", offer_summary="Fahrrad reparieren", industries=["Fahrradladen"], regions=["Mainz"])
        camp = Campaign(mode="inquiry", description="Fahrrad", profile_json=p.model_dump_json(), status="ready")
        s.add(camp)
        s.commit()
        s.refresh(camp)
        ids = []
        for n, name in enumerate(names):
            org = Organisation(campaign_id=camp.id, name=name, website=f"https://{name.lower()}.example", source="csv", source_url="u")
            org.dedupe_key = org.name_key = name
            s.add(org)
            s.commit()
            s.refresh(org)
            s.add(Score(organisation_id=org.id, value=1 - n / 10))
            ids.append(org.id)
        s.commit()
        return camp.id, ids


@respx.mock
def test_every_match_is_asked_and_the_answers_stay(client):
    cid, (good, silent) = search_with(client, ["Radhaus", "Stille"])
    html = "<body><p>" + HOURS.replace("\n", "</p><p>") + "</p></body>"
    respx.get(url__regex=r".*/robots\.txt").mock(return_value=httpx.Response(404))
    respx.get(url__regex=r"https://radhaus\.example.*").mock(return_value=httpx.Response(200, html=html))
    respx.get(url__regex=r"https://stille\.example.*").mock(return_value=httpx.Response(500))
    services = client.app.state.services
    services.llm, services.matcher, services.fetcher = points_at("Samstag", "yes"), Meaning(), Fetcher(httpx.Client(), "t", 0)
    r = client.post(f"/api/campaigns/{cid}/ask", json={"question": "Haben sie  samstags offen?"})
    got = {a["id"]: a["verdict"] for a in map(json.loads, r.text.splitlines())}
    assert r.status_code == 200 and got == {good: "yes", silent: "unread"} and services.free.is_set()
    page = client.get(f"/campaigns/{cid}").text
    assert "9:00 bis 13:00 Uhr" in page and "Haben sie samstags offen?" in page and "data-ask=" in page
    assert client.post("/api/campaigns/999/ask", json={"question": "Und?"}).status_code == 404
    assert client.post(f"/api/campaigns/{cid}/ask", json={"question": "?"}).status_code == 422


def test_only_the_last_three_questions_are_kept(client):
    _, (one, _) = search_with(client, ["Radhaus", "Stille"])
    gone = Answer(id=999, verdict="yes", quote="x")
    for q in ("A?", "B?", "C?", "D?", "B?"):
        keep(client.app.state.engine, q, [Answer(id=one, verdict="yes", quote="x", url="https://r.example"), gone])
    keep(client.app.state.engine, "E?", [Answer(id=one)])  # says nothing: not worth keeping
    with Session(client.app.state.engine) as s:
        assert [x["question"] for x in json.loads(s.get(Organisation, one).raw_json)["asked"]] == ["B?", "D?", "C?"]


def test_of_a_job_the_posting_is_read(client):
    cid, (one, two) = search_with(client, ["Radhaus", "Stille"])

    class Board:
        def enrich(self, cand):
            cand.description = "Du arbeitest zwei Tage im Homeoffice, den Rest der Woche bei uns im Laden in Mainz." if cand.name == "Radhaus" else ""

    services = client.app.state.services
    services.sources["csv"], services.llm, services.matcher = Board(), points_at("Homeoffice", "yes"), None
    got = {a["id"]: a for a in map(json.loads, client.post(f"/api/campaigns/{cid}/ask", json={"question": "Gibt es Homeoffice?"}).text.splitlines())}
    assert got[one]["verdict"] == "yes" and got[one]["url"] == "u" and "zwei Tage" in got[one]["quote"]
