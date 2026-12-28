"""Intake form, wider source queries and the evidence-based fit check."""

import base64

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from reachpilot.agent.fit import Check, Fit, FitCheck, _sentence, by_code, check_fit, quoted_site, quoted_task
from reachpilot.agent.research import OrgFacts, _topic_links, research
from reachpilot.agent.triage import TitleVerdict, Triage, sort_titles
from reachpilot.app import create_app
from reachpilot.embed import HashEmbedder, fold
from reachpilot.llm.base import LLMError
from reachpilot.llm.fake import FakeLLM
from reachpilot.pipeline import _blend, _contact_key
from reachpilot.profile import TargetProfile, _addressed, draft_profile, either_or, is_soft, missing_fields
from reachpilot.ranking import features, prefilter_score
from reachpilot.sources.ba_jobs import BAJobSource
from reachpilot.sources.base import Candidate
from reachpilot.sources.osm import OSMSource, osm_filters
from reachpilot.web.fetcher import html_to_text
from reachpilot.writer import Draft, Letter, repair_words, write_message
from tests.test_pipeline import ListSource, make_services

JOB = TargetProfile(
    mode="job_application",
    offer_summary="Werkstudent KI",
    job_titles=["KI", "Data Science"],
    keywords=["Python"],
    regions=["Frankfurt am Main", "Mainz"],
    employment_type="Werkstudent",
    must_have=["Python", "Teilzeit möglich"],
)
POSTING = Candidate(name="Beispiel AG", city="Mainz", title="Werkstudent KI", source="arbeitsagentur", source_url="u", description="x")


def judge(*checks, match="exact"):
    return FakeLLM({FitCheck: lambda u: FitCheck(checks=[Check(number=n, verdict=v, evidence=e) for n, v, e in checks], match=match, reason="r")})


def test_verdict_needs_a_real_quote():
    text = "Du arbeitest mit Python\nund SQL. Nur in Vollzeit."
    fit = check_fit(JOB, POSTING, text, judge((1, "yes", "Werkstudent"), (2, "yes", "mit  Python und SQL"), (3, "yes", "flexible Teilzeit")))
    assert [c["verdict"] for c in fit.criteria] == ["yes", "yes", "unknown"]  # the third quote is invented
    assert fit.criteria[2]["evidence"] == "" and not fit.rejected


def test_failed_criterion_rejects():
    fit = check_fit(JOB, POSTING, "Python. Nur in Vollzeit.", judge((1, "yes", "Werkstudent"), (2, "yes", "Python"), (3, "no", "Nur in Vollzeit")))
    assert fit.rejected and fit.value <= 0.25


def test_empty_phrases_and_echoes_are_no_reason():
    said = "Wir betreiben drei Cafés in Regensburg und suchen Lieferanten"
    assert _sentence(FitCheck(reason="Der Text beschreibt einen Hof, auf dem Spargel wächst.", match="exact")) == "Ein Hof, auf dem Spargel wächst."
    calls = FitCheck(reason="Die Website beschreibt sich selbst als Labor und bietet Lesekreise.", match="exact")
    assert _sentence(calls) == ""  # too short to say anything
    assert _sentence(FitCheck(main_task="Kanzlei Weber", reason="Kanzlei Weber", match="exact"), said, "Kanzlei Weber") == ""
    assert _sentence(FitCheck(main_task="Hofladen mit Milch", reason=f"{said}.", match="exact"), said) == "Schwerpunkt: Hofladen mit Milch"


@pytest.mark.parametrize(
    ("reason", "shown"),
    [
        ("Das Text beschreibt das Café als einen Treffpunkt für gute Zeiten.", "Ein Treffpunkt für gute Zeiten."),
        ("Der Text beschreibt das eigene Geschäft der Organisation.", "Schwerpunkt: Fotostudio in Kassel"),
        ("Job title: Praktikant im Bereich Audit (m/w/d)", "Schwerpunkt: Fotostudio in Kassel"),
        ("Das sind deine Aufgaben als Fluggastabfertiger:", "Schwerpunkt: Fotostudio in Kassel"),
        ("Text: 'Das ist unser Anspruch seit 2008: Bilder für Generationen.'", "Schwerpunkt: Fotostudio in Kassel"),
        ("Deine Aufgaben Als Teil unseres Teams berätst du Mandanten.", "Schwerpunkt: Fotostudio in Kassel"),
        ("Die Aufgabenbeschreibung erwähnt die Betreuung unserer Server in Frankfurt.", "Die Betreuung unserer Server in Frankfurt."),
        (
            "Backend-Entwicklung für Werkstudent\textbackslash*innen in einem kleinen Team.",
            "Backend-Entwicklung für Werkstudent*innen in einem kleinen Team.",
        ),
    ],
)
def test_reasons_read_like_reasons(reason, shown):
    assert _sentence(FitCheck(main_task="Fotostudio in Kassel", reason=reason, match="exact")) == shown


