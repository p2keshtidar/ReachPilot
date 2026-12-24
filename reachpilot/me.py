"""Who is writing: name and contact details for signatures, letters and notices. Stored on this computer only."""

from pydantic import BaseModel, field_validator
from sqlmodel import Session

from reachpilot.models import Setting


class Me(BaseModel):
    name: str = ""
    street: str = ""
    postcode: str = ""
    city: str = ""
    phone: str = ""
    email: str = ""
    website: str = ""

    @field_validator("*")
    @classmethod
    def _one_line(cls, value: str) -> str:
        return " ".join(value.split())[:120]

    @property
    def reach(self) -> list[str]:
        """How to answer, below the name."""
        return [x for x in (self.phone, self.email, self.website) if x]

    @property
    def address(self) -> list[str]:
        return [x for x in (self.name, self.street, f"{self.postcode} {self.city}".strip()) if x]


def load_me(session: Session, name: str = "") -> Me:
    """name: from the .env file, used until something is entered on the settings page."""
    row = session.get(Setting, "me")
    me = Me.model_validate_json(row.value) if row else Me()
    return me if me.name else me.model_copy(update={"name": name})


def save_me(session: Session, me: Me) -> None:
    row = session.get(Setting, "me") or Setting(key="me")
    row.value = me.model_dump_json()
    session.add(row)
    session.commit()
