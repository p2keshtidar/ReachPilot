"""Working for a company: its profile from its website, the way over LinkedIn, and what brings answers."""

import csv
import io
import re
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.agent.comment import Comment, comment_on, suggestions, wrong_with
from reachpilot.app import create_app
from reachpilot.concepts import BY_ID, get
from reachpilot.desk import is_workday
from reachpilot.firm import Firm, Offer, firms, goal_for, in_a_sentence, read_firm
from reachpilot.hours import holidays
from reachpilot.i18n import translator
from reachpilot.llm.base import LLMError
from reachpilot.llm.fake import FakeLLM
from reachpilot.me import Me
from reachpilot.models import Campaign, Contact, Entry, Message, Organisation, Track
from reachpilot.path import DONE, INVITE, KEYS, PLANNED, begin, invitation, search_words
from reachpilot.said import in_english
from reachpilot.send.policy import is_legal_person
from reachpilot.settings import Settings
from reachpilot.sources.base import Candidate
from reachpilot.web.fetcher import Fetcher
from reachpilot.writer import write_message
from tests.test_desk import seed, track

TODAY = date.today()
GRANTS = "firms-company-foerdermittel-und-finanzierung-anbieten--forschungszulage"
RESEARCH = {"kind": "research", "title": "Hydrogen storage", "acronym": "HYDRO", "end": "2999-05-31", "role": "coordinator"}
SITE = "https://www.kompass.example/"
PAGES = {
    SITE: '<html><head><meta name="description" content="Kompass findet für Betriebe die passende Förderung."></head><body>'
    "<p>Seit 2011 haben wir 140 Projekte begleitet.</p><p>Der Kunde erhielt 5 Tausend Euro.</p>"
    "<a href='/leistungen/'>Leistungen</a><a href='/impressum'>Impressum</a><a href='/blog/'>Blog</a></body></html>",
    f"{SITE}leistungen/": "<a href='/leistungen/zulage'><h3>Forschungszulage</h3>"
    "<p>Wir prüfen, welche Entwicklung gefördert wird.</p><b>Mehr erfahren</b></a>"
    "<a href='/leistungen/it'><h3>KI einführen</h3><p>Zinsgünstige Darlehen und Software für kleine Betriebe.</p></a>",
    f"{SITE}impressum": "<p>Kompass Förderberatung GmbH<br>Musterweg 5<br>34117 Kassel</p>"
    "<p>Telefon: 0561 90009 10<br>E-Mail: hallo@kompass.example</p>",
}


def fetcher() -> Fetcher:
    def answer(request):
        html = PAGES.get(str(request.url))
        return httpx.Response(200, html=html) if html else httpx.Response(404)

    return Fetcher(httpx.Client(transport=httpx.MockTransport(answer)), "test", delay_s=0)


@pytest.fixture
def app(tmp_path):
    from tests.test_pipeline import make_services

    services = make_services()
    services.sender_name, services.fetcher = "Alex Demo", fetcher()
    settings = Settings(db_url=f"sqlite:///{tmp_path}/t.db", fetch_delay_s=0, sender_name="Alex Demo")
    with TestClient(create_app(settings, services=services)) as client:
        yield client


# --- the profile of a company ---------------------------------------------------------------------------------------------------------------


def test_one_web_address_fills_the_profile():
    f = read_firm("www.kompass.example", fetcher())
    assert (f.firm, f.street, f.postcode, f.city) == ("Kompass Förderberatung GmbH", "Musterweg 5", "34117", "Kassel")
    assert f.phone == "0561 90009 10" and f.email == "hallo@kompass.example" and f.website == "kompass.example"
    assert [o.name for o in f.offers] == ["Forschungszulage", "KI einführen"] and f.offers[0].concept == GRANTS
    assert f.facts == ["Seit 2011 haben wir 140 Projekte begleitet."]  # the other sentence is a piece of a story
    assert f.about == "Kompass findet für Betriebe die passende Förderung." and f.short == "Kompass Förderberatung"
    with pytest.raises(ValueError, match="lässt sich nicht lesen"):
        read_firm("www.gibt-es-nicht.example", fetcher())