def test_unproven_rejection_does_not_reject():
    assert not check_fit(JOB, POSTING, "Python", judge((3, "no", "nur Vollzeit"))).rejected


def test_exclusion_counts_in_title_only():
    p = JOB.model_copy(update={"exclusions": ["Vertrieb"]})
    inside = POSTING.model_copy(update={"title": "Werkstudent Innenvertrieb"})
    assert check_fit(p, inside, "Python", judge()).rejected
    sales = POSTING.model_copy(update={"title": "Werkstudent Vertrieb"})
    assert check_fit(p, sales, "text", judge()).rejected
    assert not check_fit(p, POSTING, "Kein Vertrieb, versprochen.", judge()).rejected


@respx.mock
def test_job_search_covers_every_title_and_place():
    route = respx.get(BAJobSource.URL).mock(return_value=httpx.Response(200, json={"ergebnisliste": []}))
    BAJobSource(httpx.Client()).search(JOB, limit=50)
    asked = {(c.request.url.params["was"], c.request.url.params["wo"]) for c in route.calls}
    titles = ("Werkstudent KI", "Werkstudent Data Science", "Werkstudent Python", "Werkstudent")  # the last one: every student job nearby
    assert asked == {(t, o) for t in titles for o in ("Frankfurt am Main", "Mainz")}


@respx.mock
def test_job_search_also_asks_for_the_must_haves():
    """'Werkstudent – High Touch Trading' names no field, but its text asks for Python."""
    hit = {"firma": "Fonds AG", "referenznummer": "7", "stellenangebotsTitel": "Werkstudent High Touch Trading"}
    respx.get(BAJobSource.URL).mock(
        side_effect=lambda r: httpx.Response(200, json={"ergebnisliste": [hit] if r.url.params["was"] == "Werkstudent SQL" else []})
    )
    found = BAJobSource(httpx.Client()).search(JOB.model_copy(update={"must_have": ["SQL", "Remote möglich"]}), limit=50)
    assert [(c.name, c.raw["names"]) for c in found] == [("Fonds AG", "SQL")]
    assert all("_names" not in c.request.url.params for c in respx.calls)

    llm = FakeLLM({Triage: lambda u: Triage(items=[TitleVerdict(number=1, field="Handel", match="different")])})
    sort_titles(JOB, found, llm)
    assert found[0].match == "related"  # it is read in full instead of being sorted out by its title


def test_reason_quotes_the_task_that_matters():
    posting = """**Über uns**
Wir entwickeln seit 25 Jahren Software für Banken und Versicherungen.
**Diese Aufgaben erwarten dich, je nach Schwerpunkt und Projekt:**
* Du bereitest Notebooks für Konzerte und Festivals vor.
* **KI vorantreiben:** Du wirkst an der Entwicklung unserer internen KI-Anwendungen mit.
**Dein Profil**
* Du hast erste Erfahrung in der Entwicklung von KI-Anwendungen und KI-Agenten."""
    assert quoted_task(posting, "KI, Data Science") == "Aus der Ausschreibung: „Du wirkst an der Entwicklung unserer internen KI-Anwendungen mit“"
    bare = "Wachsen Sie mit uns!\nUnterstützung des Teams bei der täglichen Arbeit\n**Das bringen Sie mit:**\nGrundwissen in Python"
    assert quoted_task(bare, "KI") == "Aus der Ausschreibung: „Unterstützung des Teams bei der täglichen Arbeit“"
    assert "Werkstudent*in " in quoted_task("**Aufgaben**\nAls Werkstudent\\*in hilfst du beim Aufbau.", "KI")
    assert quoted_task("Ausbildung als Mechatroniker oder Elektroniker\nWeiterbildung in der eigenen Akademie", "Elektroniker") == ""
    assert quoted_task("Wir freuen uns auf deine Bewerbung über unser Portal.", "KI") == ""


