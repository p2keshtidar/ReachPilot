import os

import pytest
from sqlmodel import Session

from reachpilot.db import init_db
from reachpilot.settings import Settings

os.environ.setdefault("REACHPILOT_ACCOUNTS", "0")  # most tests are about one user; test_users.py and its neighbours switch it on
Settings.model_config["env_file"] = None  # tests must never pick up the real model or mailbox from .env


@pytest.fixture
def settings():
    return Settings(db_url="sqlite://", contact_email="test@example.org", fetch_delay_s=0)


@pytest.fixture
def engine(settings):
    return init_db(settings.db_url)


@pytest.fixture
def session(engine):
    with Session(engine) as s:
        yield s