def test_an_imprint_may_name_others_too():
    from reachpilot.firm import _NOT_ONE, _card, _legal_name

    text = "Impressum\nGestaltung: Bunte Pixel GmbH\nAnbieter: kranich Technik GmbH\nEin Unternehmen der Große Holding AG"
    assert _legal_name(text, "kranich.example") == "kranich Technik GmbH" and _legal_name(text, "andere.example") == "Bunte Pixel GmbH"
    assert _legal_name("nichts", "x.example") == "" and _legal_name("GmbH & Co. KG in Bonn", "x.example") == ""
    assert _legal_name("Tätigkeit der Falk AG", "x.example") == "Falk AG"
    assert _legal_name("Verband der Vereine Muster e. V.", "muster.example") == "Verband der Vereine Muster e. V."
    assert _card("01\nDachgauben\nGauben einbauen, erneuern oder reparieren") == ("Dachgauben", "Gauben einbauen, erneuern oder reparieren")
    no = ("karriere", "it-fachkraft (m/w/d)", "standort aachen", "termin vereinbaren", "alle stellenangebote", "leistungen")
    assert all(_NOT_ONE.search(x) for x in no)
    assert not any(_NOT_ONE.search(x) for x in ("forschungszulage", "steildaecher", "beratung & planung", "kundenservice am telefon"))


def test_a_site_without_separate_offers_still_has_one():
    page = '<head><meta name="description" content="Wir reparieren Uhren in ganz Hessen."></head><body>Solo GmbH</body>'

    def answer(request):
        return httpx.Response(200, html=page) if request.url.path == "/" else httpx.Response(404)

    f = read_firm("www.solo.example", Fetcher(httpx.Client(transport=httpx.MockTransport(answer)), "test", delay_s=0))
    assert f.firm == "Solo GmbH" and [(o.name, o.pitch) for o in f.offers] == [("Unser Angebot", "Wir reparieren Uhren in ganz Hessen.")]


def test_an_offer_becomes_a_sentence():
    assert in_a_sentence(Offer(name="X", pitch="Wir prüfen Ihre Anlage.")) == "Wir prüfen Ihre Anlage."
    text = in_a_sentence(Offer(name="Förderdarlehen", pitch="Zinsgünstige Darlehen für Betriebe."))
    assert text == "Wir unterstützen Unternehmen beim Thema Förderdarlehen: zinsgünstige Darlehen für Betriebe."
    assert goal_for("Bürgschaften und Garantien", "Wir besorgen die Bürgschaft für große Aufträge.").endswith("--kredite-und-buergschaften")
    assert goal_for("Oracle", "") == ""


def test_facts_fit_the_offer():
    f = Firm(facts=["Seit 2011 am Markt.", "Wir haben 40 Bürgschaften vermittelt.", "Unser Büro hat 200 Quadratmeter."])
    assert f.proof("Wir vermitteln Bürgschaften.") == ["Wir haben 40 Bürgschaften vermittelt.", "Seit 2011 am Markt."]


def test_from_the_website_to_a_filled_form(app):
    assert app.post("/api/firms", json={"website": "www.gibt-es-nicht.example"}).status_code == 422
    firm_id = app.post("/api/firms", json={"website": "kompass.example"}).json()["id"]
    page = app.get("/firm").text  # the only company opens at once
    assert "Kompass Förderberatung GmbH" in page and "Firmen finden" in page and ">Firma</a>" in page
    r = app.post(f"/firm/{firm_id}/start", data={"offer": 0, "way": "firms", "region": "Kassel", "radius": "30"})
    assert "Wir prüfen, welche Entwicklung gefördert wird." in r.text and 'value="Kassel"' in r.text and 'value="30"' in r.text
    assert re.search(r'name="sources" value="research" checked', r.text) and "Forschungszulage: Kunden für Kompass" in app.get("/firm").text
    with Session(app.app.state.engine) as s:
        assert s.exec(select(Campaign)).one().sender_id == firm_id
    linked = app.post(f"/firm/{firm_id}/start", data={"offer": 0, "way": "people", "region": "Kassel"}).text
    assert "Wir prüfen, welche Entwicklung gefördert wird." in linked and 'href="https://www.linkedin.com/search/results/people/' in linked
    data = app.get("/firm").text
    assert "Musterweg 5" in data
    offers = [{"name": "Nur dies", "concept": "gibt-es-nicht"}, {"name": " "}]
    changed = {"name": "Kim Neu", "firm": "Kompass GmbH", "facts": ["Eins."], "offers": offers}
    assert app.put(f"/api/firms/{firm_id}", json=changed).status_code == 200
    page = app.get("/firm").text
    assert "Nur dies" in page and "Forschungszulage</h3>" not in page and "Kompass GmbH" in page
    assert app.delete(f"/api/firms/{firm_id}").json() == {"deleted": firm_id} and app.get(f"/firm/{firm_id}").status_code == 404
    with Session(app.app.state.engine) as s:
        assert {c.sender_id for c in s.exec(select(Campaign))} == {0}