@respx.mock
def test_enrich_loads_posting_text():
    key = base64.b64encode(b"1-2-S").decode()
    respx.get(BAJobSource.DETAIL_API + key).mock(return_value=httpx.Response(200, json={"stellenangebotsBeschreibung": "Python, SQL"}))
    c = Candidate(name="A", source="arbeitsagentur", source_url="u", raw={"refnr": "1-2-S"})
    BAJobSource(httpx.Client()).enrich(c)
    assert c.description == "Python, SQL"


@respx.mock
def test_osm_nearest_first():
    respx.get(OSMSource.NOMINATIM).mock(return_value=httpx.Response(200, json=[{"lat": "50.0", "lon": "8.0"}]))
    els = [{"type": "node", "id": i, "lat": 50.0 + d, "lon": 8.0, "tags": {"name": n}} for i, (n, d) in enumerate([("Fern", 0.05), ("Nah", 0.001)])]
    respx.post(OSMSource.OVERPASS).mock(return_value=httpx.Response(200, json={"elements": els}))
    found = OSMSource(httpx.Client(), "t").search(TargetProfile(offer_summary="x", industries=["Restaurant"], regions=["X"]), 10)
    assert [c.name for c in found] == ["Nah", "Fern"] and 5 < found[1].distance_km < 6


def test_osm_without_place_is_an_error_not_frankfurt():
    with pytest.raises(ValueError, match="Kein Ort"):
        OSMSource(httpx.Client(), "t").search(TargetProfile(offer_summary="x", industries=["Restaurant"]), 10)


def test_short_industry_words_match_whole_words_only():
    found = osm_filters(["Italienische Restaurants"], [])  # no "it" companies, and not every restaurant either
    assert found and all('"amenity"' in f for f in found) and "|italian_pizza|" in found[0]
    assert osm_filters(["IT"], []) == ['["office"="it"]']


def test_known_distance_counts_as_region():
    p = TargetProfile(offer_summary="x", regions=["Frankfurt am Main"], radius_km=10)
    near = Candidate(name="A", source="s", source_url="u", distance_km=3)
    assert features(p, near, None, HashEmbedder())[2] == 1.0


def test_prefilter_prefers_matching_title():
    good = Candidate(name="A", title="Werkstudent KI", source="s", source_url="u")
    other = Candidate(name="B", title="Werkstudent Lager", source="s", source_url="u")
    assert prefilter_score(JOB, good, HashEmbedder()) > prefilter_score(JOB, other, HashEmbedder())


def test_draft_drops_guessed_place():
    llm = FakeLLM({TargetProfile: lambda u: TargetProfile(offer_summary="Kasse", regions=["Berlin"])})
    p = draft_profile("Ich verkaufe Kassensysteme", "sales", llm)
    assert p.regions == [] and p.offer_summary == "Ich verkaufe Kassensysteme"
    assert missing_fields(p) == ["industries", "regions"] and missing_fields(p, has_csv=True) == []


def test_intake_flow(settings):
    services = make_services()
    services.llm.builders[OrgFacts] = lambda u: OrgFacts(summary="Software")
    seen = []
    services.llm.builders[FitCheck] = lambda u: (
        seen.append(u) or FitCheck(checks=[Check(number=2, verdict="no", evidence="kein Python")], match="exact", reason="r")
    )
    cand = Candidate(
        name="Java AG", title="Werkstudent", source="arbeitsagentur", source_url="https://x.example/1", description="Wir nutzen kein Python."
    )
    services.sources = {"arbeitsagentur": ListSource("arbeitsagentur", [cand])}
    with TestClient(create_app(settings, services=services)) as client:
        page = client.post("/campaigns", data={"mode": "job_application", "description": "Werkstudent mit Python"})
        assert "Stimmt das so?" in page.text and "wie weit bist du?" in page.text
        url = str(page.url)
        assert client.get(url.replace("/campaigns", "/api/campaigns")).json()["organisations"] == []  # nothing searched yet

        form = {
            "offer_summary": "Werkstudent",
            "job_titles": "Python",
            "regions": "",
            "employment_type": "Werkstudent",
            "must_have": "Python",
            "q-was-hast-du-gelernt-und-wie-weit-bist-du": "5.",
        }
        r = client.post(url + "/start", data=form)
        assert r.status_code == 422 and "Diese Angabe brauche ich" in r.text and 'value="5."' in r.text

        r = client.post(url + "/start", data=form | {"regions": "Mainz, Köln"})
        data = client.get(url.replace("/campaigns", "/api/campaigns")).json()
        assert data["status"] == "ready" and data["profile"]["regions"] == ["Mainz", "Köln"]
        assert "wie weit bist du? 5." in data["profile"]["details"] and not seen  # "kein Python" is decided without the model
        assert data["organisations"][0]["fit"]["rejected"] and data["organisations"][0]["message"] is None
        assert "Aussortiert (1)" in r.text and "kein Python" in r.text
        assert client.post(url + "/start", data=form).status_code == 409

        again = client.post(url + "/refine")
        assert "Stimmt das so?" in again.text and str(again.url) != url and "Mainz, Köln" in again.text


