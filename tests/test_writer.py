import re

import pytest
from pydantic import ValidationError

from reachpilot.agent.research import OrgFacts
from reachpilot.concepts import ALL, BY_ID, TREE
from reachpilot.llm.base import LLMError
from reachpilot.llm.fake import FakeLLM
from reachpilot.models import Chunk
from reachpilot.profile import TargetProfile, draft_profile
from reachpilot.sources.base import Candidate
from reachpilot.writer import Draft, Letter, _drop_guessed_expansions, as_we, clean_title, find_pairs, for_recipient, problems, tighten, write_message

PROFILE = TargetProfile(mode="job_application", offer_summary="Werkstudent Backend-Entwicklung")
CAND = Candidate(name="Beispiel Software GmbH", city="Frankfurt", title="Werkstudent Python (m/w/d)", source="t", source_url="u")
FACTS = OrgFacts(summary="Entwickelt Logistik-Software", hiring=True)
CHUNKS = [Chunk(document_id=1, text="Zwei Jahre Erfahrung als Java-Backend-Entwickler mit Spring Boot und PostgreSQL.")]


def draft(claims, subject="Bewerbung"):
    return Draft(
        subject=subject,
        body="Ich habe Backends mit Spring Boot gebaut und Datenbanken mit PostgreSQL betreut.",
        call_script="Hallo ...",
        form_text="Ich interessiere mich ...",
        linkedin_text="Hallo!",
        claims_used=claims,
    )


def test_grounded_draft_accepted_and_subject_set():
    llm = FakeLLM({Letter: lambda u: draft(["Erfahrung als Java-Backend-Entwickler mit Spring Boot"])})
    d = write_message(PROFILE, CAND, FACTS, CHUNKS, llm, sender_name="Alex Demo")
    assert d.subject == "Bewerbung als Werkstudent Python (m/w/d)"
    assert len(llm.calls) == 1
    prompt = llm.calls[0][1]
    assert "Spring Boot" in prompt and "Logistik-Software" in prompt and "Alex Demo" in prompt


def test_unsupported_claim_triggers_regeneration():
    outputs = [draft(["Fünf Jahre Erfahrung mit Kubernetes in Großprojekten"]), draft(["Java-Backend-Entwickler mit Spring Boot"])]
    llm = FakeLLM({Letter: lambda u: outputs.pop(0)})
    write_message(PROFILE, CAND, FACTS, CHUNKS, llm, sender_name="Alex Demo")
    assert len(llm.calls) == 2 and "Kubernetes" in llm.calls[1][1]


def test_still_unsupported_after_retry_is_cut_out():
    def letter(user):
        claim = "Meine Promotion in Quantenphysik schloss ich an der ETH ab."
        return Letter(
            subject="s", body=f"{claim} Ich habe Backends mit Spring Boot gebaut und PostgreSQL betreut, zwei Jahre lang.", claims_used=[claim]
        )

    d = write_message(PROFILE, CAND, FACTS, CHUNKS, FakeLLM({Letter: letter}), sender_name="Alex Demo")
    assert "Quantenphysik" not in d.body and "Spring Boot" in d.body


def test_nothing_left_after_cutting_raises():
    llm = FakeLLM({Letter: lambda u: Letter(subject="s", body="Meine Promotion in Quantenphysik.", claims_used=["Promotion in Quantenphysik"])})
    with pytest.raises(LLMError):
        write_message(PROFILE, CAND, FACTS, CHUNKS, llm, sender_name="Alex Demo")


def test_linkedin_length_limited():
    with pytest.raises(ValidationError):
        Draft(subject="s", body="b", call_script="c", form_text="f", linkedin_text="x" * 301)


def test_sales_subject_not_forced():
    p = PROFILE.model_copy(update={"mode": "sales"})
    llm = FakeLLM({Letter: lambda u: draft([], subject="Online-Reservierung für Ihr Restaurant")})
    assert write_message(p, CAND, FACTS, CHUNKS, llm, sender_name="A").subject == "Online-Reservierung für Ihr Restaurant"


POST = """Deine Aufgaben: Du baust Schnittstellen mit Spring Boot für unsere Lagersoftware.
Du pflegst BIM-Modelle für Bauprojekte. Wir bieten einen Obstkorb und viele andere Vorteile."""
CV = """Alex Demo | Backend | Lebenslauf
Entwicklung einer Bibliotheks-App mit Spring Boot und PostgreSQL im Studium.
Bedienung im Service am Wochenende seit 2023."""


def test_pairs_come_from_the_texts():
    pairs = find_pairs(POST, CV)
    assert len(pairs) == 1 and "Lagersoftware" in pairs[0].wanted and "Bibliotheks-App" in pairs[0].proof


