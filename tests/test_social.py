"""Posting plan: what may be claimed, platform limits, dates, exports and the whole way through the pages."""

from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.api import draft_in_background
from reachpilot.app import create_app
from reachpilot.concepts import ALL
from reachpilot.frames import frames
from reachpilot.llm.fake import FakeLLM
from reachpilot.models import Campaign, Post
from reachpilot.social import (
    GIVES,
    MAX_POSTS,
    PLATFORMS,
    Brief,
    BriefDraft,
    PostText,
    Subject,
    Topic,
    Topics,
    assemble,
    bad_sentences,
    clumsy_sentences,
    draft_brief,
    facts_for,
    find_date,
    find_subject,
    in_the_users_words,
    schedule,
    slots,
    to_csv,
    to_ics,
    write_post,
)
from tests.test_pipeline import make_services

FACTS = "Unser Verein sucht Mitglieder. Training ist mittwochs um 19 Uhr. Wir bieten Training für Anfänger."


@pytest.mark.parametrize(
    "sentence",
    [
        "Schon 500 Menschen machen mit.",
        "Studien zeigen, dass Sport glücklich macht.",
        "Wir sind der beste Verein der Stadt.",
        "Mehr unter www.falsch.example/x.",
        "Komm am Freitag vorbei.",
        "Wir bieten Physiotherapie, Ernährungsberatung und Massagen.",
        "Ich persönlich liebe diesen Sport.",
        "Melde dich bei [Name].",
    ],
)
def test_unproven_statements_are_found(sentence):
    assert bad_sentences(sentence, FACTS) == [sentence]


def test_proven_and_harmless_statements_pass():
    assert bad_sentences("Unser Training ist mittwochs um 19 Uhr. Hast du Lust? Hier sind 3 Tipps.\n1. Trau dich.", FACTS) == []


@pytest.mark.parametrize("name", PLATFORMS)
def test_every_platform_limit_is_kept_without_cutting_words(name):
    text = " ".join(f"Das ist der Satz Nummer {i} in einem langen Text." for i in range(200))
    out = assemble(text, ["Eins", "Zwei zwei", "Drei", "Vier", "Fuenf", "Sechs"], "Mehr: www.a.example", name)
    assert len(out) <= PLATFORMS[name].limit and "Mehr: www.a.example" in out and out.count("#") <= PLATFORMS[name].hashtags
    assert out.split("\n\n")[0].endswith("Text.")


def test_dates_start_on_monday_and_respect_a_chosen_start():
    assert schedule(Brief(per_week=2, weeks=2), date(2026, 12, 23)) == [date(2026, 12, 29), date(2026, 12, 31), date(2027, 1, 5), date(2027, 1, 7)]
    days = schedule(Brief(per_week=3, weeks=1, start="2027-01-06"), date(2026, 12, 23))
    assert days[0] == date(2027, 1, 6) and len(days) == 3


def test_offers_are_rare_and_total_is_capped():
    plan = slots(Brief(platforms=list(PLATFORMS), per_week=5, weeks=8))
    assert len(plan) * len(PLATFORMS) <= MAX_POSTS and [k for _, k in plan].count("Angebot") <= len(plan) / 4 + 1


def test_draft_does_not_invent_an_age_group():
    llm = FakeLLM({BriefDraft: lambda u: BriefDraft(audience="Menschen von 18 bis 60 Jahren", platforms=["Facebook"])})
    b = draft_brief("Unser Verein sucht Mitglieder", llm)
    assert b.audience == "" and b.voice == "wir" and b.platforms == ["Facebook"]


def test_documents_about_something_else_stay_out():
    cv = "Entwicklung einer App mit Python im Studium.\nUnser Volleyballtraining findet in der Halle Nord statt."
    facts = facts_for(Brief(goal="Volleyballtraining bekannt machen", use_documents=True), cv)
    assert "Halle Nord" in facts and "Python" not in facts
    assert facts_for(Brief(goal="Volleyballtraining"), cv) == "Volleyballtraining"  # only when asked to