def test_the_website_can_be_read_again_without_losing_changes(app):
    firm_id = app.post("/api/firms", json={"website": "kompass.example"}).json()["id"]
    mine = {"website": "kompass.example", "firm": "Kompass GmbH", "facts": ["Eins."], "offers": [{"name": "Forschungszulage", "pitch": "Mein Text."}]}
    app.put(f"/api/firms/{firm_id}", json=mine)
    assert app.post(f"/api/firms/{firm_id}/read").json() == {"new_offers": 1}
    with Session(app.app.state.engine) as s:
        f = firms(s)[0][1]
    assert [(o.name, o.pitch) for o in f.offers][0] == ("Forschungszulage", "Mein Text.") and f.offers[1].name == "KI einführen"
    assert f.firm == "Kompass GmbH" and f.street == "Musterweg 5" and f.facts[0] == "Eins." and len(f.facts) == 2
    assert f.offers[0].link == f"{SITE}leistungen/zulage"
    app.put(f"/api/firms/{firm_id}", json=mine | {"website": "www.gibt-es-nicht.example"})
    with Session(app.app.state.engine) as s:
        assert firms(s)[0][1].offers[0].link == f"{SITE}leistungen/zulage"  # the form does not know the page of an offer
    assert app.post(f"/api/firms/{firm_id}/read").status_code == 422


def test_a_company_sees_the_public_calls_for_its_trade(app):
    from reachpilot.sources.open_data import CallSource

    class Calls(CallSource):
        def __init__(self): ...
        def count(self, profile):
            return 7 if (profile.industries, profile.regions, profile.radius_km) == (["Dachdecker"], ["Kassel"], 50) else 0

    app.app.state.services.sources["ausschreibungen"] = Calls()
    firm_id = app.post("/api/firms", json={"website": "kompass.example"}).json()["id"]
    assert "Ausschreibungen für" not in app.get("/firm").text  # nobody asks the state for grant advice
    app.put(f"/api/firms/{firm_id}", json={"firm": "Kramer GmbH", "city": "Kassel", "about": "Ihr Dachdecker für Kassel und Umgebung."})
    assert "7 offene Ausschreibungen für Dachdecker" in app.get("/firm").text
    form = app.post(f"/firm/{firm_id}/start", data={"offer": 0, "way": "calls", "region": "Kassel", "radius": "50"}).text
    assert 'value="Dachdecker"' in form and "Ihr Dachdecker für Kassel" in form
    with Session(app.app.state.engine) as s:
        assert s.exec(select(Campaign)).one().concept == "firms-company-ausschreibungen-finden"


def test_letters_come_from_the_company_and_go_to_a_person(app):
    firm_id = app.post("/api/firms", json={"website": "kompass.example"}).json()["id"]
    camp, (org,) = seed(app)
    with Session(app.app.state.engine) as s:
        c = s.get(Campaign, camp)
        c.sender_id = firm_id
        s.add(c)
        s.commit()
    assert app.put(f"/api/orgs/{org}/person", json={"name": "Dr. Mia Beispiel", "role": "Einkauf"}).json() == {"person": "Dr. Mia Beispiel, Einkauf"}
    sheet = app.get(f"/orgs/{org}/letter").text
    assert "Kompass Förderberatung GmbH" in sheet and "Musterweg 5" in sheet and "Alex Demo" in sheet
    assert "<span>Dr. Mia Beispiel</span>" in sheet and "Guten Tag Dr. Mia Beispiel," in sheet


def test_a_company_never_speaks_from_private_documents():
    from reachpilot.pipeline import _documents
    from reachpilot.profile import TargetProfile

    assert _documents(None, TargetProfile(offer_summary="x"), Firm(firm="A GmbH")) == ""