def test_letter_quotes_posting_and_has_code_made_parts():
    llm = FakeLLM(
        {Letter: lambda u: Letter(subject="x", body="Hallo,\nIch habe im Studium eine Bibliotheks-App mit Spring Boot entwickelt.\nViele Grüße\nX")}
    )
    d = write_message(PROFILE, CAND, FACTS, [], llm, "Alex Demo", text=POST, documents=CV)
    assert d.body.startswith("Sehr geehrte Damen und Herren,\n\nin Ihrer Ausschreibung") and "„Du baust Schnittstellen mit Spring Boot" in d.body
    assert d.body.count("Grüße") == 1 and d.body.endswith("Alex Demo") and "Werkstudent Python" in d.call_script
    assert "Alex Demo" in d.linkedin_text and len(d.linkedin_text) <= 300


@pytest.mark.parametrize(
    "sentence",
    [
        "Durch meine Erfahrung mit BIM passe ich gut.",  # wanted by them, not in the documents
        "Ich habe mich bei Ihnen beworben.",
        "Mein Profil: https://www.linkedin.com/in/alex-falsch/",
        "Rufen Sie mich an: +49 170 1234567.",
        "Ich vertrete [mein Unternehmen] seit Jahren.",
    ],
)
def test_sentences_that_must_not_go_out(sentence):
    assert problems(sentence, CV, CV + POST, POST)


def test_made_up_statement_about_the_organisation():
    assert problems("Sie suchen Unterstützung beim Aufbau interner Chatbots.", CV, CV + POST, POST)
    assert not problems("Sie pflegen BIM-Modelle für Bauprojekte.", CV, CV + POST, POST)


def test_cut_off_title_is_repaired():
    assert clean_title("Werkstudent Softwareentwicklung mit Schwerpunkt KI-gest ...") == "Werkstudent Softwareentwicklung"
    assert clean_title("Werkstudent Python (m/w/d)") == "Werkstudent Python (m/w/d)"


OFFER = CV + "\nAngebot: Online-Reservierungssystem für Restaurants, 29 Euro pro Monat.\nFunktionen: Gäste buchen ihren Tisch rund um die Uhr."


def test_sales_message_leaves_the_cv_out_and_quotes_the_website():
    p = TargetProfile(mode="sales", offer_summary="Ich verkaufe ein Online-Reservierungssystem für Restaurants.")
    llm = FakeLLM({Letter: lambda u: Letter(subject="Tische online", body="Mit meinem System buchen Ihre Gäste ihren Tisch rund um die Uhr selbst.")})
    d = write_message(p, CAND, None, [], llm, "Alex", text="Pasta wie bei Oma.\nReservierungen nehmen wir nur telefonisch an.", documents=OFFER)
    assert "Bibliotheks-App" not in llm.calls[0][1] and "rund um die Uhr" in llm.calls[0][1]
    assert "„Reservierungen nehmen wir nur telefonisch an“" in d.body


def test_inquiry_is_the_request_itself():
    p = TargetProfile(mode="inquiry", offer_summary="Ich suche einen Raum für 40 Personen.", details="Bis wann? Am 18. Dezember.")
    llm = FakeLLM()
    d = write_message(p, CAND, None, [], llm, "Alex", text="Wir haben einen Saal.", documents=CV)
    assert llm.calls == [] and "ich suche einen Raum für 40 Personen. Am 18. Dezember." in d.body and "Spring" not in d.body


def test_experience_taken_from_the_posting_is_refused():
    post = "Du bereitest Bilddaten auf."
    assert problems("Ich habe Erfahrung mit Bilddaten.", CV, CV + post, post)


def test_guessed_long_form_of_an_abbreviation_is_dropped():
    assert _drop_guessed_expansions("Ein Assistent mit Reaktions-Gerät (RAG).", "KI-Assistent mit RAG") == "Ein Assistent mit RAG."
    assert _drop_guessed_expansions("Kurs in Cybersecurity (ISC).", "Cybersecurity (ISC)") == "Kurs in Cybersecurity (ISC)."


def test_learned_what_only_the_posting_mentions_is_refused():
    post = "Du bereitest Bilddaten auf."
    assert problems("Im Studium habe ich gelernt, wie man Bilddaten vorbereitet.", CV, CV + post, post)


def test_own_words_reach_the_application():
    p = PROFILE.model_copy(update={"concept": "initiative", "details": "Wie viele Stunden pro Woche? 30\nIch habe fünf Jahre lang Möbel gebaut."})
    llm = FakeLLM({Letter: lambda u: Letter(subject="", body="Ich bin Tischlerin und arbeite gern mit Massivholz und alten Möbeln.")})
    d = write_message(p, CAND.model_copy(update={"title": None}), None, [], llm, "Alex")
    assert "fünf Jahre lang Möbel gebaut." in d.body and d.subject == "Initiativbewerbung" and "Stunden" not in d.body