def test_useful_posts_talk_about_the_reader_only():
    answer = PostText(text="Wer kennt das nicht. Ich spiele seit Jahren. Hast du Zeit? Magst du Teams? Kauf Schuhe.", hashtags=["Sport"])
    llm = FakeLLM({PostText: lambda u: answer.model_copy()})
    text = write_post(Brief(audience="x", address="du"), Topic(title="t", point="p"), GIVES[0], "Instagram", FACTS, llm)
    assert text == "Wer kennt das nicht.\n• Hast du Zeit?\n• Magst du Teams?\n\n#Sport"
    assert "Training" not in llm.calls[0][1]  # the offer is not even shown to the model


def test_exports():
    p = Post(id=1, campaign_id=2, platform="X", day="2027-01-05", kind="Frage", topic="Zeit, Ort; mehr", text="=1+1\nZeile " + "ä" * 90)
    ics = to_ics([p], datetime(2026, 12, 23, tzinfo=UTC))
    assert "DTSTART;VALUE=DATE:20270105" in ics and r"Zeit\, Ort\; mehr" in ics and all(len(x.encode()) <= 75 for x in ics.split("\r\n"))
    assert "'=1+1" in to_csv([p])


def test_whole_way_from_description_to_plan(settings):
    services = make_services()
    count = iter(range(1000))
    names = "Halle Netz Aufschlag Abend Wochenende Schuhe Regeln Teams Freunde Anfang Pause Ziel".split()
    services.llm.builders |= {
        BriefDraft: lambda u: BriefDraft(audience="Sportbegeisterte", platforms=["Instagram"]),
        Topics: lambda u: Topics(topics=[Topic(title=f"Thema {names[next(count) % 12]}", point="Ein Gedanke.") for _ in range(4)]),
        PostText: lambda u: PostText(text="Hast du mittwochs Zeit für Sport? Magst du Bewegung im Team?", hashtags=["Volleyball"]),
    }
    app = create_app(settings, services=services)
    with TestClient(app) as client:
        page = client.post("/campaigns", data={"mode": "audience", "description": "Unser Verein sucht Mitglieder"})
        url = str(page.url)
        assert "Wen möchtest du erreichen?" in page.text and "Sportbegeisterte" in page.text
        form = {"goal": "Unser Verein sucht Mitglieder", "audience": "", "platforms": ["Instagram"], "subject": "Volleyball", "address": "du"}
        form |= {"per_week": "2", "weeks": "2"}
        assert client.post(url + "/start", data=form).status_code == 422
        r = client.post(
            url + "/start", data=form | {"audience": "Sportbegeisterte", "platforms": ["Instagram", "X"], "facts": FACTS, "next_step": "Schreib uns!"}
        )
        assert r.text.count("data-post=") == 8 and "Dein Beitragsplan" in r.text and "Schreib uns!" in r.text
        cid = url.rsplit("/", 1)[1]
        with Session(app.state.engine) as s:
            ids = {p.platform: p.id for p in s.exec(select(Post))}
        saved = client.patch(f"/api/posts/{ids['Instagram']}", json={"text": "Neu", "status": "published"})
        assert saved.status_code == 200 and saved.json()["text"] == "Neu"
        assert client.patch(f"/api/posts/{ids['X']}", json={"text": "a" * 281}).status_code == 422
        assert client.get(f"/api/campaigns/{cid}/posts.ics").text.count("BEGIN:VEVENT") == 8
        assert client.get(f"/api/campaigns/{cid}/posts.csv").text.count("Instagram") == 4
        assert "Stimmt das so?" in client.post(url + "/refine").text
        assert "Stimmt das so?" in client.post(url + "/switch", data={"to": "sales"}).text


