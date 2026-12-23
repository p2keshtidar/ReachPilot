import pytest
from pydantic import ValidationError

from reachpilot.agent.research import OrgFacts
from reachpilot.llm.base import LLMError
from reachpilot.llm.fake import FakeLLM
from reachpilot.models import Chunk
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.writer import Draft, write_message

PROFILE = TargetProfile(mode="job_application", offer_summary="Werkstudent Backend-Entwicklung")
CAND = Candidate(name="Beispiel Software GmbH", city="Frankfurt", title="Werkstudent Python (m/w/d)", source="t", source_url="u")
FACTS = OrgFacts(summary="Entwickelt Logistik-Software", hiring=True)
CHUNKS = [Chunk(document_id=1, text="Zwei Jahre Erfahrung als Java-Backend-Entwickler mit Spring Boot und PostgreSQL.")]


def draft(claims, subject="Bewerbung"):
    return Draft(
        subject=subject,
        body="Sehr geehrte Damen und Herren, ...",
        call_script="Hallo ...",
        form_text="Ich interessiere mich ...",
        linkedin_text="Hallo!",
        claims_used=claims,
    )


def test_grounded_draft_accepted_and_subject_set():
    llm = FakeLLM({Draft: lambda u: draft(["Erfahrung als Java-Backend-Entwickler mit Spring Boot"])})
    d = write_message(PROFILE, CAND, FACTS, CHUNKS, llm, sender_name="Alex Demo")
    assert d.subject == "Bewerbung als Werkstudent Python (m/w/d)"
    assert len(llm.calls) == 1
    prompt = llm.calls[0][1]
    assert "Spring Boot" in prompt and "Logistik-Software" in prompt and "Alex Demo" in prompt


def test_unsupported_claim_triggers_regeneration():
    outputs = [draft(["Fünf Jahre Erfahrung mit Kubernetes in Großprojekten"]), draft(["Java-Backend-Entwickler mit Spring Boot"])]
    llm = FakeLLM({Draft: lambda u: outputs.pop(0)})
    write_message(PROFILE, CAND, FACTS, CHUNKS, llm, sender_name="Alex Demo")
    assert len(llm.calls) == 2 and "Kubernetes" in llm.calls[1][1]


def test_still_unsupported_after_retry_raises():
    llm = FakeLLM({Draft: lambda u: draft(["Promotion in Quantenphysik an der ETH"])})
    with pytest.raises(LLMError):
        write_message(PROFILE, CAND, FACTS, CHUNKS, llm, sender_name="Alex Demo")


def test_linkedin_length_limited():
    with pytest.raises(ValidationError):
        Draft(subject="s", body="b", call_script="c", form_text="f", linkedin_text="x" * 301)


def test_sales_subject_not_forced():
    p = PROFILE.model_copy(update={"mode": "sales"})
    llm = FakeLLM({Draft: lambda u: draft([], subject="Online-Reservierung für Ihr Restaurant")})
    assert write_message(p, CAND, FACTS, CHUNKS, llm, sender_name="A").subject == "Online-Reservierung für Ihr Restaurant"
