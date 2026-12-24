"""Posts from the sender's own articles: good paragraphs, word for word, and never something the text does not say."""

import httpx
from sqlmodel import Session, select

from reachpilot.articles import SENTENCE, alike, as_post, find_articles, passages
from reachpilot.llm.fake import FakeLLM
from reachpilot.models import Campaign, Post
from reachpilot.social import ARTICLE, Brief, PostText, fact_topics, facts_for, run_plan, told, with_articles
from reachpilot.web.fetcher import Fetcher, heading_of

SITE = "https://www.kompass.example"
SMALL = (
    "„Dafür sind wir zu klein.\" Diesen Satz hören wir in fast jedem ersten Gespräch. Die Forschungszulage kennt aber keine Mindestgröße. "
    "Es zählt allein, ob ein Betrieb etwas entwickelt, dessen Ergebnis am Anfang offen ist. Das trifft auf viele Werkstätten zu."
)
BACK = (
    "Der Antrag auf Forschungszulage ist auch für abgeschlossene Vorhaben möglich. Zum 1. Januar beginnt jedes Jahr die Rechnung neu, "
    "und bzw. steht hier nur als Falle für den Satztrenner. Ein Blick auf die letzten drei Jahre lohnt sich deshalb fast immer für einen Betrieb."
)
PAGES = {
    f"{SITE}/": "<a href='/blog/'>Blog</a><a href='/impressum'>Impressum</a>",
    f"{SITE}/blog/": "<a href='/blog/drei-irrtuemer-ueber-die-forschungszulage/'>12.11.2026<h3>Drei Irrtümer</h3>Was viele glauben</a>"
    "<a href='/blog/sommerfest-im-garten-des-bueros/'>Unser Sommerfest im Garten</a><a href='/blog/tag/steuern/'>Alle Beiträge zu Steuern hier</a>",
    f"{SITE}/blog/drei-irrtuemer-ueber-die-forschungszulage/": f"<h1>Drei Irrtümer über die Forschungszulage</h1><p>{SMALL}</p><p>{BACK}</p>",
    f"{SITE}/blog/sommerfest-im-garten-des-bueros/": "<h1>Sommerfest</h1><p>Es gab Kuchen.</p>",
}


def fetcher(pages: dict = PAGES) -> Fetcher:
    def answer(request):
        html = pages.get(str(request.url))
        return httpx.Response(200, html=f"<html><body>{html}</body></html>") if html else httpx.Response(404)

    return Fetcher(httpx.Client(transport=httpx.MockTransport(answer)), "test", delay_s=0)


def test_sentences_end_where_they_end():
    assert len(SENTENCE.split("Zum 1. Januar 2026 gilt das. Es sind bzw. waren 3 Mio. Euro im Jahr 2025. Danach kommt mehr.")) == 3


def test_a_passage_can_be_understood_on_its_own():
    text = "\n".join(
        [
            "Das ist dabei besonders wichtig. Damit beginnt jede Planung, und so geht es auch weiter bis zum Ende des Vorhabens im nächsten Jahr. "
            "Deshalb rechnen wir zuerst. Danach schreiben wir den Antrag, prüfen ihn und schicken ihn an die richtige Stelle.",
            "Der zweite ist die Vorfinanzierung. Zuschüsse fließen meist spät und gegen Nachweis, das Unternehmen gibt also zuerst selbst Geld aus. "
            "Wer das nicht einplant, steht mitten im Projekt ohne flüssige Mittel da und muss es unterbrechen.",
            "In der folgenden Tabelle stehen alle Sätze für die Jahre bis 2026, siehe auch Abschnitt 4 weiter unten auf dieser Seite im Text.",
            SMALL,
        ]
    )
    assert passages(text, "Forschungszulage") == [SMALL.replace('klein."', "klein.“")]  # every other paragraph points somewhere else


def test_the_right_articles_are_found():
    (found,) = find_articles(SITE, "Forschungszulage", fetcher())
    assert found.title == "Drei Irrtümer über die Forschungszulage" and len(found.passages) == 2
    assert find_articles(SITE, "Bürgschaften", fetcher()) == [] and find_articles("www.weg.example", "x", fetcher()) == []
    assert find_articles("kompass.example/blog/", "Forschungszulage", fetcher())  # typed without www
    alone = find_articles(f"{SITE}/blog/drei-irrtuemer-ueber-die-forschungszulage/", "Forschungszulage", fetcher())
    assert alone[0].url.endswith("forschungszulage/") and heading_of("<h1>A <b>B</b></h1>") == "A B" and heading_of("<h1>A</h1><h1>B</h1>") == ""