def test_no_search_turns_into_posts(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        cid = client.post("/api/campaigns", json={"mode": "sales", "description": "Software für Praxen"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        assert "/switch" not in client.get(f"/campaigns/{cid}").text
        assert client.post(f"/campaigns/{cid}/switch", data={"to": "audience"}).status_code == 404


@pytest.mark.parametrize("address", ["Sie", "du"])
@pytest.mark.parametrize("concept", [c.id for c in ALL if c.kinds])
def test_ready_made_questions_are_clean(concept, address):
    texts = [x for kind in GIVES for x in frames(concept, kind, "Schwimmkurse für Kinder", address)]
    assert len(texts) >= 4 and len(set(texts)) == len(texts)
    for x in texts:
        assert "{" not in x and "?" in x and len(x) <= 400 and clumsy_sentences(x, address) == []
        assert bad_sentences(x, "Schwimmkurse für Kinder") == [], x
    assert not any("Stichwort" in x or "Thema " in x for x in frames(concept, "Frage", "", address))


def old_plan(client, concept, text):
    """Posting plans are not offered any more, those made before still work."""
    with Session(client.app.state.engine) as s:
        camp = Campaign(mode="audience", concept=concept, description=text, status="drafting")
        s.add(camp)
        s.commit()
        number = camp.id
    draft_in_background(client.app, number)
    return client.get(f"/campaigns/{number}")


def test_plan_never_repeats_a_question(settings):
    services = make_services()
    services.llm.builders |= {
        BriefDraft: lambda u: BriefDraft(audience="Eltern", platforms=["Facebook"]),
        Subject: lambda u: Subject(subject="Schwimmkurse"),
        PostText: lambda u: PostText(text="Die Schwimmkurse finden im Hallenbad in Hanau statt, immer am Nachmittag."),
    }
    with TestClient(create_app(settings, services=services)) as client:
        page = old_plan(client, "topic", "Wir geben Schwimmkurse in Hanau.")
        assert 'value="Schwimmkurse"' in page.text
        form = {"goal": "Wir geben Schwimmkurse in Hanau.", "subject": "Schwimmkurse", "audience": "Eltern", "platforms": "Facebook"}
        client.post(f"{page.url}/start", data=form | {"weeks": "6", "facts": "Die Kurse sind im Hallenbad.\nDie Kurse sind am Nachmittag."})
        with Session(client.app.state.engine) as s:
            asked = [p.text for p in s.exec(select(Post)) if p.kind in GIVES]
    assert len(asked) >= 5 and len(set(asked)) == len(asked) and sum("Schwimmkurse" in x for x in asked) >= 4


def test_subject_must_come_from_the_user():
    def say(word):
        return find_subject("Wir geben Schwimmkurse für Kinder in Hanau.", FakeLLM({Subject: lambda u: Subject(subject=word)}))

    assert say("Schwimmkurse für Kinder") == "Schwimmkurse für Kinder" and say("Wasserspaß Akademie") == "" and say("geben") == ""


def test_clumsy_sentences():
    assert clumsy_sentences("Wir laden dich ein. Kommen Sie vorbei, wenn Sie Zeit haben.", "du") == ["Kommen Sie vorbei, wenn Sie Zeit haben."]
    assert clumsy_sentences("Kommst du?", "Sie") and clumsy_sentences("Wir möchten viele Gäste erreichen.", "Sie")
    assert clumsy_sentences("Kommen Sie vorbei. Sie finden uns am Markt.", "Sie") == []


def test_own_facts_stand_in_when_the_model_fails(settings):
    services = make_services()
    services.llm.builders[PostText] = lambda u: PostText(text="Studien zeigen, dass 90 Prozent begeistert sind.")
    with TestClient(create_app(settings, services=services)) as client:
        page = old_plan(client, "offer", "Wir vermieten Zelte.")
        form = {"goal": "Wir vermieten Zelte.", "subject": "Zelte", "audience": "Vereine", "platforms": "Facebook", "weeks": "2"}
        plan = client.post(f"{page.url}/start", data=form | {"facts": "Ein Zelt kostet 40 Euro\nWir liefern in Trier", "next_step": "Ruf an!"}).text
    assert "Ein Zelt kostet 40 Euro. Wir liefern in Trier." in plan and "Ruf an!" in plan and "90 Prozent" not in plan


TUTOR = "Ich gebe Nachhilfe in Mathe.\nDie erste Stunde ist kostenlos.\nIch studiere Mathematik auf Lehramt."


@pytest.mark.parametrize(
    ("sentence", "fine"),
    [
        ("Daher biete ich kostenlose Nachhilfe in Mathe an.", False),
        ("Die erste Stunde Nachhilfe ist gratis.", True),
        ("Als Mathematikstudentin gebe ich Nachhilfe in Mathe.", False),
        ("Ob meine Kinder von der Nachhilfe profitieren, weiß ich nicht.", False),
        ("Ich studiere Mathematik auf Lehramt.", True),
        ("Ich achte darauf, dass die Inhalte individuell auf Ihre Bedürfnisse zugeschnitten sind.", False),
    ],
)
def test_facts_are_not_stretched(sentence, fine):
    assert (sentence not in bad_sentences(sentence, TUTOR)) == fine


def test_near_copies_become_the_words_of_the_user():
    facts = "Wir proben donnerstags um 20 Uhr im Pfarrsaal."
    assert in_the_users_words("Wir probieren donnerstags um 20 Uhr im Pfarrsaal. Komm vorbei!", facts) == f"{facts} Komm vorbei!"
    other = "Wir proben donnerstags um 19 Uhr im Pfarrsaal."
    assert in_the_users_words(other, facts) == other


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("Unser Verein feiert am 20. Juni ein Sommerfest.", "2027-06-20"),
        ("Tag der offenen Tür am 31.12.", "2026-12-31"),
        ("Konzert am 3.5.2027 um 19 Uhr", "2027-05-03"),
        ("Vom 3. Mai bis 5. Mai", ""),
        ("Das Fest war am 3.5.2020.", ""),
        ("Wir treffen uns bald.", ""),
    ],
)
def test_the_date_comes_from_the_description(text, day):
    assert find_date(text, date(2026, 12, 24)) == day


def test_later_posts_are_made_of_the_users_own_sentences():
    from datetime import date, timedelta

    from reachpilot.frames import composed, countdown
    from reachpilot.social import Topic, from_facts, in_the_users_words, own_thing, told

    assert told("Ich eröffne ein Café in Mainz und möchte, dass Eltern davon erfahren.") == "Ich eröffne ein Café in Mainz."

    goal = "Unser Chor in Bonn sucht neue Stimmen"
    facts = ["Wir proben donnerstags um 19 Uhr im Gemeindehaus.", "Noten lesen muss niemand können."]
    texts = [composed("members", "Chor", f"{goal}.", facts, "du", n) for n in range(4)]
    assert len(set(texts)) == 4 and all(facts[0] in x and goal in x for x in texts) and texts[0].endswith("Schau einfach einmal vorbei.")
    assert composed("members", "Chor", goal, facts[:1], "du", 0) == "" and composed("hire", "Chor", goal, facts, "du", 0) == ""
    assert [countdown(n) for n in (0, 1, 3, 7, 14, 40)][1:3] == ["Morgen ist es so weit!", "In drei Tagen ist es so weit!"]
    end = date(2027, 2, 20)
    brief = Brief(goal="Am 20. Februar laden wir zum Repair-Café ein", subject="Repair-Café", concept="event")
    brief.facts = "Eintritt frei.\nVon 14 bis 18 Uhr."
    brief.event_date, topic = end.isoformat(), Topic(title="x", point="x")
    days = [(end - timedelta(days=n), "Termin", topic) for n in (28, 7, 1)]
    made = from_facts(brief, days)
    assert [made[i].split("\n")[0] for i in range(3)] == ["Noch vier Wochen!", "Noch eine Woche!", "Morgen ist es so weit!"]
    brief.goal = "Unser Café soll bekannter werden"
    assert from_facts(brief, [(end, "Termin", topic)] * 2) == {}  # an aim is nothing to tell the readers
    assert "proben" in in_the_users_words("Wir probieren donnerstags um 19 Uhr im Gemeindehaus zusammen.", facts[0])
    assert own_thing("Unser Chor in Bonn sucht Sänger") == "Chor" and own_thing("Hilfe gesucht") == ""