def test_offer_without_further_facts_is_not_embellished():
    p = TargetProfile(mode="sales", offer_summary="Ich verkaufe Kassensysteme für kleine Läden.")
    llm = FakeLLM()
    d = write_message(p, CAND, None, [], llm, "Alex", text="Wir verkaufen Wolle.", documents=CV)
    assert llm.calls == [] and d.subject == "Eine Idee für Beispiel Software GmbH" and "ich verkaufe Kassensysteme" in d.body


def test_padding_and_skill_lists_are_cut_if_something_concrete_remains():
    story = "Im Studium habe ich eine Bibliotheks-App mit Spring Boot gebaut und an zwei Hochschulen eingeführt."
    skills = "Ich kenne Python, Java, SQL, Git, Docker, Scikit-learn und Linux."
    assert tighten(f"{story} {skills} Ich bin daher geeignet für die Stelle.") == story
    assert tighten(skills) == skills


def test_the_recipient_reads_an_offer_not_a_search():
    text = "Wir liefern frisch geröstete Kaffeebohnen und suchen Cafés in Darmstadt, die wechseln möchten. Ideal sind kleine Betriebe."
    assert for_recipient(text, "sales") == "Wir liefern frisch geröstete Kaffeebohnen."
    assert for_recipient("Wir suchen Kunden.", "sales") == "Wir suchen Kunden."  # better than nothing
    assert for_recipient(text, "inquiry") == text  # a request is the message


def test_companies_and_clubs_say_we():
    for c in ALL:
        assert not re.search(r"\b(ich|mir|mich)\b", as_we(f"{c.ask} {c.call}"), re.I) or c.mode in ("audience", "job_application"), c.id
    profile = TargetProfile(mode="sales", concept="firms-company-kunden-gewinnen", offer_summary="Wir reinigen Büros in Fulda.")
    cand = Candidate(name="Kanzlei", source="t", source_url="u")
    draft = write_message(profile, cand, None, [], FakeLLM(), "Alex", text="Unsere Büros in Fulda haben täglich für Sie geöffnet.")
    assert "auf Ihrer Website haben wir gelesen" in draft.body and " ich " not in draft.body


def test_named_kinds_of_businesses_win():
    found = TargetProfile(offer_summary="x", regions=["Darmstadt"])
    llm = FakeLLM({TargetProfile: lambda u: found})
    concept = "firms-company-kunden-gewinnen--gastronomie-und-hotels"
    assert draft_profile("Wir liefern Kaffee und suchen Cafés in Darmstadt", "sales", llm, concept).industries == ["Cafe"]
    assert len(draft_profile("Wir liefern Kaffee in Darmstadt", "sales", llm, concept).industries) == 3


def test_search_wishes_stay_out_of_an_application():
    text = "Ich studiere Informatik und suche eine Werkstudentenstelle in Frankfurt. Python ist Pflicht, kein Vertrieb."
    assert for_recipient(text, "job_application") == "Ich studiere Informatik."
    goal = "Ich bin gelernte Tischlerin und möchte mich in Kassel vorstellen."
    profile = TargetProfile(mode="job_application", concept="initiative", offer_summary=goal)
    draft = write_message(profile, Candidate(name="Schreinerei", source="t", source_url="u"), None, [], FakeLLM(), "Alex")
    assert "ich bin gelernte Tischlerin. Gern stelle ich mich bei Ihnen vor." in draft.body and "Kassel" not in draft.body


def test_businesses_addressed_by_name_are_searched_and_nothing_is_made_a_must():
    found = TargetProfile(offer_summary="x", regions=["Kassel"], must_have=["Erfahrung im Schreinerhandwerk"])
    p = draft_profile(
        "Ich bin gelernte Tischlerin und möchte mich bei Schreinereien im Raum Kassel vorstellen.",
        "job_application",
        FakeLLM({TargetProfile: lambda u: found}),
        "firms-person-initiativ-bewerben--im-handwerk",
    )
    assert p.industries == ["Schreiner"] and p.must_have == []


def test_a_sentence_without_full_stop_is_finished_before_the_question():
    p = TargetProfile(mode="inquiry", concept="sponsors", offer_summary="unsere Schule in Mainz sucht Sponsoren für ein Sommerfest")
    d = write_message(
        p, Candidate(name="A", source="openstreetmap", source_url="u"), None, [], FakeLLM({Letter: lambda u: Letter(subject="x", body="y")}), "Alex"
    )
    assert "Unsere Schule in Mainz sucht Sponsoren für ein Sommerfest. Wer entscheidet" in d.call_script


