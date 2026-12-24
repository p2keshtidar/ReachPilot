"""The assistant: what a sentence means, what is asked back, and what happens on the page."""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reachpilot import talk
from reachpilot.app import create_app
from reachpilot.settings import Settings
from reachpilot.talk import Command, Reading, command, guess, in_days, proof, read, wanted, which
from reachpilot.voice import Voice

NAMES = ["Fahrradladen am Markt", "Zweirad Beispiel", "Die Speiche", "Rad und Tat", "Kettenwerk", "Velo Nord"]
ROWS = [x.split("\t") for x in Path("eval/orders.tsv").read_text(encoding="utf-8").splitlines() if x and x[0] != "#"]


@pytest.mark.parametrize(("text", "order", "numbers"), ROWS)
def test_orders_are_understood_without_a_language_model(text, order, numbers):
    got = command(text, NAMES)
    if got.order == "none":
        got, _ = guess(text, NAMES)
    assert got.order == order and (not numbers or got.which == [int(n) for n in numbers.split(",")])


def test_which_match_is_meant():
    assert which("die ersten drei", NAMES) == [1, 2, 3] and which("the first two", NAMES) == [1, 2] and which("die letzten zwei", NAMES) == [5, 6]
    assert which("Nummer 4 und den letzten", NAMES) == [4, 6] and which("Was ist mit Rad und Tat?", NAMES) == [4]
    assert which("Schreib ihm", NAMES, last=5) == [5] and which("Schreib ihm", NAMES) == [] and which("Nummer 40", NAMES) == []


def test_days_and_distance():
    thursday = date(2026, 12, 24)
    said = {"morgen": 1, "in drei Tagen": 3, "in 2 Wochen": 14, "nächste Woche": 7, "am Freitag": 1, "am Donnerstag": 7, "irgendwann": 0}
    assert {k: in_days(k, thursday) for k in said} == said
    assert command("nur bis 2 km", NAMES).km == 2 and command("höchstens 500 Meter", NAMES).km == 0.5
    assert command("Such lieber in Offenburg", NAMES) == Command(order="place", place="Offenburg")


def test_a_property_is_only_claimed_with_a_proof():
    assert wanted("Welche haben Parkplätze?") == "Parkplätze" and wanted("Gibt es einen mit Terrasse?") == "Terrasse"
    o = {"name": "Café Nord", "why": [], "facts": {"products_or_services": ["Frühstück", "Parkplätze am Haus"]}, "fit": None, "about": ""}
    assert proof(o, {}, "Parkplatz") == "Parkplätze am Haus" and proof(o, {}, "Klavier") == ""
    assert proof(o, {"wheelchair": "yes"}, "barrierefrei") == "Karte: barrierefrei" and proof(o, {"wheelchair": "no"}, "barrierefrei") == ""


def test_the_language_model_may_only_choose():
    class Model:
        def __init__(self, reading):
            self.reading = reading

        def complete(self, system, user, schema):
            return self.reading

    assert read("Ist einer mit Klavier dabei", NAMES, Model(Reading(order="with", numbers=[2], wish="Klavier"))).words == "Klavier"
    assert read("Ist einer mit Klavier dabei", NAMES, Model(Reading(order="with", wish="Schlagzeug"))).order == "none"  # nobody said that
    assert read("und der da", NAMES, Model(Reading(order="tell", numbers=[3]))).which == []  # numbers are not guessed


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(_env_file=None, db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0))) as c:
        yield c


