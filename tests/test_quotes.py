"""Replies side by side: every price from the reply, a sum only where it is certain."""

import pytest

from reachpilot.quotes import amounts_in, euros, group_size, total_of
from tests.test_desk import app, seed  # noqa: F401


@pytest.mark.parametrize(
    ("text", "total", "how"),
    [
        ("Der Raum kostet 180 €, das Menü 34,50 € pro Person.", 1560.0, "40 × 34,50 € + 180 €"),
        ("Alles zusammen 1.250 Euro.", 1250.0, ""),
        ("Buffet 41 € p. P., dazu 200 € Kaution.", 1640.0, "40 × 41 €"),
        ("Menü eins 30 € pro Person, Menü zwei 38 € pro Person.", None, ""),  # which one?
        ("Der Saal kostet 300 €, mit Garten 450 €.", None, ""),
        ("Wir berechnen 55 € pro Stunde.", None, ""),
        ("Gern, melden Sie sich.", None, ""),
    ],
)
def test_the_price_for_the_whole_group(text, total, how):
    assert total_of(amounts_in(text), 40) == (total, how)


def test_without_a_group_nothing_is_multiplied():
    assert total_of(amounts_in("34,50 € pro Person"), 0) == (None, "") and group_size("Weihnachtsfeier mit 40 Personen") == 40
    assert euros(1234.5) == "1.234,50 €" and euros(180) == "180 €" and [a.per for a in amounts_in("pro Monat 90 €")] == ["month"]


def test_the_page_puts_the_cheapest_first(app):  # noqa: F811
    camp, ids = seed(app, mode="inquiry", concept="venue", n=4)
    assert "Noch keine Antworten" in app.get(f"/campaigns/{camp}/answers").text and "Antworten vergleichen" not in app.get(f"/campaigns/{camp}").text
    said = ("Das Menü kostet 50 € pro Person.", "Menü 30 € pro Person, frei am 11. Dezember. Wann kommen Sie?", "Leider ausgebucht.")
    for i, text in zip(ids, said, strict=False):
        app.post(f"/api/orgs/{i}/reply", json={"text": text})
    app.put(f"/api/orgs/{ids[2]}/track", json={"state": "lost"})
    assert "3 haben geantwortet." in app.get(f"/campaigns/{camp}").text
    page = app.get(f"/campaigns/{camp}/answers?people=20&lang=de").text
    assert page.index("Trattoria 1") < page.index("Trattoria 0") < page.index("Trattoria 2")
    assert "<strong>600 €</strong>" in page and "20 × 30 €" in page and page.count("am günstigsten") == 1 and "Wann kommen Sie?" in page
    assert "<strong>" + "1.000 €" in page and "cheapest" in app.get(f"/campaigns/{camp}/answers?people=20&lang=en").text
