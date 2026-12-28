"""Polite page fetcher: robots.txt, per-domain delay, size limit, HTML -> text."""

import re
import threading
import time
import zlib
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import urljoin, urlsplit
from urllib.request import getproxies
from urllib.robotparser import RobotFileParser

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from reachpilot.security import is_open, is_public
from reachpilot.web.site import is_gone, is_shared, is_start, leads_to_the_same

QUICKER = 0.5  # seconds between two visits to the website of a town, a chain or a portal
MOST_LOADED = 6_000_000
MAX_BYTES = 1_500_000  # the link to the imprint is often the last thing on a heavy page


@dataclass
class PageResult:
    url: str
    ok: bool
    text: str = ""
    links: list[tuple[str, str]] = field(default_factory=list)
    reason: str | None = None
    about: str = ""  # what the site says about itself in one line, for search engines
    heading: str = ""  # the title above the text


# What providers put up where nobody has a website, and what a server says that has nothing to show or takes everybody for a robot. Such a page says
# nothing about the business, in up to ten languages.
PARKED = re.compile(
    r"domain (?:name )?(?:is now reserved|has been registered|is parked|is managed by|(?:is|may be) (?:available )?for sale)|buy this domain|"
    r"this domain (?:is|has)|diese domain (?:wurde|ist|steht)|domain wurde (?:soeben )?(?:registriert|freigeschaltet|reserviert)|"
    r"domain (?:kaufen|zu verkaufen)|premium domain|^domain details page|das angebot von\s+\S+\s+wurde eingestellt|"
    r"hier entsteht (?:in k(?:ü|ue)rze )?eine neue (?:website|webseite|(?:web|internet)-?pr(?:ä|ae)senz|homepage)|"
    r"web server'?s default page|default web ?page|apache2? \w+ default page|welcome to nginx|what is plesk|^index of /|"
    r"site is (?:currently not installed|temporarily unavailable)|wartungsmodus ist eingeschaltet|you.re not a (?:ro)?bot|checking your browser|"
    r"(?:seite|internetpr(?:ä|ae)senz) ist (?:zur ?zeit|tempor(?:ä|ae)r) nicht erreichbar",
    re.I | re.M,
)

# Embedded booking tools leave no words in the page text, yet they answer "does it already have online booking?"
BOOKING = {
    "foodbooking": "GloriaFood",
    "opentable": "OpenTable",
    "resmio": "resmio",
    "quandoo": "Quandoo",
    "thefork": "TheFork",
    "gastronovi": "gastronovi",
    "aleno": "aleno",
    "sevenrooms": "SevenRooms",
    "resy.com": "Resy",
    "bookatable": "Bookatable",
    "dish.co": "DISH",
    "dish-digital": "DISH",
    "formitable": "Zenchef",
    "zenchef": "Zenchef",
    "teburio": "Teburio",
    "yovite": "yovite",
    "lunchgate": "Lunchgate",
    "simplybook": "SimplyBook",
    "calendly": "Calendly",
    "treatwell": "Treatwell",
    "shore.com": "Shore",
    "doctolib": "Doctolib",
    "booking.com": "Booking.com",
    "dirs21": "DIRS21",
    "tisch.reservieren": "Tischreservierung",
}


def booking_tools(tree: HTMLParser) -> list[str]:
    urls = [n.attributes.get(a) or "" for sel, a in (("a", "href"), ("iframe", "src"), ("script", "src"), ("form", "action")) for n in tree.css(sel)]
    found = [name for key, name in BOOKING.items() if any(re.search(rf"(^|[/.-]){re.escape(key)}", u.lower()) for u in urls)]
    for form in tree.css("form"):  # the site's own form: a date plus a time or a number of guests
        names = " ".join(f"{n.attributes.get('name') or ''} {n.attributes.get('type') or ''}" for n in form.css("input, select")).lower()
        if re.search(r"dat(e|um)", names) and re.search(r"time|zeit|person|guest|gaest|gäst", names):
            found.append("eigenes Formular")
    return list(dict.fromkeys(found))