def say(client, text, before=None, page=0, **extra):
    context = {k: before[k] for k in ("asking", "wish", "concept", "org", "queue")} if before else {}
    r = client.post("/api/talk", json={"text": text, "page": page, **context, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def test_it_asks_for_what_is_missing_and_starts(client):
    first = say(client, "Restaurant für unsere Weihnachtsfeier mit 40 Personen")
    assert first["asking"] == "place" and "Stadt" in first["say"]
    unknown = say(client, "Gibtesnichthausen", first)
    assert unknown["asking"] == "place" and unknown["wish"] == first["wish"]
    more = say(client, "in Frankfurt am Main bitte", unknown)
    assert more["asking"] == "must" and more["options"][0]["say"] == "egal"
    done = say(client, "Platz für 40 Personen und vegetarisches Essen", more)
    assert done["go"].startswith("/campaigns/") and done["act"] == [{"do": "wait", "page": int(done["go"].split("/")[2])}]
    page = done["act"][0]["page"]
    camp = client.get(f"/api/campaigns/{page}").json()
    assert "vegetarisches Essen" in camp["profile"]["must_have"] and camp["profile"]["regions"] == ["Frankfurt am Main"]
    news = say(client, "", page=page, arrived=True)
    assert "Treffer" in news["say"] and news["org"] == camp["organisations"][0]["id"] and news["options"]


def test_an_undertaking_starts_several_searches(client):
    first = say(client, "Wir heiraten im Juni mit 60 Gästen")
    assert first["asking"] == "place"
    done = say(client, "Potsdam", first)
    assert done["go"].startswith("/projects/") and "5 Suchen" in done["say"]


@pytest.fixture
def results(client):
    page = client.post("/campaigns", data={"concept": "venue", "description": "Ich suche ein Restaurant in Frankfurt für 40 Personen."})
    client.post(f"{page.url}/start", data={"offer_summary": "Feier", "industries": "Restaurant", "regions": "Frankfurt am Main"})
    return int(page.url.path.split("/")[2])


def test_working_with_the_matches(client, results):
    orgs = client.get(f"/api/campaigns/{results}").json()["organisations"]
    ask = lambda text, before=None: say(client, text, before, results)  # noqa: E731
    best = ask("Welcher ist der beste?")
    assert orgs[0]["name"] in best["say"] and best["org"] == orgs[0]["id"]
    second = ask("Erzähl mir mehr über den zweiten")
    assert orgs[1]["name"] in second["say"] and ask("weiter", second)["org"] == orgs[2]["id"]
    near = ask("nur bis 2 km")
    assert near["act"][0]["ids"] == [o["id"] for o in sorted(orgs, key=lambda o: o["place"]["km"]) if o["place"]["km"] <= 2]
    assert ask("zeig wieder alle")["act"] == [{"do": "only", "ids": None}]
    letter = ask("Schreib den ersten beiden")
    assert letter["go"] == f"/orgs/{orgs[0]['id']}" and letter["queue"] == [orgs[1]["id"]] and "verschickt wird erst" in letter["say"]
    assert ask("Vergleich die ersten drei")["go"].count("id=") == 3 and ask("Plan eine Besuchsrunde")["go"].endswith("/tour")
    assert ask("Flieg zum dritten")["act"] == [{"do": "city", "id": orgs[2]["id"], "page": results}]
    assert "erst, wenn jemand geantwortet hat" in ask("Was kostet das?")["say"]
    ask("Der zweite hat zugesagt")
    assert next(o for o in client.get(f"/api/campaigns/{results}").json()["organisations"] if o["id"] == orgs[1]["id"])["track"] == "won"
    remind = ask("Erinnere mich in 3 Tagen an den ersten")
    assert orgs[0]["name"] in remind["say"]


def test_the_same_search_somewhere_else(client, results):
    moved = say(client, "Such lieber in Mainz", page=results)
    camp = client.get(f"/api{moved['go']}").json()
    assert camp["id"] != results and camp["profile"]["regions"] == ["Mainz"]
    wider = say(client, "Größerer Umkreis", page=results)
    assert "50 km" in wider["say"]
    again = client.post("/api/talk/again", json={"text": "Klavier", "page": results}).json()
    assert "Klavier" in client.get(f"/api{again['go']}").json()["profile"]["must_have"]


def test_help_comes_before_everything(client):
    a = say(client, "Ich will nicht mehr leben")
    assert "116 123" in a["say"] and 'href="tel:116123"' in a["html"] and not a["go"]


def test_a_guess_of_the_model_is_confirmed_before_it_changes_anything(client, results, monkeypatch):
    monkeypatch.setattr(talk, "guess", lambda text, names: (Command(), False))
    monkeypatch.setattr(talk, "read", lambda text, names, llm: Command(order="wider"))
    a = say(client, "hmm naja also", page=results)
    assert a["say"] == "Meinst du das?" and a["options"][0]["text"] == "Größerer Umkreis" and not a["go"]


def test_without_voice_packages_everything_can_be_written(client, tmp_path, monkeypatch):
    assert client.get("/api/voice").json()["hear"] is False and client.post("/api/voice").status_code == 409
    assert client.post("/api/voice/speak", json={"text": "Hallo"}).status_code == 409
    monkeypatch.setattr(Voice, "installed", staticmethod(lambda: {"hear": True, "speak": True}))
    voice = Voice(tmp_path)
    assert voice.ready()["hear"] is False and voice.hear(b"\0\0" * 16000) == ""  # silence is not sent to the model
