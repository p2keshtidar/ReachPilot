"""Pages for registering, logging in, a forgotten password and the own account."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlmodel import Session

from reachpilot import linkedin
from reachpilot.db import get_session
from reachpilot.gate import inside, let_in, let_out
from reachpilot.security import from_here
from reachpilot.ui import render
from reachpilot.users import Refused, TooOften, User, Users

router = APIRouter()
log = logging.getLogger(__name__)
Short, Secret = Annotated[str, Form(max_length=200)], Annotated[str, Form(max_length=300)]


def _users(request: Request) -> Users:
    return request.app.state.spaces.users


def _sender(request: Request) -> str:
    return request.client.host if request.client else ""


def _here(request: Request) -> User | None:
    return getattr(request.app.state, "user", None)


def _may_register(request: Request) -> tuple[bool, bool]:
    """Whether the page is open, and whether this will be the first account. That one gets the searches made before there were accounts, so it can
    only be made at this computer, and not through a proxy, behind which everybody seems to sit here."""
    first = _users(request).many() == 0
    passed_on = any(h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip"))
    here = from_here(_sender(request)) and not passed_on
    return (here if first else request.app.state.settings.register_open), first


def _door(request: Request, kind: str, error: Refused | None = None, **more) -> HTMLResponse:
    status = 200 if error is None else 429 if isinstance(error, TooOften) else 422
    may, first = _may_register(request)
    return render(request, "door.html", status, page=kind, kind=kind, may=may, first=first, error=str(error or ""), **more)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/") -> Response:
    return RedirectResponse(inside(next), 303) if _here(request) else _door(request, "login", next=inside(next))


@router.post("/login", response_class=HTMLResponse)
def login(request: Request, email: Short = "", password: Secret = "", next: str = Form("/", max_length=2000)) -> Response:
    try:
        user = _users(request).login(email, password, _sender(request))
    except Refused as e:
        return _door(request, "login", e, email=email, next=inside(next))
    response = RedirectResponse(inside(next), 303)
    let_in(request, response, user)
    return response


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request) -> Response:
    return RedirectResponse("/", 303) if _here(request) else _door(request, "register")


@router.post("/register", response_class=HTMLResponse)
def register(request: Request, email: Short = "", name: Short = "", password: Secret = "") -> Response:
    may, _ = _may_register(request)
    try:
        if not may:
            raise Refused("Hier lassen sich gerade keine neuen Konten anlegen.")
        user, code = _users(request).register(email, name, password, _sender(request))
    except Refused as e:
        return _door(request, "register", e, email=email, person=name)
    response = render(request, "door.html", page="code", kind="code", code=code, user=user)
    let_in(request, response, user)
    return response


@router.get("/recover", response_class=HTMLResponse)
def recover_page(request: Request) -> Response:
    return _door(request, "recover")


@router.post("/recover", response_class=HTMLResponse)
def recover(request: Request, email: Short = "", code: Short = "", password: Secret = "") -> Response:
    try:
        user, new = _users(request).recover(email, code, password, _sender(request))
    except Refused as e:
        return _door(request, "recover", e, email=email)
    response = render(request, "door.html", page="code", kind="code", code=new, user=user)
    let_in(request, response, user)
    return response


@router.post("/logout")
def logout(request: Request) -> Response:
    response = RedirectResponse("/login", 303)
    let_out(request, response)
    return response


# --- the own account --------------------------------------------------------------------------------------------------------------------------


def _account(request: Request, error: Refused | None = None, at: str = "", said: str = "", code: str = "") -> HTMLResponse:
    status = 200 if error is None else 429 if isinstance(error, TooOften) else 422
    many = _users(request).sessions(_here(request))
    return render(request, "account.html", status, page="account", error=str(error or ""), at=at, said=said, code=code, sessions=many)


@router.get("/account", response_class=HTMLResponse)
def account(request: Request) -> Response:
    return _account(request)


@router.post("/account/password", response_class=HTMLResponse)
def change_password(request: Request, old: Secret = "", password: Secret = "") -> Response:
    users, user = _users(request), _here(request)
    try:
        users.confirm(user, old, _sender(request))
        users.set_password(user, password)
    except Refused as e:
        return _account(request, e, "password")
    response = _account(request, at="password", said="account_password_done")
    let_in(request, response, user)
    return response


@router.post("/account/code", response_class=HTMLResponse)
def another_code(request: Request, old: Secret = "") -> Response:
    try:
        _users(request).confirm(_here(request), old, _sender(request))
    except Refused as e:
        return _account(request, e, "code")
    return _account(request, at="code", code=_users(request).fresh_code(_here(request)))


@router.post("/account/everywhere")
def out_everywhere(request: Request) -> Response:
    _users(request).end_all(_here(request))
    return logout(request)


@router.post("/account/delete", response_class=HTMLResponse)
def delete_account(request: Request, old: Secret = "") -> Response:
    user = _here(request)
    try:
        if user.owner:
            raise Refused("Das erste Konto gehört zur Datenbank dieses Computers und lässt sich hier nicht löschen.")
        _users(request).confirm(user, old, _sender(request))
    except Refused as e:
        return _account(request, e, "delete")
    request.app.state.spaces.erase(user)
    return logout(request)


# --- LinkedIn, the official way ---------------------------------------------------------------------------------------------------------------


@router.get("/connect/linkedin")
def to_linkedin(request: Request) -> Response:
    s = request.app.state.settings
    if not linkedin.possible(s):
        return RedirectResponse("/settings#sites", 303)
    return RedirectResponse(linkedin.ask(s, _here(request).id, str(request.url_for("from_linkedin"))), 303)


@router.get("/connect/linkedin/back", name="from_linkedin")
def from_linkedin(request: Request, code: str = "", state: str = "", session: Session = Depends(get_session)) -> Response:
    s = request.app.state.settings
    try:
        name = linkedin.answer(s, _here(request).id, code, state, str(request.url_for("from_linkedin")))
    except linkedin.NotConnected as e:
        log.info("LinkedIn not connected: %s", e)
        return RedirectResponse("/settings?saved=no-linkedin#sites", 303)
    linkedin.keep(session, name)
    return RedirectResponse("/settings?saved=linkedin#sites", 303)


@router.post("/connect/linkedin/off")
def forget_linkedin(session: Session = Depends(get_session)) -> Response:
    linkedin.forget(session)
    return RedirectResponse("/settings#sites", 303)