def html_to_text(html: str, base_url: str) -> tuple[str, list[tuple[str, str]]]:
    tree = HTMLParser(html)
    links: list[tuple[str, str]] = []
    mails: list[str] = []
    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        if href.lower().startswith("mailto:"):
            mails.append(href[7:].split("?")[0])
        elif href and not href.startswith(("#", "javascript:", "tel:")):
            links.append((urljoin(base_url, href).split("#")[0], a.text(separator="\n", strip=True)))  # a card has a title and a line below it
    tools = booking_tools(tree)
    for node in tree.css("script, style, noscript, svg, template"):
        node.decompose()
    body = tree.body or tree.root
    text = body.text(separator="\n", strip=True) if body else ""
    if len(text) < 200:  # the page is put together by scripts: at least its title says who it is
        title, about = tree.css_first("title"), tree.css_first('meta[name="description"]')
        text = "\n".join(x for x in (title.text(strip=True) if title else "", (about.attributes.get("content") or "") if about else "", text) if x)
    text = "\n".join(line for line in (raw.strip() for raw in text.splitlines()) if line)  # blank lines would eat the length limit
    if mails:
        text += "\n" + "\n".join(f"E-Mail: {m}" for m in mails)
    if tools:
        text = f"Online-Buchung / Online-Reservierung vorhanden über: {', '.join(tools)}\n" + text  # first, so no length limit cuts it
    return text, links


_ABOUT = re.compile(r"<meta\b[^>]*\b(?:name|property)\s*=\s*[\"'](?:og:)?description[\"'][^>]*>", re.I)


def _of_the_place(text: str, links: list[tuple[str, str]], url: str) -> str:
    """The page a portal or a town has for one place also carries the menu for all the others: 'Poolhäuser' there says nothing about this flat."""
    others = {line.strip() for link, label in links if not leads_to_the_same(link, url) for line in label.splitlines()}
    return "\n".join(line for line in text.splitlines() if line not in others)


def _without_signs(line: str) -> str:
    """'Netzwerke ▷ Beratung ✓ Planung ✅ Einbau' is made for search results: in a letter it reads 'Netzwerke. Beratung, Planung, Einbau'."""
    line = re.sub(r"\s*[▷►➤▶➔➜»]+\s*", ". ", line)
    line = re.sub(r"\s*(?:[✓✔✅☑★☆•❤☎✆✉\U0001F5F8\U0001F44D\U0001F4DE]\uFE0F?)+\s*", ", ", line)
    return re.sub(r"([.,:!?])(?:\s*[.,])+", r"\1", line).strip(" ,.") + ("." if line.rstrip().endswith(".") else "")


def _unbroken(line: str) -> str:
    """'seit Ã¼ber 30 Jahren': the letters were saved in the wrong way before they reached us."""
    if not re.search(r"Ã[\x80-\xbf\u0152-\u2122]", line):
        return line
    try:
        return line.encode("cp1252").decode("utf-8")
    except UnicodeError:
        return line


# "Wert ersetzen durch gemeinsame Seitenbeschreibung" stands on the websites of a whole federal state
_NO_ABOUT = re.compile(
    r"(?:das |unser )?(?:impressum|datenschutz)|wert ersetzen|(?:just another|eine weitere|noch eine) wordpress|lorem ipsum|"
    r"(?:meta.?|website |seiten)(?:description|beschreibung)\b",
    re.I,
)


def about_line(html: str) -> str:
    """The description a site gives to search engines: usually the best single sentence about a company."""
    for tag in _ABOUT.findall(html[:200_000]):
        m = re.search(r"\bcontent\s*=\s*(\"([^\"]*)\"|'([^']*)')", tag, re.I)
        line = " ".join(unescape(m[2] or m[3] or "").split()) if m else ""
        if len(line.split()) >= 5 and not _NO_ABOUT.match(line):
            return _without_signs(_unbroken(line)[:300])
    return ""


