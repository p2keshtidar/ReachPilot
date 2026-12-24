import re
from typing import Protocol

from pydantic import BaseModel, Field, field_validator

from reachpilot.profile import TargetProfile

AGENCY_WISH = re.compile(r"zeitarbeit|leiharbeit|personaldienst|personalvermitt|arbeitnehmerueberlass")  # the user wants no temp agencies


class Candidate(BaseModel):
    """An organisation found in a source, before research."""

    name: str
    city: str = ""
    website: str | None = None
    email: str | None = None
    phone: str | None = None
    title: str | None = None  # job title (job_application mode)
    legal_basis: str = "none"  # only CSV imports can carry consent / existing customer
    source: str
    source_url: str
    description: str = ""  # full text of the posting, when the source has one
    distance_km: float | None = None  # from the searched place, when the source knows it
    match: str = ""  # exact | related | different, see agent/triage.py
    raw: dict = Field(default_factory=dict)
    extra_contacts: list[dict] = Field(default_factory=list)  # further contacts merged from other sources, each with its own basis

    @field_validator("website")
    @classmethod
    def _http_only(cls, v: str | None) -> str | None:
        """Only http(s) links are kept; 'www.x.de' becomes 'https://www.x.de'; anything else (javascript:, mailto:) is dropped."""
        if not v or not v.strip():
            return None
        v = v.strip()
        if "://" not in v and ":" not in v and "." in v:
            v = "https://" + v
        return v if v.lower().startswith(("http://", "https://")) else None


class Source(Protocol):
    name: str

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]: ...
