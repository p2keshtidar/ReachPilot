"""Connecting a LinkedIn account the official way, "Sign In with LinkedIn using OpenID Connect" (learn.microsoft.com/linkedin).

LinkedIn asks its member and tells the app one thing: who this is. Searching people or reading contacts is not part of what it opens to everybody, and
its user agreement forbids doing it in the member's name with a password, a cookie or a robot. So the key LinkedIn hands out is used once and thrown
away, only the name is kept, and searches open on linkedin.com in the browser where the user is logged in anyway."""

import hmac
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx
from sqlmodel import Session

from reachpilot.accounts import load_mine, save_mine
from reachpilot.models import Setting
from reachpilot.settings import Settings

ASK, KEY, WHO = (
    "https://www.linkedin.com/oauth/v2/authorization",
    "https://www.linkedin.com/oauth/v2/accessToken",
    "https://api.linkedin.com/v2/userinfo",
)
PATIENCE = 600
_asked: dict[str, tuple[str, float]] = {}  # per user the last question: nobody can hand in an answer that was meant for somebody else
_lock = threading.Lock()


class NotConnected(RuntimeError):
    pass


def possible(s: Settings) -> bool:
    return bool(s.linkedin_client_id and s.linkedin_client_secret)


def ask(s: Settings, who: str, back: str) -> str:
    state, now = secrets.token_urlsafe(24), time.monotonic()
    with _lock:
        for old in [k for k, (_, until) in _asked.items() if until < now]:
            del _asked[old]
        _asked[who] = (state, now + PATIENCE)
    query = {"response_type": "code", "client_id": s.linkedin_client_id, "redirect_uri": back, "state": state, "scope": "openid profile"}
    return f"{ASK}?{urlencode(query)}"


def answer(s: Settings, who: str, code: str, state: str, back: str) -> str:
    """The name of the member."""
    with _lock:
        right, until = _asked.pop(who, ("", 0.0))
    if not right or time.monotonic() > until or not hmac.compare_digest(right.encode(), state.encode()):
        raise NotConnected("an answer nobody asked for")
    if not code:
        raise NotConnected("the member said no")
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": back}
    form |= {"client_id": s.linkedin_client_id, "client_secret": s.linkedin_client_secret}
    try:
        key = httpx.post(KEY, data=form, timeout=15).raise_for_status().json()["access_token"]
        name = httpx.get(WHO, headers={"Authorization": f"Bearer {key}"}, timeout=15).raise_for_status().json()["name"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        raise NotConnected(type(e).__name__) from e  # never the text of the error: it can hold the code
    return " ".join(str(name).split())[:120]


def keep(session: Session, name: str) -> None:
    row = session.get(Setting, "linkedin") or Setting(key="linkedin")
    row.value = name
    session.add(row)
    session.commit()
    save_mine(session, [*load_mine(session), "linkedin.com"])


def connected(session: Session) -> str:
    row = session.get(Setting, "linkedin")
    return row.value if row else ""


def forget(session: Session) -> None:
    if row := session.get(Setting, "linkedin"):
        session.delete(row)
        session.commit()
