"""Accounts: who comes in, who sees what, and what an attacker meets."""

import re
import sqlite3
import threading
import time

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlmodel import Session

from reachpilot import linkedin, watch
from reachpilot.app import create_app
from reachpilot.gate import OPEN, inside
from reachpilot.models import Campaign, Document
from reachpilot.settings import Settings
from reachpilot.turns import Busy, Turns
from reachpilot.users import FEW, IDLE, LONGEST, MANY, Refused, TooOften, Users, main
from tests.test_pipeline import make_services

GOOD, OTHER = "vier-lose-woerter-hier", "ganz-andere-woerter-da"


@pytest.fixture(autouse=True)
def quick_hashes(monkeypatch):
    monkeypatch.setattr("reachpilot.users.COST", 2**4)


@pytest.fixture
def config(tmp_path):
    return Settings(accounts=True, db_url=f"sqlite:///{tmp_path}/own.db", data_dir=str(tmp_path / "files"), fetch_delay_s=0)


@pytest.fixture
def app(config):
    app = create_app(config, services=make_services())
    with TestClient(app):
        yield app


def visitor(app, address="testclient") -> TestClient:
    """A browser of its own. The app is running already."""
    return TestClient(app, client=(address, 5000), headers={"accept": "text/html"}, follow_redirects=False)


def register(app, name: str, password: str = GOOD) -> TestClient:
    c = visitor(app)
    r = c.post("/register", data={"email": f"{name}@example.org", "name": name.title(), "password": password})
    assert r.status_code == 200, r.text
    c.code = re.search(r'id="door-code-text">([A-Z2-7-]+)<', r.text)[1]
    return c


def clock(app):
    users = app.state.spaces.users
    now = [time.time()]
    users.now = lambda: now[0]
    return now


# --- the door ---------------------------------------------------------------------------------------------------------------------------------


def test_nothing_is_open_to_strangers(app):
    """Every route there is, also those written next year."""
    register(app, "anna")
    stranger, seen = visitor(app), 0
    paths = [(m, r.path) for r in _routes(app.routes) for m in (r.methods or ())]
    for method, path in paths:
        if path in OPEN or method in ("HEAD", "OPTIONS"):
            continue
        r = stranger.request(method, re.sub(r"\{\w+(?::\w+)?\}", "1", path))
        assert r.status_code in (401, 303), (method, path, r.status_code)
        assert r.status_code == 401 or r.headers["location"].startswith("/login"), path
        seen += 1
    assert seen > 80
    assert stranger.get("/static/app.css").status_code == 200 and stranger.get("/health").json() == {"status": "ok"}
    for odd in ("/static/../api/backup", "//api/backup", "/login/../documents", "/API/backup", "/login/"):
        assert stranger.get(odd).status_code in (303, 401, 404, 307), odd
    assert not hasattr(app.state, "engine")  # a route that got past the door would find no database


def _routes(routes):
    for r in routes:
        if hasattr(r, "path") and hasattr(r, "methods"):
            yield r
        for inner in (getattr(r, "routes", None), getattr(getattr(r, "original_router", None), "routes", None)):
            if inner:
                yield from _routes(inner)
                break


def test_register_log_out_and_in(app):
    empty = visitor(app)
    assert empty.get("/").headers["location"] == "/register" and "Das ist das erste Konto" in empty.get("/register").text
    c = register(app, "anna")
    page = c.get("/")
    assert page.status_code == 200 and "Anna" in page.text and page.headers["cache-control"] == "private, no-store"
    out = c.post("/logout")
    assert out.headers["location"] == "/login" and "storage" in out.headers["clear-site-data"]
    assert c.get("/today").headers["location"] == "/login?next=/today"
    r = c.post("/login", data={"email": " ANNA@example.org ", "password": GOOD, "next": "/today"})
    assert r.status_code == 303 and r.headers["location"] == "/today"
    assert c.get("/login").headers["location"] == "/"
    assert "Log in" in visitor(app).get("/login?lang=en").text


def test_the_cookie_is_out_of_reach(app):
    c = visitor(app)
    r = c.post("/register", data={"email": "a@example.org", "name": "A", "password": GOOD})
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie and "Secure" not in cookie
    safe = TestClient(app, base_url="https://testserver", follow_redirects=False)
    cookie = safe.post("/login", data={"email": "a@example.org", "password": GOOD}).headers["set-cookie"]
    assert cookie.startswith("__Host-") and "Secure" in cookie


