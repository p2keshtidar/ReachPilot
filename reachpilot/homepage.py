"""The website of an employer the job board knows by name only.

Likely addresses come from the posting itself or are built from the name. A guess counts only if the site proves it: the name of the company
has to stand on its start page or in its imprint, together with its town. No search engine is asked."""

import re
import socket
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import urlsplit

from reachpilot.embed import fold
from reachpilot.security import is_public
from reachpilot.web.fetcher import Fetcher, PageResult
from reachpilot.web.site import SHARED_DOMAINS, registrable_domain

_FORM = r"(?:g?gmbh|mbh|ag|kgaa|kg|ohg|ug|se|eg|gbr|e\.? ?k\.?|e\.? ?v\.?|ltd|inc|b\.?v|kdoer|aoer|gesellschaft mit beschraenkter haftung)"
_LEGAL = re.compile(rf"\b{_FORM}(?: ?& ?co\.? ?{_FORM})?(?=[\s,.)]|$)")
_TAIL = re.compile(r"\s+(?:-|–|\||c/o|niederlassung|zweigniederlassung|nl|standort|hauptverwaltung|ad)\s+.*$")
_GENERIC = set(
    """deutsche deutschland german germany gesellschaft institut verwaltung gruppe group holding service services dienstleistungen berliner
    praxis hotel restaurant autohaus klinik stadt landkreis verein stiftung universitaet hochschule international technologies technology
    technologie solutions systems systeme consulting beratung software digital engineering medical energy bau immobilien personal die das der
    the und fuer von mit dr prof ing dipl neue erste zentrum haus team partner management global europe stadtwerke ingenieurbuero""".split()
)
PORTALS = SHARED_DOMAINS | set(
    """get-in-it.de get-in-engineering.de jobware.de jobvector.de finest-jobs.com jobs4us.de interamt.de stellenanzeigen.de monster.de yourfirm.de
    kununu.com youtube.com youtu.be twitter.com x.com tiktok.com whatsapp.com wa.me bit.ly gmail.com gmx.de gmx.net web.de t-online.de
    outlook.com outlook.de hotmail.com icloud.com empfehlungsbund.de jobexport.de onapply.de gute-jobs.de hokify.de hokify.com onlyfy.jobs
    rexx-systems.com concludis.de b-ite.com jobbase.io heyjobs.co campusjaeger.de workwise.io googlemail.com freenet.de apple.com microsoft.com
    adobe.com wikipedia.org openstreetmap.org europa.eu bund.de""".split()
)
_URL = re.compile(r"(?:https?://|www\.)([\w-]+(?:\.[\w-]+)+)", re.I)
_MAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
IMPRINT = re.compile(r"impressum|imprint|legal.?(?:notice|information)|site.?notice|anbieterkennzeichnung|rechtliche.?hinweise", re.I)
MOST = 8  # sites opened for one company
PATIENCE = 4.0  # seconds a guess may take to answer


def plain(text: str) -> str:
    """'Flinke-Kurbel GmbH' and 'FLINKE KURBEL  GmbH' are the same, 'A.B.C.D.' and 'ABCD' too."""
    low = re.sub(r"\b(?:[a-z]\.){2,}[a-z]?\b", lambda m: m[0].replace(".", ""), f"{fold(text)} ")
    return " ".join(re.findall(r"[a-z0-9&]+", low))


def split_name(name: str) -> tuple[str, str]:
    """('nordlicht', 'gmbh') for 'Nordlicht GmbH Unternehmenszentrale': what follows the legal form is a department."""
    low = _TAIL.sub("", " ".join(fold(name).split()))
    m = _LEGAL.search(low)
    return (plain(low[: m.start()]), plain(m.group(0))) if m and m.start() > 1 else (plain(low), "")


