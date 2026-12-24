"""Shorter, friendlier, more formal: nothing may be added, and the frame of a letter stays."""

import pytest
from fastapi.testclient import TestClient

from reachpilot.agent.rewrite import REFUSED, Rewritten, added, rewrite
from reachpilot.app import create_app
from reachpilot.frames import PICTURES, picture_idea
from reachpilot.llm.base import LLMError
from reachpilot.llm.fake import FakeLLM
from reachpilot.social import FORMATS
from tests.test_pipeline import make_services

OLD = """Guten Tag,

wir betreiben drei Cafés in Regensburg und suchen einen Lieferanten für 40 Liter Milch pro Woche. Bisher holen wir sie selbst ab.

Mit freundlichen Grüßen
Alex Demo"""


def answers(*texts):
    left = list(texts)
    return FakeLLM({Rewritten: lambda u: Rewritten(text=left.pop(0))})


def test_greeting_and_sign_off_stay():
    new = rewrite(OLD, "shorter", "Sie", answers("Hallo!\n\nWir suchen für drei Cafés 40 Liter Milch pro Woche.\n\nViele Grüße\nX"))
    assert new == "Guten Tag,\n\nwir suchen für drei Cafés 40 Liter Milch pro Woche.\n\nMit freundlichen Grüßen\nAlex Demo"


def test_additions_are_refused_after_a_second_try():
    llm = answers("Wir sind einzigartig und suchen 50 Liter Milch.", "Wir suchen 40 Liter Milch pro Woche.")
    assert "40 Liter" in rewrite(OLD, "shorter", "Sie", llm) and "50 Liter" in llm.calls[1][1]
    invented = ("Seit 1990 kaufen wir Milch.", "Rufen Sie Frau Klein an, wir suchen Milch.", "Wir suchen frische Milch.")
    with pytest.raises(LLMError, match="hinzuzuerfinden"):
        rewrite(OLD, "formal", "Sie", answers(*invented))


def test_shorter_really_is_shorter():
    same = "wir betreiben drei Cafés in Regensburg und suchen einen Lieferanten für 40 Liter Milch pro Woche. Bisher holen wir sie selbst ab."
    with pytest.raises(LLMError):
        rewrite(OLD, "shorter", "Sie", answers(same, same, same))


def test_the_question_survives_and_nobody_else_starts_speaking():
    old = "Wir betreiben drei Cafés und suchen seit Wochen einen Lieferanten für Milch und Eier. Können Sie uns beliefern?"
    assert rewrite(old, "shorter", "Sie", answers("Wir suchen Milch und Eier für drei Cafés.")).endswith("Können Sie uns beliefern?")
    assert added("Ich suche Milch.", old, "Sie") == ["Ich"] and added("Wir bieten umfassende Milch.", old, "Sie")
    second = rewrite(old, "friendlier", "Sie", answers(old, "Für unsere drei Cafés suchen wir Milch und Eier. Können Sie uns beliefern?"))
    assert second.startswith("Für unsere drei Cafés")  # the same text again is no answer


def test_what_counts_as_added():
    assert added("Wir suchen Milch.", OLD, "Sie") == []
    assert (
        added("Kommt am Freitag vorbei", OLD, "Sie") and added("Melde dich gern", OLD, "Sie") and added("Sie schrieben: „Milch ist gut“", OLD, "Sie")
    )


def test_api(settings):
    services = make_services()
    services.llm.builders[Rewritten] = lambda u: Rewritten(text="Wir suchen Milch für drei Cafés.")
    with TestClient(create_app(settings, services=services)) as client:
        r = client.post("/api/rewrite", json={"text": OLD, "style": "shorter"})
        assert r.status_code == 200 and "wir suchen Milch" in r.json()["text"]
        services.llm.builders[Rewritten] = lambda u: Rewritten(text="Garantiert 100 % Bio!")
        assert client.post("/api/rewrite", json={"text": OLD, "style": "formal"}).json()["detail"] == REFUSED
        assert client.post("/api/rewrite", json={"text": OLD, "style": "lustig"}).status_code == 422


def test_picture_ideas_fit_the_platform():
    assert set(PICTURES) <= set(FORMATS)
    assert picture_idea("Instagram", "Einblick", 0) != picture_idea("Instagram", "Einblick", 1)
    assert picture_idea("Newsletter", "Einblick", 0) == "" and picture_idea("Instagram", "Gesuch", 0) == ""