def heading_of(html: str) -> str:
    """The only big heading of a page. Several of them name the website, not the page."""
    found = re.findall(r"<h1\b[^>]*>(.*?)</h1>", html, re.I | re.S)
    line = " ".join(unescape(re.sub(r"<[^>]+>", " ", found[0])).split()) if len(found) == 1 else ""
    return line[:160]


def start_url(website: str | None) -> str:
    """'www.sole.de' becomes 'https://www.sole.de/'. Of two addresses in one field on the map the first one counts."""
    website = re.split(r"[;\s]+|,(?=http|www)", (website or "").strip())[0]
    if not website:
        return ""
    url = website if "://" in website else f"https://{website}"
    return url if urlsplit(url).path else f"{url}/"


def open_site(website: str, fetcher: "Fetcher") -> PageResult:
    """The page a typed address leads to. Some servers answer with www only, some without encryption only."""
    start = start_url(website.strip())
    parts = urlsplit(start)
    host, rest = parts.hostname or "", parts.path or "/"
    tries = [start, f"http://{host}{rest}"] if host.startswith("www.") else [start, f"https://www.{host}{rest}", f"http://{host}{rest}"]
    pages = (fetcher.get(u) for u in tries) if host else iter(())
    first = next(pages, PageResult(start, ok=False, reason="keine Adresse"))
    return first if first.ok else next((p for p in pages if p.ok), first)


def first_page(website: str | None, fetcher: "Fetcher") -> PageResult:
    """The page the address names. If nobody answers at all, or with the certificate of somebody else, its other spellings are tried."""
    start = start_url(website)
    page = fetcher.get(start)
    if not page.ok and "ConnectError" in (page.reason or ""):
        page = open_site(website or "", fetcher)
    return PageResult(page.url, ok=False, reason="Unter dieser Adresse steht keine Website mehr") if page.ok and is_gone(start, page.url) else page


def readable(r: httpx.Response) -> str:
    """Old websites name their letters only inside the page, or not at all. Read as UTF-8 their umlauts would be lost."""
    if r.charset_encoding:
        return r.text
    named = re.search(rb"""<meta[^>]{0,200}charset=["']?\s*([\w-]+)""", r.content[:5000], re.I)
    for name in ("utf-8", named[1].decode() if named else "cp1252"):  # what is valid UTF-8 is UTF-8, whatever the page claims
        try:
            return r.content.decode("cp1252" if name.lower() in ("iso-8859-1", "latin1") else name)
        except (UnicodeDecodeError, LookupError):
            continue
    return r.text if named and named[1].lower() == b"utf-8" else r.content.decode("cp1252", errors="replace")


