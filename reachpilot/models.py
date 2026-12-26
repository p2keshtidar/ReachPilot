"""Database tables. JSON payloads are stored as text columns to keep SQLite simple."""

from datetime import UTC, datetime

from sqlmodel import Field, SQLModel

MODES = ("job_application", "sales", "inquiry", "audience")  # audience = social media, see social.py
LEGAL_BASES = ("none", "consent", "existing_customer", "inquiry_request", "job_posting")
CONTACT_KINDS = ("email", "phone", "form", "address", "person")
MESSAGE_STATUSES = ("draft", "approved", "sent", "blocked", "failed")


def _now() -> datetime:
    return datetime.now(UTC)


class Campaign(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=_now)
    mode: str
    concept: str = ""  # see concepts.py
    description: str
    profile_json: str = ""
    status: str = "new"  # new | drafting | intake | running | ready | failed
    progress: str = ""
    batch_approved: bool = False
    csv_text: str = ""  # optional own list of organisations (sales / inquiry)
    watch: bool = False  # look for new matches once a day, see watch.py
    last_run: str = ""  # ISO time in UTC
    seen: str = ""  # when the user last looked at the results
    delivered: str = ""  # when the last report went to the customer, see ui_orders.py
    sender_id: int = 0  # the company the user writes for, 0 for themselves
    project_id: int = 0  # the undertaking this search is a part of, see projects.py


class Project(SQLModel, table=True):
    """A wedding, a move: several searches that belong together."""

    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=_now)
    kind: str  # see projects.txt
    title: str
    place: str = ""


class Sender(SQLModel, table=True):
    """A company the user works for, see firm.py."""

    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=_now)
    data_json: str = "{}"


class Organisation(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    campaign_id: int = Field(foreign_key="campaign.id", index=True)
    name: str
    city: str = ""
    domain: str = ""
    website: str = ""
    title: str = ""  # job title in job_application mode
    source: str = ""
    source_url: str = ""
    raw_json: str = "{}"
    dedupe_key: str = Field(index=True)
    name_key: str = Field(default="", index=True)
    error: str = ""
    found: str = ""  # ISO time in UTC


class Contact(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    organisation_id: int = Field(foreign_key="organisation.id", index=True)
    kind: str  # email | phone | form | address | person
    value: str
    source_url: str = ""
    legal_basis: str = "none"


class Research(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    organisation_id: int = Field(foreign_key="organisation.id", index=True)
    status: str  # ok | partial | failed
    facts_json: str = "{}"
    sources_json: str = "[]"
    reason: str = ""


class Score(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    organisation_id: int = Field(foreign_key="organisation.id", index=True)
    value: float
    features_json: str = "[]"
    reasons_json: str = "[]"


class Post(SQLModel, table=True):
    """One planned social media post. ReachPilot never publishes; the user copies the text."""

    id: int | None = Field(default=None, primary_key=True)
    campaign_id: int = Field(foreign_key="campaign.id", index=True)
    platform: str
    day: str  # ISO date
    kind: str = ""
    topic: str = ""
    text: str = ""
    status: str = "draft"  # draft | published | failed
    note: str = ""


TRACK_STATES = ("open", "contacted", "answered", "won", "lost")


class Track(SQLModel, table=True):
    """Where the user stands with one organisation, set by hand."""

    id: int | None = Field(default=None, primary_key=True)
    organisation_id: int = Field(foreign_key="organisation.id", index=True)
    state: str = "open"
    note: str = ""
    due: str = ""  # ISO date on which the user wants to be reminded
    updated_at: datetime = Field(default_factory=_now)


class Entry(SQLModel, table=True):
    """What happened with one organisation: every change of state, note, call and reply."""

    id: int | None = Field(default=None, primary_key=True)
    organisation_id: int = Field(foreign_key="organisation.id", index=True)
    created_at: datetime = Field(default_factory=_now)
    kind: str  # state | note | call | reply | sent | step | consent | occasion | found
    text: str = ""


class Blocked(SQLModel, table=True):
    """Whoever does not want to hear from the user again is left out of every later search."""

    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(index=True)  # dedupe key or name key of the organisation
    name: str = ""
    created_at: datetime = Field(default_factory=_now)


class Setting(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str = ""


class Known(SQLModel, table=True):
    """Somebody the user is connected with on LinkedIn, from their own export, see accounts.py."""

    id: int | None = Field(default=None, primary_key=True)
    name: str
    company: str = ""
    company_key: str = Field(default="", index=True)  # without the legal form, see dedupe.slug
    position: str = ""
    url: str = ""
    connected: str = ""  # as it stands in the file


class FitResult(SQLModel, table=True):
    """Check against the user's criteria, see agent/fit.py. data_json is empty if there was no text to check."""

    id: int | None = Field(default=None, primary_key=True)
    organisation_id: int = Field(foreign_key="organisation.id", index=True)
    data_json: str = ""


class Feedback(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    organisation_id: int = Field(foreign_key="organisation.id", index=True)
    label: int  # 1 = fits, 0 = does not fit


class BlindRating(SQLModel, table=True):
    """From the "Treffer bewerten" page only: random order, score hidden. Thumbs on the result list are not blind."""

    id: int | None = Field(default=None, primary_key=True)
    organisation_id: int = Field(foreign_key="organisation.id", index=True)
    label: int


class Message(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    organisation_id: int = Field(foreign_key="organisation.id", index=True)
    channel: str  # email | form | call | letter | linkedin, direct for finds
    subject: str = ""
    body: str = ""
    call_script: str = ""
    form_text: str = ""
    linkedin_text: str = ""
    status: str = "draft"
    block_reason: str = ""
    sent_at: datetime | None = None
    edited: bool = False  # the user changed the text: no later run replaces it


class Document(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    text: str
    path: str = ""  # stored original file
    attach: bool = False  # send as attachment with emails (e.g. CV in job applications)


class Chunk(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    document_id: int = Field(foreign_key="document.id", index=True)
    text: str
    vector_json: str = "[]"