def test_keyword_criterion_is_looked_up_and_other_skill_is_no_contradiction():
    fit = check_fit(JOB, POSTING, "Du entwickelst mit Java.", judge((2, "no", "Du entwickelst mit Java")))
    assert fit.criteria[1]["verdict"] == "unknown" and not fit.rejected
    fit = check_fit(JOB, POSTING, "Erfahrung in Python ist wichtig.", judge())
    assert fit.criteria[1] == {"text": "Python", "verdict": "yes", "evidence": "Erfahrung in Python ist wichtig."}


def test_different_field_is_not_rescued_by_criteria():
    checks = [(1, "yes", "Werkstudent"), (2, "yes", "Python"), (3, "yes", "Teilzeit")]
    assert check_fit(JOB, POSTING, "Python in Teilzeit", judge(*checks, match="different")).value <= 0.3


def test_weak_match_gets_message_only_on_request(settings):
    services = make_services()
    services.llm.builders[FitCheck] = lambda u: FitCheck(match="different", reason="andere Branche")
    services.llm.builders[OrgFacts] = lambda u: OrgFacts(summary="Lager")
    cand = Candidate(name="Lager AG", title="Lagerhilfe", source="arbeitsagentur", source_url="https://x.example/1", description="Lager")
    services.sources = {"arbeitsagentur": ListSource("arbeitsagentur", [cand])}
    with TestClient(create_app(settings, services=services)) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "x"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        org = client.get(f"/api/campaigns/{cid}").json()["organisations"][0]
        assert org["message"] is None and org["score"] < 0.45
        assert client.post(f"/api/orgs/{org['id']}/draft").status_code == 200
        org = client.get(f"/api/campaigns/{cid}").json()["organisations"][0]
        assert org["message"]["status"] == "draft" and len({c["value"] for c in org["contacts"]}) == len(org["contacts"])


def test_keyword_yes_needs_the_word_in_the_quote():
    fit = check_fit(JOB, POSTING, "Du entwickelst unsere KI-Anwendungen.", judge((2, "yes", "Du entwickelst unsere KI-Anwendungen")))
    assert fit.criteria[1]["verdict"] == "unknown"


def test_web_address_is_no_email():
    text = "Fragen: www.firma.example/jobs oder jobs@firma.example"
    llm = FakeLLM({OrgFacts: lambda u: OrgFacts(summary="s", emails=["www.firma.example/jobs", "jobs@firma.example"])})
    cand = POSTING.model_copy(update={"description": text})
    assert research(cand, JOB, None, llm).facts.emails == ["jobs@firma.example"]


NO_BOOKING = TargetProfile(
    mode="sales", offer_summary="Reservierungssystem", industries=["Restaurant"], must_have=["Keine Online-Reservierung vorhanden"]
)


def test_embedded_booking_tool_is_seen_and_rejects():
    text, _ = html_to_text('<p>Trattoria</p><iframe src="https://widget.resmio.com/x"></iframe>', "https://t.example/")
    assert "resmio" in text
    llm = judge((1, "no", "Online-Reservierung vorhanden über: resmio"))
    assert check_fit(NO_BOOKING, POSTING, text, llm).rejected


def test_absence_criterion_without_counter_evidence_is_likely():
    fit = check_fit(NO_BOOKING, POSTING, "Platz für 400 Personen", judge((1, "no", "Platz für 400 Personen")))
    assert fit.criteria[0]["verdict"] == "likely" and not fit.rejected


def test_same_phone_number_in_two_spellings():
    assert _contact_key("phone", "+49 (0) 69 210 85 985") == _contact_key("phone", "069 21085985") == _contact_key("phone", "+49 69 21085985")


