"""Writes one personal message per organisation, grounded in the user's documents and the research."""

import re

from pydantic import BaseModel, Field

from reachpilot.agent.research import OrgFacts
from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.models import Chunk
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

GROUNDING_THRESHOLD = 0.6
_PLACEHOLDER = re.compile(r"\[[^\]\n]{2,40}\]")  # "[mein Unternehmen]" must never reach a recipient


class Draft(BaseModel):
    subject: str
    body: str = Field(description="Email/letter body, 120-220 words, ends with the sender name.")
    call_script: str = Field(description="Short phone opener: who I am, why I call, one question.")
    form_text: str = Field(description="Text for a contact form, max 600 characters.")
    linkedin_text: str = Field(max_length=300, description="LinkedIn connection note, max 300 characters.")
    claims_used: list[str] = Field(default_factory=list, description="Every statement about the sender, copied from the sender documents.")


SYSTEM = """You write a short, personal first message from the sender to one organisation.
Rules:
- Mention something specific about the organisation from the research (no generic flattery).
- Statements about the sender may ONLY come from the sender documents; list each such statement in claims_used.
- Never invent numbers, names, references, prices or experience.
- Never use placeholders in square brackets. Leave out what you do not know.
- The user has not applied, called or met them before. Without research, do not say you saw their website.
- Polite, concrete, no hard selling, one clear next step (call, short meeting, reply).
- Mode job_application: a cover letter for the posting. Mode sales: offer the product/service. Mode inquiry: ask for
  what the sender needs.
- Write in {language}."""

_TOKEN = re.compile(r"[a-z0-9äöüß+#]{4,}")
_FIRST_PERSON = re.compile(r"\b(ich|mein\w*|mir|mich|wir|unser\w*|i|my|we|our)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_WORD = re.compile(r"[a-z0-9äöüß+#.]+")
# Words that state a capability or credential. In a sentence about the sender they must be backed by the documents.
CLAIM_TERMS = {
    "python",
    "java",
    "javascript",
    "typescript",
    "kotlin",
    "swift",
    "go",
    "rust",
    "c++",
    "c#",
    "php",
    "ruby",
    "scala",
    "sql",
    "postgresql",
    "mysql",
    "mongodb",
    "redis",
    "spring",
    "django",
    "flask",
    "fastapi",
    "react",
    "angular",
    "vue",
    "flutter",
    "android",
    "ios",
    "docker",
    "kubernetes",
    "terraform",
    "aws",
    "azure",
    "gcp",
    "linux",
    "sap",
    "salesforce",
    "excel",
    "power",
    "tableau",
    "spark",
    "hadoop",
    "tensorflow",
    "pytorch",
    "llm",
    "ml",
    "scrum",
    "itil",
    "cisco",
    "bachelor",
    "master",
    "promotion",
    "doktor",
    "diplom",
    "zertifikat",
    "zertifiziert",
    "certified",
    "phd",
    "mba",
    "teamleiter",
    "teamleitung",
    "leiter",
    "head",
    "senior",
    "lead",
    "geschäftsführer",
    "gründer",
    "founder",
}


def unsupported_body_sentences(body: str, grounding: str) -> list[str]:
    """First-person sentences that name a skill, credential, role or number not found in the sender's documents."""
    pool = set(_WORD.findall(fold(grounding)))
    pool |= {w.strip(".") for w in pool}
    bad = []
    for sentence in _SENTENCE.split(body):
        if not _FIRST_PERSON.search(sentence):
            continue
        words = {w.strip(".") for w in _WORD.findall(fold(sentence))}
        claims = {w for w in words if w in CLAIM_TERMS or any(ch.isdigit() for ch in w)}
        if claims - pool:
            bad.append(sentence.strip())
    return bad


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall(fold(text)))


def unsupported_claims(claims: list[str], grounding: str) -> list[str]:
    pool = _tokens(grounding)
    bad = []
    for claim in claims:
        toks = _tokens(claim)
        if toks and len(toks & pool) / len(toks) < GROUNDING_THRESHOLD:
            bad.append(claim)
    return bad


def _prompt(profile: TargetProfile, cand: Candidate, facts: OrgFacts | None, chunks: list[Chunk], sender_name: str) -> str:
    docs = "\n---\n".join([c.text for c in chunks] + ([profile.details] if profile.details else [])) or "(no documents uploaded)"
    research = facts.model_dump_json(exclude_none=True) if facts else "(no research available)"
    return (
        f"Mode: {profile.mode}\nSender name: {sender_name}\nSender goal: {profile.offer_summary}\n\n"
        f"Organisation: {cand.name}, {cand.city}\nPosting title: {cand.title or '-'}\nResearch: {research}\n\n"
        f"Sender documents:\n{docs}"
    )


def write_message(
    profile: TargetProfile,
    cand: Candidate,
    facts: OrgFacts | None,
    user_chunks: list[Chunk],
    llm: LLMProvider,
    sender_name: str,
    language: str = "de",
) -> Draft:
    system = SYSTEM.format(language="German" if language == "de" else "English")
    user = _prompt(profile, cand, facts, user_chunks, sender_name)
    grounding = " ".join(c.text for c in user_chunks) + f" {profile.offer_summary} {profile.details}"
    # first-person sentences may also mention facts about the organisation (e.g. "I read that you have 60 seats")
    context = f"{grounding} {cand.name} {cand.city} {cand.title or ''} {facts.model_dump_json() if facts else ''}"
    draft = llm.complete(system, user, Draft)
    bad = unsupported_claims(draft.claims_used, grounding) + unsupported_body_sentences(draft.body, context) + _PLACEHOLDER.findall(draft.body)
    if bad:
        retry = user + "\n\nThese statements are NOT supported by the sender documents. Remove them:\n- " + "\n- ".join(bad)
        draft = llm.complete(system, retry, Draft)
        bad = unsupported_claims(draft.claims_used, grounding) + unsupported_body_sentences(draft.body, context) + _PLACEHOLDER.findall(draft.body)
        if bad:
            raise LLMError("Nachricht enthält Aussagen, die nicht in deinen Unterlagen stehen: " + "; ".join(bad))
    if profile.mode == "job_application" and cand.title and not draft.subject.lower().startswith("bewerbung als"):
        draft.subject = f"Bewerbung als {cand.title}"
    return draft
