"""Reading replies: the kind, dates, prices and questions, and answers that invent nothing."""

from datetime import date

import pytest

from reachpilot.replies import KINDS, find_dates, own_words, read_reply, spoken

TODAY = date(2026, 12, 24)  # a Thursday


def read(text, mode="inquiry", **kw):
    return read_reply(text, mode, "Alex Demo\n069 123", today=TODAY, **kw)


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Wir möchten Sie kennenlernen. Passt Ihnen Donnerstag, der 14. Januar, um 15 Uhr?", "appointment"),
        ("Moin, ja passt. Freitag 16 Uhr?", "appointment"),
        ("Leider sind wir am 12.12. schon ausgebucht. Wir wünschen Ihnen eine schöne Feier.", "decline"),
        ("Wir haben uns für einen anderen Bewerber entschieden und wünschen Ihnen alles Gute.", "decline"),
        ("Kein Interesse.", "decline"),
        ("Unser Raum kostet 350 € pro Abend, dazu kommt das Buffet für 28,50 Euro pro Person.", "offer"),
        ("Ihre Bewerbung ist bei uns eingegangen. Wir melden uns in den nächsten zwei Wochen.", "received"),
        ("Ich bin bis einschließlich 6. Januar nicht im Büro.", "away"),
        ("Wir wünschen keine Werbung. Löschen Sie unsere Daten.", "stop"),
        ("Klingt super, wir machen gerne mit!", "interest"),
        ("Danke. Wie viele Personen werden Sie denn sein?", "question"),
        ("Thank you for your application, but we cannot offer you the position.", "decline"),
        ("ok", "unclear"),
    ],
)
def test_kinds(text, kind):
    assert read(text).kind == kind


def test_dates_are_understood_and_never_guessed():
    assert find_dates("Kommen Sie am 14. Januar um 15:30 Uhr", TODAY)[0][0] == "2027-01-14T15:30"
    assert find_dates("Termin: 12.02.27, 11:00", TODAY)[0][0] == "2027-02-12T11:00"
    assert find_dates("Bitte kommen Sie am Dienstag um 9 Uhr", TODAY)[0][0] == "2026-12-29T09:00"
    assert find_dates("Am 31.2. geht es nicht, und 3.500 Euro sind kein Datum", TODAY) == []
    assert spoken("2027-01-14T15:00") == "Donnerstag, 14. Januar, um 15 Uhr" and spoken("2027-03-05") == "Freitag, 5. März"


def test_an_appointment_leads_to_a_reminder_and_two_answers():
    r = read("Wir laden Sie zum Gespräch ein: 14. Januar, 15 Uhr. Bitte bringen Sie Ihre Zeugnisse mit.", "job_application")
    assert r.due == "2027-01-14" and r.wants == ["Zeugnis"]
    yes, other = r.answers
    assert "Der Termin am Donnerstag, 14. Januar, um 15 Uhr passt mir gut." in yes.text and yes.text.endswith("Alex Demo\n069 123")
    assert "kann ich leider nicht" in other.text


def test_a_company_answers_with_we():
    text = read("Gern machen wir das für 1.200 Euro.", we=True).answers[0].text
    assert "Wir nehmen es gern an" in text and "1.200 Euro" in text and " ich " not in text


def test_questions_are_quoted_for_the_answer():
    r = read("Gern. Wie viele Gäste erwarten Sie? Und wann soll es losgehen?")
    assert r.questions == ["Wie viele Gäste erwarten Sie?", "Und wann soll es losgehen?"]
    assert r.kind == "question" and "„Wie viele Gäste erwarten Sie?“" in r.answers[0].text


def test_interest_with_a_question_gets_an_answer_to_both():
    text = read("Das klingt interessant. Was kostet das System im Monat?").answers[0].text
    assert "Das freut mich sehr" in text and "Zu Ihrer Frage „Was kostet das System im Monat?“" in text
    offer = read("Gern! Der Raum kostet 180 €, das Menü 34,50 €. Wie viele Gäste erwarten Sie?")
    assert offer.kind == "offer" and offer.money == ["180 €", "34,50 €"] and "Wie viele Gäste" in offer.answers[0].text


def test_states_are_only_suggested():
    assert read("Leider müssen wir absagen.").state == "lost" and read("Wir sind gern dabei!").state == "won"
    assert read("Ihre Anfrage wird bearbeitet.").state == "" and read("Ihre Anfrage wird bearbeitet.").answers == []


def test_quoted_mail_below_does_not_count():
    text = "Danke, wir sind dabei!\n\nAm 20.12.2026 um 10:12 schrieb Alex Demo:\n> Leider ist alles ausgebucht"
    assert own_words(text) == "Danke, wir sind dabei!" and read(text).kind == "interest"
    assert set(KINDS) >= {r.kind for r in (read(text), read("ok"))}