def test_no_model_writes_in_the_name_of_a_company():
    """A small one claimed years of experience with energy storage. The occasion, the offer and proven facts are enough."""
    from reachpilot.profile import TargetProfile

    cand = Candidate(name="HYDRO GmbH", source="cordis", source_url="u", raw={"occasion": RESEARCH})
    p = TargetProfile(mode="sales", concept=GRANTS, offer_summary="Wir beraten zur Forschungszulage.")
    d = write_message(p, cand, None, [], FakeLLM({}), "Alex", proof=["Seit 2011 haben wir 140 Projekte begleitet."])
    assert "Wir beraten zur Forschungszulage. Seit 2011 haben wir 140 Projekte begleitet.\n\nDürfen wir" in d.body
    assert d.linkedin_text.startswith("Guten Tag, wir beraten")


def test_a_letter_begins_with_the_occasion():
    from reachpilot.profile import TargetProfile

    cand = Candidate(name="HYDRO GmbH", source="cordis", source_url="u", raw={"occasion": RESEARCH})
    p = TargetProfile(mode="sales", concept=GRANTS, offer_summary="Wir beraten zur Forschungszulage.")
    d = write_message(p, cand, None, [], FakeLLM(), "Alex", person="Mia Beispiel", proof=["Seit 2011 am Markt."], quick=True)
    assert d.body.startswith("Guten Tag Mia Beispiel,\n\nin der EU-Datenbank CORDIS haben wir gelesen, dass Sie am Forschungsprojekt HYDRO arbeiten.")
    assert "Wir beraten zur Forschungszulage. Seit 2011 am Markt." in d.body and d.subject == "Ihr Forschungsprojekt HYDRO"
    assert "Dürfen wir Sie dazu anrufen?" in d.body and "Forschungsprojekt HYDRO gelesen" in d.call_script


# --- the way over LinkedIn ------------------------------------------------------------------------------------------------------------------


def test_the_request_names_the_reason_and_the_employer_but_offers_nothing():
    me = Firm(name="Alex", firm="Kompass Förderberatung GmbH")
    text = invitation("HYDRO GmbH", "Dr. Mia Beispiel", RESEARCH, me, get(GRANTS))
    assert len(text) <= INVITE and "HYDRO" in text and "Kompass" in text and not re.search(r"\b(bieten|Angebot|www|kostenlos)\b", text)
    long = invitation("Eine Firma mit einem sehr langen Namen GmbH", "Prof. Dr. Maximiliane Obermayr-Freudenberg", None, me, get(GRANTS))
    assert len(long) <= INVITE and long.startswith("Guten Tag Dr. Maximiliane Obermayr-Freudenberg,")
    assert invitation("X", "", None, Me(name="Alex"), get("firms-company-kunden-gewinnen")).startswith("Guten Tag, ich bin auf X aufmerksam")


def test_search_words_are_short():
    assert search_words("WoHatec - Gesellschaft für Haustechnik mbH", "Dr. Mia Beispiel", []) == "Mia Beispiel WoHatec"
    assert search_words("Falk Elektro GmbH", "", ["Geschäftsführung"]) == "Geschäftsführung Falk Elektro"
    assert search_words("Falk Elektro GmbH", "Mia Beispiel", ["Geschäftsführung", "Einkauf"]) == "Mia Beispiel Falk Elektro"
    assert search_words("Falk Elektro GmbH", "Mia Beispiel", ["Einkaufsleitung"]) == "Einkaufsleitung Falk Elektro"  # she runs it, she buys nothing


def test_an_offer_needs_a_documented_yes(app):
    _, (org,) = seed(app)
    page = app.get(f"/orgs/{org}").text
    assert "Vernetzen, ohne zu werben" in page and "Ohne Einwilligung ist Werbung über LinkedIn verboten" in page
    for key in ("find", "notice", "connect"):
        assert app.post(f"/api/orgs/{org}/step", json={"key": key}).status_code == 200
    assert track(app, org).state == "contacted" and track(app, org).due > TODAY.isoformat()
    assert app.post(f"/api/orgs/{org}/step", json={"key": "offer"}).status_code == 409
    said = app.post(f"/api/orgs/{org}/consent", json={"words": "Ja, gern", "way": "LinkedIn"}).json()["consent"]
    assert said == f"Einwilligung am {TODAY.day}.{TODAY.month}.{TODAY.year} über LinkedIn: „Ja, gern“" and track(app, org).state == "answered"
    page = app.get(f"/orgs/{org}").text
    assert "Ja, gern" in page and "vielen Dank, dass ich Ihnen etwas dazu" in page
    assert "Ohne Einwilligung ist Werbung über LinkedIn verboten" not in page
    assert app.post(f"/api/orgs/{org}/step", json={"key": "offer"}).status_code == 200