def written(concept: str, text: str, *answers: str) -> Draft:
    plan = BY_ID[concept]
    profile = TargetProfile(mode=plan.mode, concept=concept, offer_summary=text, details="\n".join(answers), from_map=plan.from_map)
    return write_message(profile, Candidate(name="A", source="openstreetmap", source_url="u"), None, [], FakeLLM(), "Alex Beispiel")


def test_answers_from_the_form_stand_in_the_message_with_their_name():
    d = written("firms-person-anwalt-finden", "Anwalt in Kassel", "Frist: bis Montag", "Worum es geht: ich wurde gekündigt", "Ich habe Zeit.")
    assert "ich habe eine Anfrage: Anwalt in Kassel. Ich habe Zeit.\n\nFrist: bis Montag.\nWorum es geht: ich wurde gekündigt.\n" in d.body
    assert "Ich habe eine Anfrage: Anwalt in Kassel. Übernehmen Sie" in d.call_script and "Montag" not in d.call_script
    d = written("firms-company-kunden-gewinnen", "Wir bauen Solaranlagen und suchen Kunden", "Das können wir belegen: 120 Anlagen seit 2019")
    assert "wir bauen Solaranlagen.\n\nDas können wir belegen: 120 Anlagen seit 2019.\n" in d.body


def test_a_new_sentence_begins_with_a_capital_letter():
    """After the quote stood a full stop, and then: "ich habe eine Anfrage"."""
    goal = "firms-person-handwerker-finden--schreiner"
    profile = TargetProfile(mode="inquiry", concept=goal, offer_summary="Schreiner für einen Einbauschrank", must_have=["Einbauschrank"])
    page = "Wir fertigen nach Ihren Angaben jeden Einbauschrank genau nach Maß an."
    d = write_message(profile, Candidate(name="A", source="openstreetmap", source_url="u"), None, [], FakeLLM(), "Alex Beispiel", text=page)
    assert "genau nach Maß an“.\n\nIch habe eine Anfrage: Schreiner für einen Einbauschrank." in d.body


def test_an_application_on_own_initiative_says_who_writes_and_when():
    care = "firms-person-initiativ-bewerben--in-der-pflege"
    answers = ("Das bringe ich mit: drei Jahre im Pflegeheim", "Beginn und Stunden pro Woche: ab März")
    d = written(care, "ich suche eine Stelle in Kassel, ich bin Pflegefachkraft", *answers)
    assert "ich bin Pflegefachkraft. Gern stelle ich mich" in d.body and "Das bringe ich mit: drei Jahre im Pflegeheim.\nBeginn" in d.body
    assert "ich möchte mich initiativ bei Ihnen bewerben: Stelle als Koch in Kassel." in written(care, "Stelle als Koch in Kassel").body
    d = written("firms-person-schnuppern-und-lernen", "Meine Tochter ist 15 und sucht im Mai einen Platz in Bamberg.")
    assert "Gern kommen wir vorher einmal vorbei." in d.body and "Haben Sie in dieser Zeit einen Platz frei?" in d.body


def test_nobody_else_learns_what_kind_of_partner_somebody_wishes_for():
    d = written("people-person-partner-fuers-leben-finden", "Ich bin 41 und wünsche mir eine feste Beziehung.", "Das wünsche ich mir: Treue")
    for text in (d.body, d.call_script, d.form_text, d.linkedin_text):
        assert "neue Leute kennenlernen" in text and not re.search(r"41|Beziehung|Treue", text)


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ("Klempner in Fulda, Wasserhahn tropft", "ich habe eine Anfrage: Klempner in Fulda, Wasserhahn tropft."),
        ("suche Wohnung in Kassel", "ich suche: Wohnung in Kassel."),
        ("Suche eine Wohnung in Kassel", "ich suche eine Wohnung in Kassel."),
        ("brauchen dringend einen Dachdecker", "wir brauchen dringend einen Dachdecker."),
        ("Mein Vermieter hat mir gekündigt", "Mein Vermieter hat mir gekündigt."),
        ("Reparieren Sie Fahrräder?", "Reparieren Sie Fahrräder?"),
    ],
)
def test_what_was_typed_for_a_search_becomes_a_sentence(typed, said):
    assert for_recipient(typed, "inquiry") == said


def test_every_goal_closes_with_a_question_that_fits_it():
    asks = {BY_ID[f"firms-person-{x}"].ask for x in ("tisch-reservieren", "kurs-oder-schule-finden", "freiwilliges-jahr-machen", "geschaeft-finden")}
    assert len(asks) == 4 and "Tisch" in BY_ID["firms-person-tisch-reservieren--bar"].ask
    for c in ALL + TREE:
        assert not c.ask or "?" in c.ask, c.id
        assert c.mode == "job_application" or c.call.endswith("?"), c.id
    assert BY_ID["firms-person-kunst-ausstellen"].call == "Können Sie sich eine Ausstellung bei Ihnen vorstellen?"  # on the phone the question alone