def test_after_the_login_only_pages_of_this_app():
    assert inside("/campaigns/3?a=1") == "/campaigns/3?a=1"
    for bad in ("https://evil.example", "//evil.example", "/\\evil.example", "/a\nb", "javascript:x", "", "/login?next=/login", "/api/backup"):
        assert inside(bad) == "/", bad


# --- one room for everybody -----------------------------------------------------------------------------------------------------------------------


def test_nobody_sees_the_searches_of_somebody_else(app, tmp_path):
    anna, ben = register(app, "anna"), register(app, "ben")
    made = anna.post("/api/campaigns", json={"mode": "sales", "description": "Annas geheime Suche"}).json()["id"]
    assert "geheime" in anna.get(f"/api/campaigns/{made}").text
    assert ben.get(f"/api/campaigns/{made}").status_code == 404
    assert "geheime" not in ben.get("/").text and "geheime" not in ben.get("/today").text
    ben.post("/api/campaigns", json={"mode": "sales", "description": "Ben sucht"})  # gets the same number in another file
    assert ben.request("DELETE", f"/api/campaigns/{made}").status_code == 200
    assert "geheime" in anna.get(f"/api/campaigns/{made}").text
    copy = ben.get("/api/backup").content
    (tmp_path / "copy.db").write_bytes(copy)
    assert b"geheime" not in copy
    assert sqlite3.connect(tmp_path / "copy.db").execute("SELECT count(*) FROM campaign").fetchone() == (0,)


def test_documents_and_the_moving_radar_are_apart(app):
    anna, ben = register(app, "anna"), register(app, "ben")
    for c, text in ((anna, b"Annas Lebenslauf"), (ben, b"Bens Lebenslauf")):
        assert c.post("/documents", files={"file": ("cv.txt", text)}).status_code == 303
    a, b = (app.state.spaces.of(u) for u in app.state.spaces.users.everybody())
    paths = []
    for space in (a, b):
        with Session(space.state.engine) as s:
            paths.append(s.get(Document, 1).path)
    assert paths[0] != paths[1] and [open(p).read() for p in paths] == ["Annas Lebenslauf", "Bens Lebenslauf"]
    a.state.services.live.start(1)
    assert b.state.services.live.get(1) is None
    with pytest.raises(AttributeError):
        a.state.engine = None  # shared things may be set through a room, its own may not


def test_a_file_name_is_never_a_path(app):
    register(app, "anna")
    ben = register(app, "ben")
    for name in ("../app.db", "..\\app.db", "/etc/x.txt", "..", "a\x00b.txt", "x" * 300 + ".txt", "app.db.txt"):
        assert ben.post("/documents", files={"file": (name, b"hallo")}).status_code in (303, 422), name
    room = app.state.spaces.users.folder / app.state.spaces.users.everybody()[1].id
    assert (room / "app.db").read_bytes()[:6] == b"SQLite" and {p.name for p in room.iterdir() if p.is_file()} <= {
        "app.db",
        "app.db-wal",
        "app.db-shm",
    }
    assert ben.get("/documents").status_code == 200


def test_the_first_account_takes_over_what_was_there(config, tmp_path):
    alone = create_app(config.model_copy(update={"accounts": False}), services=make_services())
    with TestClient(alone) as c:
        c.post("/api/campaigns", json={"mode": "sales", "description": "von früher"})
    app = create_app(config, services=make_services())
    with TestClient(app):
        for address, more in (("192.168.1.9", {}), ("127.0.0.1", {"x-forwarded-for": "9.9.9.9"})):
            stranger = visitor(app, address)
            app.state.settings.allow_network = True
            r = stranger.post("/register", data={"email": "x@example.org", "name": "X", "password": GOOD}, headers=more)
            assert r.status_code in (403, 422), address
        assert app.state.spaces.users.many() == 0
        anna, ben = register(app, "anna"), register(app, "ben")
        assert "von früher" in anna.get("/api/campaigns/1").text and ben.get("/api/campaigns/1").status_code == 404
        assert "SMTP" not in ben.get("/settings").text and "Technik" in anna.get("/settings").text and "Technik" not in ben.get("/settings").text


