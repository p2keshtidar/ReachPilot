import time

import httpx
import respx
from sqlmodel import Session, select

from reachpilot.agent.research import Reading
from reachpilot.embed import alike
from reachpilot.models import Campaign, Message, Organisation, Research
from reachpilot.pipeline import polish, run_campaign
from reachpilot.profile import TargetProfile, early_guess, named_fields
from reachpilot.quick import Hurry, plain_title, read_each, sort_by_words
from reachpilot.rag import add_document
from reachpilot.sources.base import Candidate
from reachpilot.writer import Letter
from tests.test_pipeline import ListSource, make_services, mock_web

JOB = TargetProfile(mode="job_application", offer_summary="Stelle in KI", job_titles=["KI", "Backend"], regions=["Frankfurt"], must_have=["Python"])


def job(title, text="Aufgaben\nDu baust Schnittstellen mit Python für unser Lager."):
    return Candidate(name=f"{title} AG", title=title, city="Frankfurt", source="arbeitsagentur", source_url=f"u/{title}", description=text)


def test_titles_are_sorted_without_a_language_model():
    cands = [job(t) for t in ("Backend-Entwickler (m/w/d)", "Machine Learning Engineer", "Lagerhelfer in Vollzeit", "Koch")]
    sort_by_words(JOB, cands, None)
    assert [c.match for c in cands][2:] == ["different", "different"] and "different" not in [c.match for c in cands][:2]
    assert plain_title("Koch (m/w/d) Teilzeit") == "Koch"


def test_a_broken_small_model_does_not_stop_the_search():
    class Broken:
        def embed(self, texts):
            raise httpx.ConnectError("no Ollama")

    cands = [job("Backend-Entwickler"), job("Koch")]
    sort_by_words(JOB, cands, Broken())
    assert [c.match for c in cands] == ["exact", "different"]


def test_words_never_look_alike_by_accident():
    """In a small hash table 'Verkauf' met 'Informatik', and a student of computer science was offered jobs at the till."""
    till, half, same = alike(["Verkauf", "Backend-Entwicklung", "Informatik"], ["Informatik", "Backend"])
    assert till == 0 and 0.5 < half < 0.8 and round(float(same), 4) == 1


def test_student_jobs_without_the_small_model():
    p = TargetProfile(mode="job_application", offer_summary="x", job_titles=["Informatik"], employment_type="Werkstudent")
    titles = {"DevOps Engineering": "exact", "Data Science": "exact", "IT Consulting Land & Special Operations": "related", "Verkauf": "different"}
    titles |= {"Recruiting & Vertrieb": "different", "": "different"}
    cands = [job(f"Werkstudent {t} (m/w/d)") for t in titles]
    for c in cands:
        c.raw["by_kind"] = True
    sort_by_words(p, cands, None)
    assert dict(zip(titles, (c.match for c in cands), strict=True)) == titles


def test_the_small_model_is_woken_before_it_is_needed():
    asked = []

    class Sleeping:
        def embed(self, texts, timeout=None):
            asked.append(texts)

    Hurry(Sleeping(), 2.5)
    until = time.time() + 2
    while not asked and time.time() < until:
        time.sleep(0.01)
    assert asked == [["wach"]]


class Board(ListSource):
    def enrich(self, cand):
        cand.description = "Aufgaben\nDu baust Schnittstellen mit Python für unsere Software."


def quick_run(engine, cands):
    services = make_services()
    services.quick = True
    services.sources = {"arbeitsagentur": Board("arbeitsagentur", cands)}
    with Session(engine) as s:
        add_document(s, "cv.md", "Ich habe Schnittstellen mit Python und FastAPI gebaut.", services.embedder)
        camp = Campaign(mode="job_application", description="Stelle in KI", profile_json=JOB.model_dump_json())
        s.add(camp)
        s.commit()
        s.refresh(camp)
        run_campaign(s, camp.id, services)
        return services, camp.id


@respx.mock
def test_quick_search_needs_no_language_model_and_the_texts_come_later(engine):
    mock_web()
    services, cid = quick_run(engine, [job("Backend-Entwickler"), job("Koch")])
    assert services.llm.calls == []  # not a single question to the slow model
    with Session(engine) as s:
        assert s.get(Campaign, cid).status == "ready"
        assert [o.title for o in s.exec(select(Organisation))] == ["Backend-Entwickler"]
        first = s.exec(select(Message)).one().body
        assert "Schnittstellen mit Python" in first
        better = "Mit Python und FastAPI habe ich Schnittstellen gebaut, die ich gern auch bei Ihnen einsetzen würde."
        services.llm.builders[Letter] = lambda u: Letter(subject="x", body=better)
        assert polish(s, cid, services) == 1
        assert better in s.exec(select(Message)).one().body and '"hiring":true' in s.exec(select(Research)).one().facts_json
        assert "Die KI ist fertig" in s.get(Campaign, cid).progress and polish(s, cid, services) == 0


@respx.mock
def test_improving_never_overwrites_the_user(engine):
    mock_web()
    services, cid = quick_run(engine, [job("Backend-Entwickler")])
    write = services.llm.builders

    from reachpilot.agent.research import OrgFacts

    def edits_meanwhile(user):
        with Session(engine) as other:
            msg = other.exec(select(Message)).one()
            msg.body = "Mein eigener Text."
            other.add(msg)
            other.commit()
        return OrgFacts(summary="Software")

    write[OrgFacts] = edits_meanwhile
    with Session(engine) as s:
        assert polish(s, cid, services) == 0
    with Session(engine) as s:
        assert s.exec(select(Message)).one().body == "Mein eigener Text."


def test_code_reads_fields_and_place_from_the_description():
    text = "Ich studiere Informatik und suche eine Werkstudentenstelle in KI, Daten oder Backend im Raum Frankfurt."
    assert named_fields(text) == ["KI", "Daten", "Backend"]
    guess = early_guess("Wir suchen Praxen in Erfurt als Kunden.", "sales", "firms-company-kunden-gewinnen")
    assert (guess.industries, guess.regions) == (["Arztpraxis"], ["Erfurt"])
    assert early_guess("Wir verkaufen Software für Restaurants.", "sales", "firms-company-kunden-gewinnen") is None


@respx.mock
def test_on_battery_the_texts_stay_as_they_are(engine, monkeypatch):
    mock_web()
    services, cid = quick_run(engine, [job("Backend-Entwickler")])
    monkeypatch.setattr("reachpilot.pipeline.on_battery", lambda: True)
    services.llm.free = True
    with Session(engine) as s:
        before = s.exec(select(Message)).one().body
        assert polish(s, cid, services) == 0 and s.exec(select(Message)).one().body == before
        assert "läuft auf Akku" in s.get(Campaign, cid).progress and s.get(Campaign, cid).status == "ready"


def test_places_without_a_website_do_not_cut_the_others_off():
    class Fetcher:
        def known(self, website):
            return None

    def read(cand, until):
        time.sleep(1.4 if cand.website else 0)
        return Reading(reason="gelesen")

    cands = [Candidate(name=f"Büro {n}", website="https://a.example" if n < 3 else "", source="x", source_url=str(n)) for n in range(15)]
    answers = [job.result().reason for _, job in read_each(cands, read, Fetcher(), 4)]
    assert answers == ["gelesen"] * 15