def test_a_contact_request_is_no_offer_to_ask_about(app):
    _, (org,) = seed(app)
    for key in ("find", "notice", "connect"):
        app.post(f"/api/orgs/{org}/step", json={"key": key})
    page = app.get(f"/orgs/{org}?lang=en").text
    assert "Haben Sie unser Angebot gesehen" not in page and "contacted</span>" in page
    app.put(f"/api/orgs/{org}/track", json={"state": "contacted", "via": "letter"})
    assert "Haben Sie unser Angebot gesehen" in app.get(f"/orgs/{org}?lang=de").text


def test_consent_by_mail_opens_the_mailbox(app):
    _, (org,) = seed(app)
    with Session(app.app.state.engine) as s:
        s.add(Contact(organisation_id=org, kind="email", value="info@sole0.example"))
        s.commit()
    app.post(f"/api/orgs/{org}/consent", json={"words": "Schicken Sie mir gern eine Mail", "way": "E-Mail"})
    with Session(app.app.state.engine) as s:
        assert s.exec(select(Contact).where(Contact.kind == "email")).one().legal_basis == "consent"


def test_two_people_a_day_on_working_days(app):
    camp, ids = seed(app, n=5)
    assert app.post(f"/api/campaigns/{camp}/linkedin", json={"per_day": 2}).json() == {"planned": 5}
    assert app.post(f"/api/campaigns/{camp}/linkedin", json={"per_day": 2}).status_code == 409
    days = [track(app, i).due for i in ids]
    assert days[0] == days[1] < days[2] == days[3] < days[4] and all(is_workday(date.fromisoformat(d)) for d in days)
    app.put(f"/api/orgs/{ids[0]}/track", json={"due": TODAY.isoformat()})
    page = app.get("/today").text
    assert "Nächster Schritt: Person finden" in page and "Geschäftsführung Trattoria 0" in page and '"key":"find"' in page
    app.post(f"/api/orgs/{ids[0]}/step", json={"key": "find"})
    assert "Nächster Schritt: Bei einem Beitrag mitreden" in app.get("/today").text


def test_nobody_is_written_to_at_christmas(session):
    assert {date(2026, 4, 6), date(2027, 3, 29)} <= holidays(2026) | holidays(2027)  # Easter Monday
    assert not is_workday(date(2026, 12, 25)) and not is_workday(date(2027, 3, 26)) and is_workday(date(2026, 12, 28))
    for i in range(3):
        session.add(Organisation(id=i + 1, campaign_id=1, name=str(i), dedupe_key=str(i)))
    session.commit()
    begin(session, [1, 2, 3], 1, today=date(2026, 12, 24))
    assert [t.due for t in session.exec(select(Track).order_by(Track.organisation_id))] == ["2026-12-24", "2026-12-28", "2026-12-29"]


def test_the_reminder_moves_by_three_days(app):
    """The button used to clear the reminder instead of moving it."""
    _, (org,) = seed(app)
    app.put(f"/api/orgs/{org}/track", json={"state": "contacted"})
    app.put(f"/api/orgs/{org}/track", json={"due": TODAY.isoformat()})
    assert f'{{"due":"{(TODAY + timedelta(days=3)).isoformat()}"}}' in app.get("/today").text.replace("&#34;", '"')


def test_every_step_is_explained_in_both_languages():
    for lang in ("de", "en"):
        t = translator(lang)
        for key in KEYS:
            for name in (f"path_{key}", f"path_{key}_help", f"path_done_{key}"):
                assert t(name) != name, name
    assert all(in_english(x) != x for x in [*DONE.values(), PLANNED, "Einwilligung am 1.2.2027 über Xing: „Ja“"])


def test_who_may_be_called():
    assert is_legal_person("Falk Elektro GmbH") and is_legal_person("Turnverein e.V.") and not is_legal_person("Malerbetrieb Kaya")


def test_calls_to_a_sole_trader_are_warned_about(app):
    _, (org,) = seed(app)
    page = app.get(f"/orgs/{org}").text
    assert "darfst du für Werbung nur mit ihrer Einwilligung anrufen" in page and "C-528/25" in page


# --- a comment on a post -------------------------------------------------------------------------------------------------------------------