def test_only_the_owner_has_the_mailbox(config):
    services = make_services()
    services.email_channel, services.sender_name = object(), "Olga Betreiber"
    config = config.model_copy(update={"smtp_host": "mail.example", "smtp_password": "geheim"})
    app = create_app(config, services=services)
    with TestClient(app):
        register(app, "anna"), register(app, "ben")
        a, b = app.state.spaces.all()
        assert a.state.services.email_channel is services.email_channel and b.state.services.email_channel is None
        assert (a.state.services.sender_name, b.state.services.sender_name) == ("Olga Betreiber", "Ben")
        assert b.state.settings.smtp_password == "" and b.state.settings.smtp_host == ""


def test_files_are_closed_to_others_on_this_computer(app):
    register(app, "anna"), register(app, "ben")
    folder = app.state.spaces.users.folder
    ben = app.state.spaces.all()[1].state.user
    assert folder.stat().st_mode & 0o777 == 0o700 and (folder / ben.id).stat().st_mode & 0o777 == 0o700
    assert (folder / "accounts.db").stat().st_mode & 0o777 == 0o600 and (folder / ben.id / "app.db").stat().st_mode & 0o777 == 0o600


def test_the_daily_watch_visits_every_room(app, monkeypatch):
    register(app, "anna"), register(app, "ben")
    ran = []
    monkeypatch.setattr(watch, "search_in_turn", lambda session, i, room: ran.append((room.state.user.name, i)))
    for space in app.state.spaces.all():
        with Session(space.state.engine) as s:
            s.add(Campaign(mode="sales", description="x", watch=True, status="ready", last_run="2020-01-01"))
            s.commit()
    assert watch.run_due(app) == 2 and ran == [("Anna", 1), ("Ben", 1)]


# --- attacks ------------------------------------------------------------------------------------------------------------------------------------


def test_nothing_readable_is_stored(app):
    c = register(app, "anna")
    key = next(iter(c.cookies.jar)).value
    files = b"".join(p.read_bytes() for p in app.state.spaces.users.folder.glob("accounts.db*"))
    assert key.encode() not in files and GOOD.encode() not in files and c.code.replace("-", "").encode() not in files and c.code.encode() not in files


def test_guessing_ends_soon(app):
    register(app, "anna")
    now, thief = clock(app), visitor(app, "testclient2")
    tries = [thief.post("/login", data={"email": "anna@example.org", "password": f"falsch-{i}-falsch"}) for i in range(FEW + 1)]
    assert [r.status_code for r in tries] == [422] * FEW + [429]
    assert thief.post("/login", data={"email": "anna@example.org", "password": GOOD}).status_code == 429  # also with the right one
    assert visitor(app).post("/login", data={"email": "anna@example.org", "password": GOOD}).status_code == 303  # anna comes from elsewhere
    now[0] += 16 * 60
    assert thief.post("/login", data={"email": "anna@example.org", "password": GOOD}).status_code == 303


def test_guessing_over_many_names_and_many_computers(tmp_path):
    users = Users(tmp_path)
    users.register("anna@example.org", "Anna", GOOD)
    for i in range(MANY["from"]):
        with pytest.raises(Refused):
            users.login(f"u{i}@example.org", "x", "9.9.9.9")
    with pytest.raises(TooOften):
        users.login("noch-jemand@example.org", "x", "9.9.9.9")
    for i in range(MANY["mail"]):
        with pytest.raises(Refused):
            users.login("anna@example.org", "x", f"8.8.8.{i}")
    with pytest.raises(TooOften):
        users.login("anna@example.org", GOOD, "7.7.7.7")


def test_the_answer_does_not_tell_who_has_an_account(app, monkeypatch):
    register(app, "anna")
    c, hashes = visitor(app), []
    real = hashes.append
    from reachpilot import users

    work = users._scrypt
    monkeypatch.setattr(users, "_scrypt", lambda *a: (real(1), work(*a))[1])
    a = c.post("/login", data={"email": "anna@example.org", "password": "falsch-falsch"})
    b = c.post("/login", data={"email": "nora@example.org", "password": "falsch-falsch"})
    assert len(hashes) == 2 and a.status_code == b.status_code and a.text.replace("anna", "") == b.text.replace("nora", "")


