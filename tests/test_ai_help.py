"""Suggestions in the form, sorting of titles and the second search round."""

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from reachpilot.agent.assist import Industries, Skills, assist
from reachpilot.agent.fit import FitCheck, check_fit
from reachpilot.agent.triage import SearchTerms, TitleVerdict, Triage, sort_titles, suggest_terms
from reachpilot.app import create_app
from reachpilot.llm.base import LLMError
from reachpilot.llm.fake import FakeLLM
from reachpilot.profile import TargetProfile, draft_profile, grounded, strip_kind
from reachpilot.sources.ba_jobs import BAJobSource
from reachpilot.sources.base import Candidate
from reachpilot.sources.kinds import INDUSTRY_NAMES, is_known_industry, osm_filters
from reachpilot.writer import Letter
from tests.test_pipeline import make_services

JOB = TargetProfile(
    mode="job_application",
    offer_summary="Werkstudent KI",
    job_titles=["KI", "Datenanalyst"],
    regions=["Frankfurt am Main"],
    employment_type="Werkstudent",
)


def posting(name, title):
    return Candidate(name=name, title=title, source="arbeitsagentur", source_url=f"u/{name}", description=title)


def by_title(user):
    lines = [x.split(". ", 1) for x in user.split("Titles:\n")[1].splitlines()]
    return Triage(items=[TitleVerdict(number=int(n), field="f", match="exact" if "KI" in t else "different") for n, t in lines])


def test_titles_are_sorted_in_batches():
    cands = [posting(str(i), "KI" if i % 2 else "Kasse") for i in range(23)]
    llm = FakeLLM({Triage: by_title})
    sort_titles(JOB, cands, llm)
    assert [c.match for c in cands[:4]] == ["different", "exact", "different", "exact"] and len(llm.calls) == 3


def test_second_opinion_lowers_relevance():
    llm = FakeLLM({FitCheck: lambda u: FitCheck(match="exact", reason="r")})
    p = JOB.model_copy(update={"employment_type": ""})
    assert check_fit(p, posting("a", "KI").model_copy(update={"match": "related"}), "t", llm).value == pytest.approx(0.8)


def test_terms_without_places_types_and_repeats():
    llm = FakeLLM({SearchTerms: lambda u: SearchTerms(terms=["Frankfurt", "ki", "Werkstudent Machine Learning", "Teilzeit", "Data Engineer"])})
    assert suggest_terms(JOB, llm) == ["Machine Learning", "Data Engineer"]


@respx.mock
def test_job_suggestions_are_checked_against_the_job_board():
    hits = {
        "Werkstudent Machine Learning": 7,
        "Werkstudent Prompting": 0,
        "Werkstudent Machine Learning Engineer": 0,
        "Werkstudent KI": 9,
        "Werkstudent Datenanalyst": 0,
    }
    respx.get(BAJobSource.URL).mock(side_effect=lambda r: httpx.Response(200, json={"maxErgebnisse": hits[r.url.params["was"]]}))
    llm = FakeLLM(
        {
            SearchTerms: lambda u: SearchTerms(terms=["Prompting", "Machine Learning Engineer"]),
            Skills: lambda u: Skills(skills=["Python", "Kubernetes"]),
        }
    )
    out = assist(JOB, "Erfahrung mit Python und SQL", llm, BAJobSource(httpx.Client()))
    assert [(s.field, s.value, s.note) for s in out.suggestions] == [
        ("job_titles", "Machine Learning", "7 Stellen"),
        ("nice_to_have", "Python", "aus deinen Unterlagen"),  # Kubernetes is not in the documents
    ]
    assert len(out.warnings) == 1 and "Datenanalyst" in out.warnings[0]


def test_industry_suggestions_and_unknown_industry():
    p = TargetProfile(mode="sales", offer_summary="Kassensystem", industries=["Gastgewerbe"], regions=["Mainz"])
    out = assist(p, "", FakeLLM({Industries: lambda u: Industries(industries=["Restaurant", "Cafe", "Restaurant"])}), None)
    assert [s.value for s in out.suggestions] == ["Restaurant", "Cafe"] and "Gastgewerbe" in out.warnings[0]


def test_model_failure_leaves_form_usable():
    class Down(FakeLLM):
        def complete(self, *a):
            raise LLMError("down")

    assert assist(JOB, "x", Down(), None).suggestions == []