class Fetcher:
    keep_s = 1800.0  # a page read a moment ago is not loaded again

    def __init__(
        self,
        client: httpx.Client,
        user_agent: str,
        delay_s: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.monotonic,
        check_address: bool = False,
        lines: list[httpx.Client] | None = None,
    ) -> None:
        """lines: more clients to share the websites among. One alone looks through all its connections for every single page, and with ten
        searches at the same time everybody stands in line there."""
        self.lines = lines or [client]
        self.client, self.user_agent, self.delay_s = client, user_agent, delay_s
        self.sleep, self.now, self.check_address = sleep, now, check_address
        self.check_peer = check_address and not getproxies()  # behind a proxy only the proxy is seen
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self._locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._pages: dict[str, tuple[float, PageResult]] = {}

    def _wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            # a town has 20 libraries and one website, which hardly notices 20 visits
            wait = (min(self.delay_s, QUICKER) if is_shared(host) else self.delay_s) - (self.now() - last)
            if wait > 0:
                self.sleep(wait)
        self._last[host] = self.now()

    def _request(self, url: str, patience: float = 15) -> httpx.Response:
        host = urlsplit(url).hostname or ""
        with self._locks[host]:  # several sites are read at the same time, but never one site twice at once
            for hop in range(6):
                if self.check_address and not is_public(url):
                    raise httpx.UnsupportedProtocol("Adresse im eigenen Netz")
                if hop == 0:  # following a redirect is part of the same visit
                    self._wait(host)
                r = self._load_some(url, patience)
                if not r.has_redirect_location:
                    return r
                url = str(r.next_request.url)  # every hop is checked, a redirect could lead inside
                if urlsplit(url).scheme not in ("http", "https"):
                    raise httpx.UnsupportedProtocol("Weiterleitung auf eine andere Adressart")
            raise httpx.TooManyRedirects("Zu viele Weiterleitungen", request=r.request)

    def _load_some(self, url: str, patience: float) -> httpx.Response:
        """At most MOST_LOADED of a page: a website can send for hours. And the address that has answered counts, not the one asked for before:
        a name can lead to a public address at the first question and to the router at the second."""
        line = self.lines[zlib.crc32((urlsplit(url).hostname or "").encode()) % len(self.lines)]
        with line.stream("GET", url, headers={"User-Agent": self.user_agent}, timeout=patience, follow_redirects=False) as r:
            wire = r.extensions.get("network_stream")
            peer = wire.get_extra_info("server_addr") if wire and self.check_peer else None
            if peer and not is_open(peer[0]):
                raise httpx.UnsupportedProtocol("Adresse im eigenen Netz")
            until, parts, size = time.monotonic() + 3 * patience, [], 0
            for part in r.iter_bytes():
                parts.append(part)
                size += len(part)
                if size > MOST_LOADED or time.monotonic() > until:
                    break
            headers = [(k, v) for k, v in r.headers.raw if k.lower() not in (b"content-encoding", b"content-length", b"transfer-encoding")]
            whole = httpx.Response(r.status_code, headers=headers, content=b"".join(parts)[:MOST_LOADED], request=r.request)
            whole.next_request = r.next_request
            return whole

    def allowed(self, url: str, patience: float = 15) -> bool:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            try:
                r = self._request(base + "/robots.txt", patience)
                if r.status_code == 200:
                    rp = RobotFileParser()
                    rp.parse(r.text.splitlines())
                    self._robots[base] = rp
                else:
                    self._robots[base] = None
            except httpx.HTTPError:
                self._robots[base] = None
            self._last.pop(parts.hostname or "", None)  # asking for the rules is no visit yet: the first page may follow at once
        rp = self._robots[base]
        return True if rp is None else rp.can_fetch(self.user_agent, url)

    def get(self, url: str, patience: float = 15) -> PageResult:
        """patience: seconds to wait for an answer, less for a mere guess."""
        known = self._pages.get(url)
        if known and self.now() - known[0] < self.keep_s:
            return known[1]
        page = self._load(url, patience)
        if page.ok:
            if len(self._pages) > 2000:  # enough for a few searches, not for a whole day
                self._pages.clear()
            self._pages[url] = (self.now(), page)
        return page

    def known(self, website: str | None) -> PageResult | None:
        """The start page, if it was read a moment ago. Asks nobody."""
        found = self._pages.get(start_url(website))
        return found[1] if found and self.now() - found[0] < self.keep_s else None

    def _load(self, url: str, patience: float = 15) -> PageResult:
        if not self.allowed(url, patience):
            return PageResult(url, ok=False, reason="robots.txt verbietet den Abruf")
        try:
            r = self._request(url, patience)
        except httpx.HTTPError as e:
            return PageResult(url, ok=False, reason=f"nicht erreichbar ({type(e).__name__})")
        if r.status_code >= 400:
            return PageResult(url, ok=False, reason=f"HTTP {r.status_code}")
        ctype = r.headers.get("content-type", "text/html")
        if "html" not in ctype and "text" not in ctype:
            return PageResult(url, ok=False, reason=f"kein HTML ({ctype})")
        html = readable(r)[:MAX_BYTES]
        text, links = html_to_text(html, str(r.url))
        if len(text) < 2500 and PARKED.search(text):
            return PageResult(str(r.url), ok=False, reason="Unter dieser Adresse steht gerade keine Website")
        if is_shared(str(r.url)) and not is_start(str(r.url)):
            text = _of_the_place(text, links, str(r.url))
        return PageResult(str(r.url), ok=True, text=text, links=links, about=about_line(html), heading=heading_of(html))