def _words(core: str, town: str) -> list[str]:
    here = set(plain(town).split())
    words = [w for w in core.replace("&", " ").split() if w not in {"und", "and", "der", "die", "das", "fuer", "the", "of"}]
    away = [w for w in words if w not in here]
    return away if set(away) - _GENERIC else words  # "Stadtwerke Fulda" is nothing without its town


def guesses(name: str, town: str = "") -> list[str]:
    """'Flinke Kurbel GmbH' gives flinkekurbel.de, flinke-kurbel.de, flinke-kurbel.com and so on, the likely ones first."""
    named = re.search(r"[\w-]+\.(?:de|com|net|org|io|ai|eu)\b", fold(name))  # "musterversand.de AG"
    words = _words(split_name(name)[0], town)
    full, part = ["".join(words[:4]), "-".join(words[:4])], []
    if len(words) > 2:
        part += ["-".join(words[:2]), "".join(words[:2])]
    if len(words) > 1 and len(words[0]) >= 3 and words[0] not in _GENERIC:
        (full if words[1] in _GENERIC else part).insert(0, words[0])
        part += [f"{words[0]}-{words[-1]}", f"{words[0]}{words[-1]}", f"{words[0]}-gmbh", f"{words[0]}-bau"]
        if len(words) == 2 and len(words[1]) >= 4 and words[1] not in _GENERIC:  # "Kunibert Beispiel": the family name alone
            part += [words[1], f"{words[1]}-gmbh"]
    if len(words) == 2:
        part.append(f"{words[1]}-{words[0]}")
        if words[0] == "ingenieurbuero":
            part.insert(0, f"ib-{words[1]}")
    if split_name(name)[1] and len(words) <= 2:
        part += [f"{full[0]}-gmbh", f"{full[0]}gmbh"]
    if len(words) == 1 and plain(town):
        part.append(f"{words[0]}-{plain(town).split()[0]}")
    ways = [(full, ("de", "com")), (part, ("de",)), (full[:1], ("io", "ai", "eu", "gmbh", "group")), (part, ("com",))]
    out = [f"{x}.{end}" for labels, ends in ways for end in ends for x in labels if 2 < len(x) <= 40]
    return list(dict.fromkeys(([named[0]] if named else []) + out))


def named_in(text: str, name: str) -> list[str]:
    """Addresses the employer wrote into the posting, those that carry its name first. Job portals and free mail say nothing."""
    hosts = [registrable_domain(m[1]) for m in _URL.finditer(text)] + [registrable_domain(m[1]) for m in _MAIL.finditer(text)]
    hosts = [h for h in dict.fromkeys(hosts) if h and h not in PORTALS]
    return sorted(hosts, key=lambda h: not like(h, name))


def like(host: str, name: str) -> bool:
    """The address carries a telling word of the name: 'tilvo-group.com' and 'TILVO Berlin GmbH'."""
    label = re.sub(r"[^a-z0-9]", "", host.split(".")[0])
    core = split_name(name)[0]
    joined, start = core.replace(" ", "").replace("&", ""), "".join(w[0] for w in core.split() if w != "&")
    words = [w for w in core.split() if len(w) >= 4 and w not in _GENERIC]
    return any(w in label for w in words) or (len(label) >= 3 and (joined.startswith(label) or label.startswith(joined) or label == start))


def proves(text: str, name: str, town: str = "", code: str = "") -> bool:
    """The page names the company and its town or postal code. The name alone is never enough: there are many Müller GmbH."""
    core, form = split_name(name)
    page, here = f" {plain(text)} ", plain(town).split()
    if not core:
        return False
    at_home = (bool(here) and f" {here[0]} " in page) or (bool(code) and f" {code} " in page)
    if not at_home:
        return False
    if f" {core} {form} " in page or (len(core) >= 4 and f" {core} " in page):
        return True
    if len(core) >= 10 and core.replace(" ", "") in page.replace(" ", ""):  # "MUSTERUNDSOHN"
        return True
    brand = " ".join(w for w in core.split() if w not in here)  # "Linde Falk Berlin" is Linde Falk at home in Berlin
    return brand != core and len(brand.split()) >= 2 and f" {brand} " in page