@pytest.mark.parametrize("name", INDUSTRY_NAMES)
def test_every_offered_industry_is_a_map_category(name):
    unknown = osm_filters([f"X{name}x"], [])  # what a word without a category turns into
    assert is_known_industry(name) and not set(osm_filters([name], [])) & set(unknown)


def test_draft_removes_what_the_user_never_said():
    guess = TargetProfile(
        offer_summary="x",
        regions=["keine Angabe"],
        job_titles=["Marketing-Praktikant"],
        exclusions=["Freiberufler", "Vertrieb"],
        must_have=["Englisch C1"],
    )
    p = draft_profile("Praktikum im Marketing, keine Angabe zum Ort, kein Vertrieb", "job_application", FakeLLM({TargetProfile: lambda u: guess}))
    assert (p.regions, p.job_titles, p.exclusions, p.must_have) == ([], ["Marketing"], ["Vertrieb"], [])
    assert strip_kind("Softwareentwicklung") == "Softwareentwicklung" and grounded("maximal 20 Stunden", "höchstens 20 stunden")


def test_search_drops_other_fields_and_uses_new_terms(settings):
    class Jobs:
        name = "arbeitsagentur"

        def search(self, profile, limit):
            if "Machine Learning" in profile.job_titles:
                return [posting("Neu AG", "KI-Modelle trainieren")]
            return [posting("Gut AG", "KI-Agenten bauen"), posting("Markt AG", "Aushilfe Kasse")]

    services = make_services()
    services.llm.builders |= {Triage: by_title, SearchTerms: lambda u: SearchTerms(terms=["Machine Learning"])}
    services.sources = {"arbeitsagentur": Jobs()}
    with TestClient(create_app(settings, services=services)) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "KI"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        data = client.get(f"/api/campaigns/{cid}").json()
        assert sorted(o["name"] for o in data["organisations"]) == ["Gut AG", "Neu AG"]
        assert "1 aus anderen Bereichen entfernt" in data["progress"] and "Neue Suchwörter von der KI: Machine Learning" in data["progress"]
        assert client.post(f"/api/campaigns/{cid}/assist", json={"offer_summary": "KI"}).status_code == 200


def test_ranking_is_visible_before_messages_are_written(settings):
    services = make_services()
    cands = [posting("A AG", "KI"), posting("B AG", "KI")]
    services.sources = {"arbeitsagentur": type("S", (), {"name": "arbeitsagentur", "search": lambda self, p, n: cands})()}
    app = create_app(settings, services=services)
    seen = []
    with TestClient(app) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "KI"}).json()["id"]
        client.post("/documents", files={"file": ("cv.md", b"Ich habe mit Python gearbeitet.")})  # without a CV no model writes the letter
        write = services.llm.builders[Letter]

        def spy(user):
            if not seen:
                seen.append(client.get(f"/campaigns/{cid}").text)
            return write(user)

        services.llm.builders[Letter] = spy
        client.post(f"/api/campaigns/{cid}/run")
        assert "A AG" in seen[0] and "B AG" in seen[0] and "nach und nach" in seen[0]
        assert all(o["message"] for o in client.get(f"/api/campaigns/{cid}").json()["organisations"])


def test_only_the_best_get_a_message_right_away(settings):
    services = make_services()
    names = ["Stark AG", "Schwach AG"]
    services.llm.builders[FitCheck] = lambda u: FitCheck(match="exact" if "Stark" in u else "related", reason="r")
    cands = [posting(n, "KI") for n in reversed(names)]
    services.sources = {"arbeitsagentur": type("S", (), {"name": "arbeitsagentur", "search": lambda self, p, n: cands})()}
    services.llm.builders[TargetProfile] = lambda u: JOB.model_copy(update={"max_drafts": 1, "employment_type": ""})
    with TestClient(create_app(settings, services=services)) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "KI"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        orgs = {o["name"]: o["message"] for o in client.get(f"/api/campaigns/{cid}").json()["organisations"]}
        assert orgs["Stark AG"] and orgs["Schwach AG"] is None


def test_repeated_words_trigger_a_second_try():
    llm = FakeLLM({SearchTerms: lambda u: SearchTerms(terms=["Data Mining"] if "DIFFERENT" in u else ["KI"])})
    assert suggest_terms(JOB, llm) == ["Data Mining"]