def test_placeholder_in_message_is_refused():
    draft = Draft(subject="s", body="Ich bin Vertreter von [mein Unternehmen].", call_script="", form_text="", linkedin_text="")
    with pytest.raises(LLMError):
        facts = "Das System kostet 29 Euro im Monat und ist an einem Tag eingerichtet."
        write_message(NO_BOOKING.model_copy(update={"details": facts}), POSTING, None, [], FakeLLM({Letter: lambda u: draft}), "Alex")


@respx.mock
def test_busy_osm_server_is_retried():
    respx.get(OSMSource.NOMINATIM).mock(return_value=httpx.Response(200, json=[{"lat": "50.0", "lon": "8.0"}]))
    ok = httpx.Response(200, json={"elements": [{"type": "node", "id": 1, "lat": 50.0, "lon": 8.0, "tags": {"name": "Da"}}]})
    respx.post(OSMSource.OVERPASS).mock(side_effect=[httpx.Response(502), httpx.Response(429), ok])
    src = OSMSource(httpx.Client(), "t")
    src.pauses = (0, 0, 0)
    assert [c.name for c in src.search(TargetProfile(offer_summary="x", industries=["Restaurant"], regions=["X"]), 5)] == ["Da"]


def test_own_reservation_form_and_online_sentence_reject():
    form = '<form><input type="date" name="date"><input type="number" name="guests"></form>'
    text, _ = html_to_text(f"<p>Tisch reservieren</p>{form}", "https://t.example/")
    assert check_fit(NO_BOOKING, POSTING, text, judge()).rejected
    assert check_fit(NO_BOOKING, POSTING, "Bis acht Personen reservieren Sie hier direkt online.", judge()).rejected
    assert not check_fit(NO_BOOKING, POSTING, "Eine Online-Reservierung ist nicht möglich.", judge()).rejected
    contact, _ = html_to_text('<form><input name="email"><input name="name"></form>', "https://t.example/")
    assert "Formular" not in contact


def test_page_about_a_criterion_is_read_first():
    links = [("https://t.example/impressum", "Impressum"), ("https://t.example/reservierung", "Tisch")]
    assert _topic_links(links, NO_BOOKING, 1) == ["https://t.example/reservierung"]


def test_proven_must_have_ranks_above_unproven():
    def blended(verdict, value):
        return _blend(0.5, [], Fit(value=value, criteria=[{"text": "Python", "verdict": verdict, "evidence": ""}]).model_dump_json())[0]

    assert blended("yes", 0.76) > blended("unknown", 0.9)


@pytest.mark.parametrize(
    ("text", "verdict"),
    [
        ("Restaurant mit 60 Plätzen.", "yes"),
        ("In unserem Saal feiern bis zu 80 Personen.", "yes"),
        ("Im Laden haben wir 28 Plätze.", "no"),
        ("Gruppen ab 10 Personen nur nach Anmeldung.", "unknown"),
    ],
)
def test_capacity_is_calculated_in_code(text, verdict):
    p = TargetProfile(mode="inquiry", offer_summary="Feier", must_have=["Platz für mindestens 40 Personen"])
    assert check_fit(p, POSTING, text, judge((1, "yes", text))).criteria[0]["verdict"] == verdict


def test_map_category_outweighs_a_wrong_judgement():
    place = Candidate(name="Sole", source="openstreetmap", source_url="u", match="exact")
    p = TargetProfile(mode="sales", offer_summary="Reservierungssystem", industries=["Restaurant"])
    assert check_fit(p, place, "Italienisches Restaurant", judge(match="different")).value > 0.8


def test_denied_skill_rejects_without_the_model():
    fit = check_fit(JOB, POSTING, "Wir arbeiten ausschließlich mit Java, kein Python.", judge())
    assert fit.rejected and "kein Python" in fit.criteria[1]["evidence"]


def test_kind_and_place_are_no_criteria():
    must = ["Café in Darmstadt", "Café mit Terrasse in Darmstadt"]
    found = TargetProfile(offer_summary="x", industries=["Café"], regions=["Darmstadt"], must_have=must)
    p = draft_profile("Wir suchen ein Café mit Terrasse in Darmstadt", "inquiry", FakeLLM({TargetProfile: lambda u: found}))
    assert p.must_have == ["Café mit Terrasse in Darmstadt"]