@pytest.mark.parametrize("password", ["kurz", "passwort123", "aaaaaaaaaaaaa", "1234567890", "anna.muster1!", "annamuster2024", "x" * 201])
def test_weak_passwords_are_refused(tmp_path, password):
    with pytest.raises(Refused):
        Users(tmp_path).register("anna.muster@example.org", "Anna Muster", password)


@pytest.mark.parametrize("email", ["", "anna", "anna@", "@x.org", "a b@x.org", "a@x", "<script>@x.org", "a@x.org\nbcc:b@x.org", "a" * 200 + "@x.org"])
def test_odd_addresses_are_refused(tmp_path, email):
    with pytest.raises(Refused):
        Users(tmp_path).register(email, "Anna", GOOD)


def test_a_name_is_only_text(app):
    c = visitor(app)
    c.post("/register", data={"email": "a@example.org", "name": "<script>alert(1)</script>", "password": GOOD})
    assert "<script>alert" not in c.get("/account").text and "&lt;script&gt;" in c.get("/account").text


def test_other_websites_cannot_log_anybody_in_or_out(app):
    c = register(app, "anna")
    for path in ("/login", "/logout", "/account/delete", "/register"):
        assert c.post(path, headers={"origin": "https://evil.example"}).status_code == 403, path
    assert c.get("/account").status_code == 200
    chunks = c.post("/api/campaigns", content=iter([b"{}"]))
    assert chunks.status_code == 411


