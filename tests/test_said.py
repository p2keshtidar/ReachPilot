import re
from pathlib import Path

from fastapi.testclient import TestClient

from reachpilot.app import create_app
from reachpilot.said import in_english, speaker
from reachpilot.send.policy import UWG_REASON

ROOT = Path(__file__).parent.parent / "reachpilot"


def test_the_apps_own_sentences_exist_in_english():
    assert in_english("Aus der Ausschreibung: „Du baust Datenstrecken“") == "From the posting: „Du baust Datenstrecken“"
    assert in_english("Nicht erfüllt: Platz für mindestens 40 Personen") == "Not met: Room for 40 people"
    assert in_english("Anstellungsart: Werkstudent") == "Employment type: working student"
    assert in_english("Angerufen: später. Frau Klein") == "Called: later. Frau Klein"
    assert in_english("Start\n12 neue Organisationen\n✓ Café Sole\nFertig") == "Start\n12 new organisations\n✓ Café Sole\nDone"
    assert in_english("Wir backen selbst.") == "Wir backen selbst." and in_english(None) == ""
    assert speaker("de")("Fertig") == "Fertig"


def test_every_progress_line_is_known():
    """A new German line in the search must not reach English readers untranslated."""
    code = (ROOT / "pipeline.py").read_text(encoding="utf-8")
    lines = re.findall(r'_log\(session, camp, f?"([^"]+)"', code)
    assert len(lines) > 12
    for line in lines:
        text = re.sub(r"\{[^{}]*\}", "5", line)
        if re.search("[a-zäöü]{4}", text) and text != "Start":
            assert in_english(text) != text, text


def test_error_messages_speak_the_language_of_the_page(settings):
    with TestClient(create_app(settings)) as client:
        ask = {"mode": "sales", "description": " "}
        assert client.post("/api/campaigns", json=ask).json()["detail"] == "Beschreibung fehlt"
        client.cookies.set("lang", "en")
        assert client.post("/api/campaigns", json=ask).json()["detail"] == "Description missing"


def test_every_error_message_is_known():
    for name in ("api.py", "api_desk.py", "ui.py", "ui_desk.py", "ui_accounts.py", "accounts.py", "finds.py"):
        for text in re.findall(r'(?:HTTPException\(\d+, |ValueError\()"([^"]+)"', (ROOT / name).read_text(encoding="utf-8")):
            assert in_english(text) != text, text


def test_the_legal_reason_exists_in_english():
    assert "section 7 UWG" in in_english(UWG_REASON)