def test_accents_do_not_matter():
    assert fold("Cafés") == "cafes" and fold("Müller & Søn") == "mueller & søn"


def test_misspelled_words_are_repaired_from_the_documents():
    own = "PostgreSQL-Abfragen beschleunigt, Kunden unterstützt, Datenpflege"
    assert repair_words("Ich habe Abfragen beschleichtigt.", own) == "Ich habe Abfragen beschleunigt."
    fine = "Ich habe Kunden unterstützend beraten und die Datenbankpflege übernommen."
    assert repair_words(fine, own) == fine


@respx.mock
def test_no_temp_agencies_means_no_temp_agencies():
    route = respx.get(BAJobSource.URL).mock(return_value=httpx.Response(200, json={"ergebnisliste": []}))
    p = JOB.model_copy(update={"exclusions": ["Zeitarbeit"], "employment_type": "Vollzeit"})
    BAJobSource(httpx.Client()).search(p, limit=50)
    asked = route.calls[0].request.url.params
    assert (asked["zeitarbeit"], asked["pav"], asked["angebotsart"]) == ("false", "false", "1")
    agency = POSTING.model_copy(update={"name": "QMW Personalüberlassung GmbH"})
    assert check_fit(p, agency, "Python", judge()).rejected
    hidden = check_fit(p, POSTING, "Python. Wir stellen im Rahmen der Arbeitnehmerüberlassung ein.", judge())
    assert hidden.rejected and "Arbeitnehmerüberlassung" in hidden.criteria[0]["evidence"]
    assert not check_fit(p, POSTING, "Python. Direkt bei uns, keine Zeitarbeit!", judge()).rejected


def test_working_hours_come_from_the_job_board():
    p = JOB.model_copy(update={"employment_type": "Vollzeit"})
    cand = POSTING.model_copy(update={"raw": {"hours": ["Vollzeit"]}})
    assert check_fit(p, cand, "Python", judge()).criteria[0]["verdict"] == "yes"


def test_a_wish_is_no_must():
    text = "Ich bin Elektroniker und suche eine Stelle in Leipzig, gern mit SPS-Programmierung. Python ist Pflicht."
    raw = TargetProfile(offer_summary="x", job_titles=["Elektroniker"], regions=["Leipzig"], must_have=["SPS-Programmierung", "Python"])
    p = draft_profile(text, "job_application", FakeLLM({TargetProfile: lambda u: raw}))
    assert p.must_have == ["Python"] and "SPS-Programmierung" in p.nice_to_have


def test_best_of_all_is_a_wish_too():
    low = fold("Ich suche einen Anwalt für Mietrecht, am besten mit Beratung online.")
    assert is_soft("Online-Beratung", low) and not is_soft("Mietrecht", low)


def test_without_a_cv_the_letter_invents_no_experience():
    p = JOB.model_copy(update={"offer_summary": "Ich bin Buchhalterin und suche eine Teilzeitstelle.", "details": ""})
    d = write_message(p, POSTING, None, [], FakeLLM({}), "Alex Demo", text="Aufgaben\nBuchung von Rechnungen")
    assert "Ich bin Buchhalterin. Meine Unterlagen schicke ich Ihnen gern zu." in d.body


@pytest.mark.parametrize(
    ("text", "kinds"),
    [
        ("Wir sind eine Reinigungsfirma und putzen Arztpraxen. Wir suchen Praxen in Erfurt als Kunden.", ["Arztpraxis"]),
        ("Wir verkaufen Software für Zahnärzte.", ["Zahnarzt"]),
        ("Wir suchen Sponsoren für unsere Schule in Bonn.", []),
        ("Unsere Bäckerei möchte Cafés und Hotels in Mainz beliefern.", ["Cafe", "Hotel"]),
        ("Mein Vermieter hat gekündigt, ich brauche einen Anwalt.", ["Anwalt"]),
        ("Ich suche ein Restaurant für unsere Hochzeit.", ["Restaurant"]),
        ("Wir rösten Kaffee und möchten, dass Hofläden und Buchhandlungen ihn verkaufen.", ["Buchhandlung", "Hofladen"]),
    ],
)
def test_kinds_of_businesses_in_everyday_words(text, kinds):
    assert _addressed(fold(text)) == kinds