POST = "Wir haben unsere Fertigung in Kassel auf Wasserstoff umgestellt. Der Umbau dauerte acht Monate und hat uns viel gelehrt."


def test_a_comment_talks_about_the_post_and_asks():
    good = "Acht Monate für den Umbau der Fertigung klingen schnell. Was hat Sie dabei am längsten aufgehalten?"
    llm = FakeLLM({Comment: lambda u: Comment(text=good)})
    assert comment_on(POST, llm) == good and wrong_with(good, POST) == []
    assert "unsere loesung" in wrong_with("Toller Beitrag, unsere Lösung hilft beim Umbau der Fertigung. Interesse?", POST)
    advert = FakeLLM({Comment: lambda u: Comment(text="Wir bieten Beratung zum Umbau Ihrer Fertigung an. Darf ich anrufen?")})
    assert comment_on(POST, advert) == ""  # then the hand-made ones have to do


def test_comments_by_hand_come_at_once(app):
    post = "Unser Umbau ist fertig. Von der Idee bis zum Start dauerte es 26 Monate. Wer hat das auch erlebt?"
    texts = suggestions(post)
    assert texts[0].startswith("„Von der Idee bis zum Start dauerte es 26 Monate“") and texts[1].startswith("26 Monate:") and len(texts) == 3
    assert all(t.endswith("?") for t in texts)
    assert app.post("/api/comment", json={"post": post}).json() == {"texts": texts}
    assert app.post("/api/comment", json={"post": "Zu kurz"}).status_code == 422
    with pytest.raises(LLMError):
        suggestions("Zu kurz")


# --- numbers --------------------------------------------------------------------------------------------------------------------------------


def test_numbers_count_ways_answers_and_steps(app):
    _, ids = seed(app, n=6)
    assert "Noch niemand kontaktiert" in app.get("/numbers").text
    for i in ids[:4]:
        app.put(f"/api/orgs/{i}/track", json={"state": "contacted", "via": "letter"})
    for key in ("find", "notice", "connect"):
        app.post(f"/api/orgs/{ids[4]}/step", json={"key": key})
    app.post(f"/api/orgs/{ids[0]}/reply", json={"text": "Guten Tag, das klingt gut. Rufen Sie mich gern an."})
    app.put(f"/api/orgs/{ids[0]}/track", json={"state": "won"})
    app.post(f"/api/orgs/{ids[5]}/call", json={"outcome": "declined"})
    page = app.get("/numbers").text
    assert "1 von 4" in page and "0 von 1" in page and "1 von 1" in page and "6 Kontakte bisher." in page
    assert re.search(r"<dt>Vernetzen, ohne zu werben</dt><dd><span style=\"width:100.0%\"></span>1</dd>", page)
    rows = list(csv.DictReader(io.StringIO(app.get("/api/crm.csv").text.lstrip("﻿")), delimiter=";"))
    assert len(rows) == 6 and next(r for r in rows if r["Firma"] == "Trattoria 0")["Stand"] == "Zusage"
    assert next(r for r in rows if r["Firma"] == "Trattoria 4")["Nächster LinkedIn-Schritt"] == "Danken und fragen"


def test_the_best_way_needs_enough_tries(app):
    _, ids = seed(app, n=10)
    for n, i in enumerate(ids):
        app.put(f"/api/orgs/{i}/track", json={"state": "contacted", "via": "letter" if n < 5 else "form"})
        if n in (0, 1, 5):
            app.put(f"/api/orgs/{i}/track", json={"state": "answered"})
    assert "Am häufigsten antwortet man dir auf diesem Weg: Brief." in app.get("/numbers").text


def test_deleting_a_search_also_deletes_the_people(app):
    camp, (org,) = seed(app)
    app.put(f"/api/orgs/{org}/person", json={"name": "Mia Beispiel"})
    app.post(f"/api/orgs/{org}/step", json={"key": "find"})
    app.delete(f"/api/campaigns/{camp}")
    with Session(app.app.state.engine) as s:
        assert not any(s.exec(select(t)).first() for t in (Contact, Entry, Message, Organisation))


@pytest.mark.parametrize("concept", [c.id for c in BY_ID.values() if c.field])
def test_what_a_goal_deals_with_reads_well(concept):
    """'field' stands after 'mit': 'Ich beschäftige mich mit der Forschungszulage.'"""
    assert not BY_ID[concept].field.startswith(("mit ", "die ", "das "))
