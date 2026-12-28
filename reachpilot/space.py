"""A room for every user: a database file, a folder for documents and services of their own.

No table and no query knows about users. The rest of the app asks the app for its database, and after the door (see gate.py) "the app" is the room of
whoever is logged in. A forgotten condition in a query can therefore show nobody the data of somebody else: they lie in another file."""

import dataclasses
import logging
import os
import shutil
import threading
from pathlib import Path

from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from reachpilot.db import init_db
from reachpilot.live import Boards
from reachpilot.models import Campaign
from reachpilot.settings import Settings
from reachpilot.users import User, Users

log = logging.getLogger(__name__)


def accounts_folder(settings: Settings) -> Path:
    return Path(settings.data_dir) / "accounts"


def tidy_up(engine: Engine) -> None:
    """A restart has interrupted these runs."""
    with Session(engine) as session:
        for camp in session.exec(select(Campaign).where(Campaign.status.in_(("running", "drafting")))):
            camp.status, camp.progress = "failed", (camp.progress + "\nUnterbrochen (Neustart). Bitte erneut starten.").strip()
            session.add(camp)
        session.commit()


class _State:
    """What belongs to the user, and behind it what all users share: models, maps, pages read a moment ago."""

    def __init__(self, shared, **own) -> None:
        self.__dict__.update(own, _shared=shared, _own=frozenset(own))

    def __getattr__(self, name: str):
        return getattr(self.__dict__["_shared"], name)

    def __setattr__(self, name: str, value) -> None:
        if name in self._own:
            raise AttributeError(f"{name} belongs to this user")
        setattr(self._shared, name, value)


class Space:
    """Looks like the app to everything behind the door."""

    def __init__(self, app, user: User, engine: Engine, settings: Settings) -> None:
        shared = app.state.services
        mailbox = shared.email_channel if user.owner else None  # the one in .env belongs to whoever runs the app
        own = dataclasses.replace(
            shared, live=Boards(), sender_name=(shared.sender_name if user.owner else "") or user.name, email_channel=mailbox, attachments=[]
        )
        self.state = _State(app.state, engine=engine, settings=settings, services=own, user=user, who=user.id)
        self._app = app

    def __getattr__(self, name: str):
        return getattr(self.__dict__["_app"], name)


class Spaces:
    def __init__(self, app, users: Users) -> None:
        self.app, self.users = app, users
        self._open: dict[str, Space] = {}
        self._lock = threading.Lock()
        self._doors: dict[str, threading.Lock] = {}  # one user moving in does not hold up the others

    def _folder(self, user: User) -> Path:
        return self.users.folder / user.id  # a random number, never something a user has typed

    def _door(self, user: User) -> threading.Lock:
        with self._lock:
            return self._doors.setdefault(user.id, threading.Lock())

    def open_now(self, user: User) -> Space | None:
        return self._open.get(user.id)

    def of(self, user: User) -> Space | None:
        """None for an account that was deleted a moment ago."""
        with self._door(user):
            if user.id not in self._open:
                if not self.users.exists(user):
                    return None
                self._open[user.id] = self._enter(user)
            return self._open[user.id]

    def _enter(self, user: User) -> Space:
        settings = self.app.state.settings
        if not user.owner:
            folder = self._folder(user)
            (folder / "files").mkdir(parents=True, exist_ok=True)
            os.chmod(folder, 0o700)
            hidden = {"smtp_host": "", "smtp_user": "", "smtp_password": "", "smtp_sender": "", "sender_name": ""}
            settings = settings.model_copy(update=hidden | {"db_url": f"sqlite:///{folder / 'app.db'}", "data_dir": str(folder / "files")})
        engine = init_db(settings.db_url)
        if (file := engine.url.database) and file != ":memory:" and engine.dialect.name == "sqlite":
            os.chmod(file, 0o600)
        tidy_up(engine)
        return Space(self.app, user, engine, settings)

    def all(self) -> list[Space]:
        return [space for u in self.users.everybody() if (space := self.of(u))]

    def erase(self, user: User) -> None:
        """The account and everything in its room."""
        if user.owner:
            raise PermissionError("the owner's database is the one from .env")
        with self._door(user):
            self.users.remove(user)
            if space := self._open.pop(user.id, None):
                space.state.engine.dispose()
            shutil.rmtree(self._folder(user), ignore_errors=True)
        if self._folder(user).exists():
            log.error("could not delete the folder of a removed account")

    def close(self) -> None:
        for space in self._open.values():
            space.state.engine.dispose()
        self.users.close()