def test_form_shows_the_words_of_the_user():
    text = "Ich suche in Freiburg ein Restaurant für unsere Hochzeit mit 60 Gästen, mit Terrasse und veganem Essen."
    raw = TargetProfile(offer_summary="x", industries=["Restaurant"], regions=["Freiburg"], must_have=["terrace", "vegan food"])
    p = draft_profile(text, "inquiry", FakeLLM({TargetProfile: lambda u: raw}), "firms-person-ort-fuer-eine-feier")
    assert p.must_have == ["Terrasse", "vegan", "Platz für 60 Personen"]
    raw = TargetProfile(offer_summary="x", industries=["Gesundheitswesen"], regions=["Erfurt"])
    p = draft_profile("Wir putzen Arztpraxen und suchen Praxen in Erfurt.", "sales", FakeLLM({TargetProfile: lambda u: raw}))
    assert p.industries == ["Arztpraxis"]


def test_reason_quotes_the_website():
    site = "Wir verwenden Cookies für unsere Hochzeit.\nWillkommen im Restaurant Adler!\nFeiern Sie Ihre Hochzeit auf unserer großen Terrasse."
    got = quoted_site(site, "Restaurant für unsere Hochzeit", "Terrasse", "Restaurant Freiburg Adler")
    assert got == "Auf der Website: „Feiern Sie Ihre Hochzeit auf unserer großen Terrasse“"
    assert quoted_site("Willkommen im Restaurant Adler!", "Restaurant für unsere Hochzeit", "", "Restaurant Freiburg") == ""


@pytest.mark.parametrize(
    ("criterion", "text", "verdict"),
    [
        ("veganes Essen", "Unsere Karte bietet vegane Gerichte.", "yes"),
        ("veganes Essen", "Veganer Kuchen am Sonntag", "yes"),
        ("veganes Essen", "Wir kochen vegetarisch.", None),
        ("Terrasse", "Genießen Sie unsere Sonnenterrasse.", "yes"),
        ("Terrasse", "Leider haben wir keine Terrasse.", "no"),
        ("Java", "Erfahrung mit JavaScript", None),
        ("Hochzeiten", "Feiern Sie Ihre Hochzeit bei uns.", "yes"),
    ],
)
def test_words_are_looked_up_the_way_people_write_them(criterion, text, verdict):
    assert (by_code(criterion, text) or {"verdict": None})["verdict"] == verdict


def test_a_met_wish_ranks_higher():
    p = TargetProfile(mode="inquiry", offer_summary="Wir suchen Sponsoren", industries=["Bank"], nice_to_have=["Sponsoring", "Vereine"])
    bank = Candidate(name="Bank", source="openstreetmap", source_url="u", match="exact")
    plain = check_fit(p, bank, "Konten und Kredite für alle.", judge())
    kind = check_fit(p, bank, "Mit unserem Sponsoring fördern wir Vereine in der Region.", judge())
    assert kind.value + kind.bonus > plain.value and [n["text"] for n in kind.nice] == ["Sponsoring", "Vereine"]
    assert kind.reason == "Auf der Website: „Mit unserem Sponsoring fördern wir Vereine in der Region“"
    near, far = (bank.model_copy(update={"distance_km": km}) for km in (1.0, 24.0))
    assert check_fit(p, near, "Konten", judge()).value > check_fit(p, far, "Konten", judge()).value


def test_either_or_is_one_demand():
    low = fold("Ich suche ein WG-Zimmer oder eine kleine Wohnung mit Balkon.")
    assert either_or(["WG-Zimmer", "kleine Wohnung", "Balkon"], low) == ["WG-Zimmer oder kleine Wohnung", "Balkon"]
    assert by_code("Terrasse oder Garten", "Unser Garten hat 60 Plätze.")["verdict"] == "yes"
    assert by_code("Terrasse oder Garten", "Feiern im Saal") is None


def test_the_model_writes_only_what_code_has_not_found():
    llm = judge()
    p = TargetProfile(mode="inquiry", offer_summary="Restaurant", industries=["Restaurant"], must_have=["Terrasse", "ruhige Lage am See"])
    cand = Candidate(name="Adler", source="openstreetmap", source_url="u", match="exact")
    fit = check_fit(p, cand, "Genießen Sie den Abend auf unserer großen Terrasse.", llm)
    asked = llm.calls[0][1]
    assert "1. Terrasse" not in asked and "2. ruhige Lage am See" in asked and "reason is known" in asked
    assert [c["verdict"] for c in fit.criteria] == ["yes", "unknown"]