def test_a_post_is_easy_to_read_and_ends_with_a_question():
    text = as_post(passages(SMALL, "Forschungszulage")[0], "Sie", 0)
    assert text.startswith("„Dafür sind wir zu klein.“ Diesen Satz") and text.endswith("\n\nKennen Sie das?") and text.count("\n\n") == 3
    assert as_post("Das gilt seit 2026 für alle Betriebe im ganzen Land. Fragen Sie sich das auch?", "Sie", 0).count("?") == 1
    assert alike(BACK, BACK) and not alike(BACK, "Im Garten gab es Kuchen, Kaffee und ein kleines Konzert der Nachbarschaft.")


def test_most_posts_come_from_the_articles():
    plan = [(None, k) for k in ("Frage", "Checkliste", "Einblick", "Frage", "Checkliste", "Angebot")]
    assert [k for _, k in with_articles(plan, 9)] == [ARTICLE, ARTICLE, ARTICLE, "Frage", ARTICLE, "Angebot"]
    assert [k for _, k in with_articles(plan, 1)] == [ARTICLE, "Checkliste", "Einblick", "Frage", "Checkliste", "Angebot"]
    assert with_articles(plan, 0) == plan


def test_the_plan_quotes_the_articles_and_links_them(session):
    brief = Brief(
        goal="Kompass soll für Forschungszulage bekannt werden. Wir prüfen, was gefördert wird.",
        subject="Forschungszulage",
        audience="Geschäftsführung",
        platforms=["LinkedIn", "X"],
        voice="wir",
        articles=SITE,
        concept="people-company-kunden-ueber-linkedin-gewinnen",
        next_step="Mehr dazu: kompass.example",
        facts="Wir prüfen, was gefördert wird.",
    )
    camp = Campaign(mode="audience", concept=brief.concept, description="x", profile_json=brief.model_dump_json())
    session.add(camp)
    session.commit()
    llm = FakeLLM({PostText: lambda u: PostText(text="Kompass soll bekannt werden. Wir prüfen, was gefördert wird. Wir prüfen, was gefördert wird.")})
    run_plan(session, camp.id, llm, fetcher=fetcher())
    posts = session.exec(select(Post).order_by(Post.id)).all()
    quoted = [p for p in posts if p.kind == ARTICLE]
    assert len(quoted) == 4 and "2 Absätze taugen für Beiträge" in session.get(Campaign, camp.id).progress
    assert all(f"Mehr dazu: {SITE}/blog/drei-irrtuemer" in p.text for p in quoted) and all(len(p.text) <= 280 for p in quoted if p.platform == "X")
    assert not any("bekannt werden" in p.text for p in posts)  # the aim is for ReachPilot, not for the readers


def test_the_aim_stays_out_of_the_facts():
    goal = "Kompass soll für Forschungszulage bekannt werden. Wir prüfen, was gefördert wird."
    brief = Brief(goal=goal, facts="Seit 2011 am Markt tätig.")
    assert told(goal) == "Wir prüfen, was gefördert wird." and "bekannt" not in facts_for(brief, "")
    assert [t.point for t in fact_topics(brief, facts_for(brief, ""))] == ["Seit 2011 am Markt tätig.", "Wir prüfen, was gefördert wird."]
    assert told("Meine Praxis soll bekannter werden.") == "Meine Praxis soll bekannter werden."  # nothing else is known


def test_the_offer_of_a_company_brings_its_articles_along(tmp_path):
    from fastapi.testclient import TestClient

    from reachpilot.app import create_app
    from reachpilot.settings import Settings
    from tests.test_company import SITE as FIRM
    from tests.test_company import fetcher as firm_fetcher
    from tests.test_pipeline import make_services

    services = make_services()
    services.fetcher = firm_fetcher()
    with TestClient(create_app(Settings(db_url=f"sqlite:///{tmp_path}/t.db", fetch_delay_s=0), services=services)) as client:
        firm = client.post("/api/firms", json={"website": "kompass.example"}).json()["id"]
        form = client.post(f"/firm/{firm}/start", data={"offer": 0, "way": "people"}).text
        assert 'name="articles"' in form and 'value="kompass.example"' in form
        with Session(client.app.state.engine) as s:
            assert Brief.model_validate_json(s.exec(select(Campaign)).one().profile_json).page == f"{FIRM}leistungen/zulage"