def test_a_session_ends(app):
    now = clock(app)
    c = register(app, "anna")
    now[0] += IDLE - 60
    assert c.get("/account").status_code == 200  # used once more: the time starts again
    now[0] += IDLE - 60
    assert c.get("/account").status_code == 200
    now[0] += IDLE + 60
    assert c.get("/account").status_code == 303
    c.post("/login", data={"email": "anna@example.org", "password": GOOD})
    for _ in range(LONGEST // (IDLE - 60)):
        now[0] += IDLE - 60
        c.get("/account")
    now[0] += IDLE - 60
    assert c.get("/account").status_code == 303  # in use all the time, and still over after two months


def test_a_planted_or_old_key_is_worth_nothing(app):
    c = register(app, "anna")
    cookie = next(iter(c.cookies.jar))
    name, old = cookie.name, cookie.value
    c.post("/login", data={"email": "anna@example.org", "password": GOOD})
    assert next(iter(c.cookies.jar)).value != old
    thief = visitor(app)
    thief.cookies.set(name, old)
    assert thief.get("/account").status_code == 303
    thief.cookies.set(name, "' OR 1=1 --")
    assert thief.get("/account").status_code == 303


# --- the own account ----------------------------------------------------------------------------------------------------------------------------


def test_a_new_password_ends_all_other_sessions(app):
    c, other = register(app, "anna"), visitor(app)
    other.post("/login", data={"email": "anna@example.org", "password": GOOD})
    assert "(2)" in c.get("/account").text
    assert c.post("/account/password", data={"old": "falsch", "password": OTHER}).status_code == 422
    r = c.post("/account/password", data={"old": GOOD, "password": OTHER})
    assert "geändert" in r.text and c.get("/account").status_code == 200 and other.get("/account").status_code == 303
    assert other.post("/login", data={"email": "anna@example.org", "password": GOOD}).status_code == 422
    c.post("/account/everywhere")
    assert c.get("/account").status_code == 303


def test_the_recovery_code_works_once(app):
    c = register(app, "anna")
    new = visitor(app)
    send = {"email": "anna@example.org", "code": c.code.lower().replace("-", " "), "password": OTHER}
    assert new.post("/recover", data=send | {"code": "AAAA-BBBB"}).status_code == 422
    assert new.post("/recover", data=send | {"password": "kurz"}).status_code == 422
    assert new.post("/recover", data=send).status_code == 200 and new.get("/account").status_code == 200
    assert c.get("/account").status_code == 303
    assert visitor(app).post("/recover", data=send).status_code == 422
    assert "door-code-text" in new.post("/account/code", data={"old": OTHER}).text


def test_a_deleted_account_leaves_nothing(app):
    anna, ben = register(app, "anna"), register(app, "ben")
    ben.post("/documents", files={"file": ("cv.txt", b"Bens Lebenslauf")})
    user = app.state.spaces.users.everybody()[1]
    assert ben.post("/account/delete", data={"old": "falsch"}).status_code == 422
    assert ben.post("/account/delete", data={"old": GOOD}).headers["location"] == "/login"
    assert not (app.state.spaces.users.folder / user.id).exists() and app.state.spaces.of(user) is None
    assert ben.get("/").status_code == 303
    assert anna.post("/account/delete", data={"old": GOOD}).status_code == 422 and anna.get("/").status_code == 200


def test_closed_registration_and_the_command_line(app, config, monkeypatch, capsys):
    register(app, "anna")
    app.state.settings.register_open = False
    assert visitor(app).post("/register", data={"email": "b@example.org", "name": "B", "password": GOOD}).status_code == 422
    monkeypatch.setattr("reachpilot.settings.get_settings", lambda: config)
    monkeypatch.setattr("getpass.getpass", lambda *_: GOOD)
    assert main(["add", "ben@example.org", "Ben", "Muster"]) == 0 and main(["reset", "anna@example.org"]) == 0 and main(["x"]) == 1
    code = re.findall(r"[A-Z2-7]{4}(?:-[A-Z2-7]{4}){5}", capsys.readouterr().out)[-1]
    assert visitor(app).post("/recover", data={"email": "anna@example.org", "code": code, "password": OTHER}).status_code == 200


# --- LinkedIn -----------------------------------------------------------------------------------------------------------------------------------


@respx.mock
def test_linkedin_is_connected_the_official_way(app):
    anna, ben = register(app, "anna"), register(app, "ben")
    assert "/connect/linkedin" not in ben.get("/settings").text
    for space in app.state.spaces.all():
        space.state.settings.linkedin_client_id, space.state.settings.linkedin_client_secret = "id", "geheim"
    assert "/connect/linkedin" in ben.get("/settings").text
    to = httpx.URL(ben.get("/connect/linkedin").headers["location"])
    assert to.host == "www.linkedin.com" and to.params["scope"] == "openid profile" and to.params["redirect_uri"].endswith("/connect/linkedin/back")
    token = respx.post(linkedin.KEY).mock(return_value=httpx.Response(200, json={"access_token": "schluessel"}))
    respx.get(linkedin.WHO).mock(return_value=httpx.Response(200, json={"name": "Ben Muster", "sub": "x"}))
    back = f"/connect/linkedin/back?code=c&state={to.params['state']}"
    assert "no-linkedin" in anna.get(back).headers["location"] and not token.called  # an answer for ben, brought by anna
    assert "saved=linkedin" in ben.get(back).headers["location"] and "Ben Muster" in ben.get("/settings").text
    assert "no-linkedin" in ben.get(back).headers["location"]  # only once
    files = b"".join(p.read_bytes() for p in app.state.spaces.users.folder.rglob("*") if p.is_file())
    assert b"schluessel" not in files
    ben.post("/connect/linkedin/off")
    assert "Ben Muster" not in ben.get("/settings").text


# --- many at once ---------------------------------------------------------------------------------------------------------------------------------


def test_whoever_has_nothing_running_comes_first():
    turns, order, go = Turns(places=1, waiting=3), [], threading.Event()

    def search(who, name):
        with turns.turn(who):
            order.append(name)
            go.wait(5)

    threads = []
    for who, name in (("a", "a1"), ("a", "a2"), ("a", "a3"), ("b", "b1")):
        threads.append(threading.Thread(target=search, args=(who, name)))
        threads[-1].start()
        time.sleep(0.05)
    assert order == ["a1"]
    go.set()
    for t in threads:
        t.join(5)
    assert order[0] == "a1" and order.index("b1") < order.index("a3")


def test_one_user_cannot_fill_the_queue():
    turns, go, told = Turns(places=1, waiting=2), threading.Event(), []

    def search():
        with turns.turn("a", told.append):
            go.wait(5)

    threads = [threading.Thread(target=search) for _ in range(3)]
    for t in threads:
        t.start()
        time.sleep(0.05)
    with pytest.raises(Busy):
        with turns.turn("a"):
            pass
    go.set()
    for t in threads:
        t.join(5)
    assert told == [1, 2]
    with pytest.raises(ZeroDivisionError):
        with turns.turn("a"):
            raise ZeroDivisionError
    with turns.turn("a"):  # a failed search gives its place back
        pass
