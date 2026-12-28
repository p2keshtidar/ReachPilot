"""These checks keep other websites and other computers out, before anybody is asked for a password (see gate.py)."""

import ipaddress
import socket
from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

MAX_BODY = 15 * 1024 * 1024
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}


class LocalOnly(BaseHTTPMiddleware):
    """A page open in another tab can send requests to localhost. It must not start searches, send mails or read results. Other computers
    get no answer at all, even if the server listens on every network interface: a Host header is easily forged, a sender address is not."""

    def __init__(self, app, hosts: set[str], network: bool = False) -> None:
        super().__init__(app)
        self.hosts, self.network = hosts, network

    async def dispatch(self, request: Request, call_next) -> Response:
        if not self.network and request.client and not from_here(request.client.host):
            return PlainTextResponse("ReachPilot antwortet nur auf diesem Computer.", 403)
        host = request.headers.get("host", "")
        name = urlsplit(f"//{host}").hostname or ""
        if name not in self.hosts:  # also stops DNS rebinding
            return PlainTextResponse("Unbekannter Host. Erlaubte Namen stehen in REACHPILOT_ALLOWED_HOSTS.", 400)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin") or request.headers.get("referer")
            if (origin and urlsplit(origin).netloc != host) or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
                return PlainTextResponse("Anfrage von einer fremden Seite abgelehnt.", 403)
            if "transfer-encoding" in request.headers:  # no browser does that, and its size would be known too late
                return PlainTextResponse("Bitte mit Content-Length senden.", 411)
            size = request.headers.get("content-length", "0")
            if size.isdigit() and int(size) > MAX_BODY:
                return PlainTextResponse("Die Datei ist zu groß (höchstens 15 MB).", 413)
        response = await call_next(request)
        for key, value in HEADERS.items():
            response.headers.setdefault(key, value)
        response.headers.setdefault("Cache-Control", "no-cache")  # after an update the browser must not keep the old scripts
        return response


def from_here(client: str) -> bool:
    """Whether a request comes from this computer. What is no address at all comes from a test or a local socket."""
    try:
        address = ipaddress.ip_address(client.split("%")[0])
    except ValueError:
        return True
    return address.is_loopback or bool(getattr(address, "ipv4_mapped", None) and address.ipv4_mapped.is_loopback)


def is_public(url: str) -> bool:
    """False for addresses inside the user's own network: a website from a list must not lead the crawler to the router."""
    host = urlsplit(url).hostname or ""
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return True  # unknown names fail later with a normal error
    return all(is_open(ip) for ip in found)


def is_open(ip: str) -> bool:
    address = ipaddress.ip_address(ip.split("%")[0])
    address = getattr(address, "ipv4_mapped", None) or address
    return address.is_global and not address.is_multicast