def answers(host: str) -> str:
    """The address under which a server answers, or nothing. Most guesses end here, which costs a moment and disturbs nobody."""
    for scheme, port in (("https", 443), ("http", 80)):
        for name in (f"www.{host}", host):
            try:
                if not is_public(f"https://{name}/"):
                    return ""
                socket.create_connection((name, port), timeout=1.5).close()
                return f"{scheme}://{name}/"
            except OSError:
                continue
    return ""


def existing(hosts: list[str], ask: Callable[[str], str] = answers, seconds: float = 2.0) -> dict[str, str]:
    """All addresses at once, in the given order: host -> start page."""
    pool = ThreadPoolExecutor(max_workers=max(len(hosts), 1))
    jobs = {h: pool.submit(ask, h) for h in hosts}
    wait(jobs.values(), timeout=seconds)
    pool.shutdown(wait=False, cancel_futures=True)
    found = {h: job.result() for h, job in jobs.items() if job.done() and not job.cancelled() and job.exception() is None}
    return {h: url for h, url in found.items() if url}


def spelled(name: str, text: str) -> str:
    """The name as the company writes it itself: 'Blaudelta GmbH' is 'BlauDelta GmbH' in its imprint."""
    words = re.findall(r"\w+", name)
    either = {"ä": "(?:ä|ae)", "ö": "(?:ö|oe)", "ü": "(?:ü|ue)", "ß": "(?:ß|ss)", "a": "[aä]", "o": "[oö]", "u": "[uü]"}
    pattern = r"[\s.\-]{0,3}".join("".join(either.get(c, re.escape(c)) for c in w.lower()) for w in words)
    end = r"\.?" if name.endswith(".") else ""
    found = re.search(rf"(?<!\w){pattern}(?!\w){end}", text, re.I) if len(words) > 1 else None
    own = " ".join(found.group(0).split()) if found else ""
    return own if own and own != own.upper() and own != own.lower() else name


def imprint_link(page: PageResult) -> str:
    here = registrable_domain(page.url)
    return next((u for u, label in page.links if (IMPRINT.search(u) or IMPRINT.search(label)) and registrable_domain(u) == here), "")


def find_homepage(
    name: str,
    town: str,
    fetcher: Fetcher,
    posting: str = "",
    hints: list[str] | None = None,
    code: str = "",
    ask: Callable[[str], str] = answers,
    enough: Callable[[], bool] = lambda: False,
) -> str:
    """hints: further addresses stored with the company. code: its postal code. enough: true when there is no time left."""
    own = [h for h in [*named_in(posting, name), *(registrable_domain(h) for h in hints or [])] if h and h not in PORTALS]
    own = [h for h in dict.fromkeys(own) if like(h, name)]
    there = existing(list(dict.fromkeys([*own, *guesses(name, town)]))[:30], ask)
    for host, url in list(there.items())[:MOST]:
        if host in own:  # the company named it itself
            return url
        if enough():
            break
        others = (x for x in (f"https://{host}/", f"http://www.{host}/", f"http://{host}/") if x != url)
        home = fetcher.get(url, PATIENCE)
        while not home.ok and "ConnectError" in (home.reason or "") and not enough() and (other := next(others, "")):
            home = fetcher.get(other, PATIENCE)  # often the certificate is made for one of the names only
        if not home.ok or registrable_domain(home.url) in PORTALS:
            continue
        parts = urlsplit(home.url)
        site = f"{parts.scheme}://{parts.hostname}/"
        if proves(home.text, name, town, code):
            return site
        # a page put together by scripts shows no links, but most imprints have the same address
        link = imprint_link(home) or (f"{site}impressum" if len(home.links) < 5 else "")
        if link and not enough() and proves(f"{home.text}\n{fetcher.get(link, PATIENCE).text}", name, town, code):
            return site
    return ""
