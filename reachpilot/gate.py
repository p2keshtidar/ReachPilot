"""The door. Whoever is logged in goes on into a room of their own (space.py), everybody else sees the pages for logging in and nothing more.

It stands in front of all routes, so a new route is closed without anybody thinking of it, and without a room there is no database to ask."""

import hashlib
from urllib.parse import quote, urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection, Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from reachpilot.space import Space, Spaces
from reachpilot.users import LONGEST, User

OPEN = {"/login", "/register", "/recover", "/health"}  # and /static/


def cookie_name(request: HTTPConnection) -> str:
    """Browsers share cookies between all ports of a computer: the copy for customers must not log out the private one."""
    tail = hashlib.sha256(str(request.app.state.spaces.users.folder.resolve()).encode()).hexdigest()[:8]
    return f"{'__Host-' if request.url.scheme == 'https' else ''}reachpilot-{tail}"


def let_in(request: Request, response: Response, user: User) -> None:
    """A new key at every login, so that a key somebody has planted before is worth nothing."""
    users, name = request.app.state.spaces.users, cookie_name(request)
    users.end(request.cookies.get(name, ""))
    key = users.begin(user, request.headers.get("user-agent", ""))
    response.set_cookie(name, key, max_age=LONGEST, path="/", httponly=True, samesite="lax", secure=request.url.scheme == "https")


def let_out(request: Request, response: Response) -> None:
    name = cookie_name(request)
    request.app.state.spaces.users.end(request.cookies.get(name, ""))
    response.delete_cookie(name, path="/", httponly=True, samesite="lax", secure=request.url.scheme == "https")
    response.headers["Clear-Site-Data"] = '"cache", "storage"'  # the next person at this computer


def inside(target: str) -> str:
    """Only addresses in this app: a link must not lead from the login to somebody else's page."""
    parts = urlsplit(target)
    fine = target.startswith("/") and not target.startswith("//") and "\\" not in target and target.isprintable() and not parts.netloc
    return target if fine and parts.path not in OPEN and not parts.path.startswith("/api") else "/"


class Gate:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return None  # there are no other kinds here
        request = Request(scope)
        path = scope["path"]
        space = None if path.startswith("/static/") or path == "/health" else await self._room(request)
        if space is None and path not in OPEN and not path.startswith("/static/"):
            return await self._refuse(request)(scope, receive, send)
        if space is not None:
            scope["app"] = space

        async def private(message) -> None:
            if message["type"] == "http.response.start" and not path.startswith("/static/"):
                names = {k.lower() for k, _ in message["headers"]}
                if b"cache-control" not in names:
                    message = message | {"headers": [*message["headers"], (b"cache-control", b"private, no-store")]}
            await send(message)

        await self.app(scope, receive, private)

    async def _room(self, request: Request) -> Space | None:
        spaces: Spaces = request.app.state.spaces
        user = spaces.users.who(request.cookies.get(cookie_name(request), ""))
        if user is None:
            return None
        return spaces.open_now(user) or await run_in_threadpool(spaces.of, user)

    def _refuse(self, request: Request) -> Response:
        if not request.url.path.startswith("/api") and "text/html" in request.headers.get("accept", ""):
            target = request.url.path + (f"?{request.url.query}" if request.url.query else "") if request.method == "GET" else "/"
            first = request.app.state.spaces.users.many() == 0
            return RedirectResponse("/register" if first else f"/login?next={quote(target)}" if target != "/" else "/login", 303)
        return JSONResponse({"detail": "Bitte logge dich ein."}, 401)
