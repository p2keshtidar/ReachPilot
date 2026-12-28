"""Posts from the sender's own articles: a good paragraph, word for word, with a link to the rest.

Whoever keeps a blog has already written what a posting plan needs. A small model would only water it down, so code picks passages
that can be understood on their own. Nothing is added and nothing is reworded."""

import re
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from reachpilot.embed import Embedder, fold
from reachpilot.web.fetcher import Fetcher, PageResult, open_site
from reachpilot.web.site import registrable_domain

_JOURNAL = re.compile(r"journal|blog|magazin|ratgeber|news|aktuell|wissen|insight|artikel|beitraege|tipps|neuigkeit|geschichten|stories")
_NO_ARTICLE = re.compile(
    r"/(?:tag|category|kategorie|author|autor|page|seite|feed|archiv)/|\.(?:pdf|jpe?g|png|xml|zip)$|impressum|datenschutz|newsletter|agb"
)
SENTENCE = re.compile(  # not after "1. Januar", "bzw." or "Nr."
    r"(?<=[A-Za-zäöüß)%€“\"][.!?])(?<!bzw\.)(?<!inkl\.)(?<!\bca\.)(?<!\bNr\.)(?<!\bDr\.)(?<!\bB\.)(?<!\bggf\.)(?<!\bvgl\.)"
    r"(?<!\bMio\.)(?<!\bMrd\.)(?<!\ba\.)"
    r"\s+(?=[A-ZÄÖÜ„\"0-9])|(?<=\d{3}[.!?])\s+(?=[A-ZÄÖÜ„])|(?<=[.!?][“\"])\s+(?=[A-ZÄÖÜ„])"
)
# a passage may not begin with a word that points back to something the reader has not seen
_POINTS_BACK = re.compile(
    r"^(?:▪|•|-|Dies\w*|Das (?:ist|sind|war|gilt|heißt|bedeutet|macht|funktioniert)|Er|Sie (?:ist|sind|hat|war)|Es (?:ist|sind|wird|war|kommt|geht)|"
    r"Damit|Dabei|Dadurch|Dazu|Dafür|Dagegen|Daraus|Darum|Daher|Deshalb|Deswegen|Denn|Danach|Dann|Dort|Doch|Aber|Und|Oder|Auch|Außerdem|Zudem|"
    r"Erstens|Zweitens|Drittens|Sondern|Nicht,|Solche?\w*|Beide\w*|Letzter\w*|Meist\w* (?:kommt|ist|sind)|Genau (?:das|dies|hier|diese)\w*|Hier|So|"
    r"Hinzu|Stattdessen|Trotzdem|Dennoch|Allerdings|Umgekehrt|Kurz|Ebenso|Gleichzeitig|Anders|Im (?:zweiten|nächsten) Schritt|Vorausgesetzt)\b"
)
_ELSEWHERE = re.compile(
    r"\b(?:oben|unten|folgende[nrms]?|Abschnitt|Kapitel|Tabelle|Abbildung|Grafik|Symbolbild|Foto|Bild|dieser Beitrag|diesem Beitrag|"
    r"dieses Artikels|diesem Artikel|Teil \d|siehe|klicken|Cookie|Newsletter|abonnieren|Stand:|Quelle)\b",
    re.I,
)
_HOOK = re.compile(
    r"^(?:„|\"|Viele|Die meisten|Kaum|Der häufigste|Die häufigste|Der größte|Wer |Es gibt einen|Ein(?:e|en)? (?:Zahl|Satz|Fehler|Frage|Muster)|\d|"
    r"Was |Warum |Wie |Unser Rat|Fast )"
)
SHORT, LONG = 32, 105  # words of a passage: more than a slogan, less than a page


class Article(BaseModel):
    title: str
    url: str
    passages: list[str] = Field(default_factory=list)


def _stems(topic: str) -> set[str]:
    """Beginnings of the long words and whole abbreviations: 'KI und Software einführen' gives ' ki ', 'software' and 'einfuehr'."""
    small = {"fuer", "eine", "einer", "oder", "ohne", "beim", "ihre", "unsere", "mehr"}
    long = {w[:7] for w in re.findall(r"[a-z0-9]{4,}", fold(topic)) if w not in small}
    return long | {f" {fold(w)} " for w in re.findall(r"\b[A-ZÄÖÜ]{2,4}\b", topic)}


def _about(text: str, stems: set[str]) -> int:
    low = f" {' '.join(re.findall(r'[a-z0-9]+', fold(text)))} "
    return sum(low.count(s) for s in stems)


def _worth(sentences: list[str], stems: set[str], first: bool) -> float:
    text = " ".join(sentences)
    words = len(text.split())
    value = 1.5 * min(_about(text, stems), 2) + 1.0 * min(len(re.findall(r"\d[\d.,]*(?: ?(?:%|€|Prozent|Euro|Millionen|Jahre))", text)), 2)
    value += 1.5 * bool(_HOOK.search(text)) + 0.7 * first + 0.5 * (len(sentences[0].split()) <= 16)
    return value - 0.02 * abs(words - 65)


def _quoted(text: str) -> str:
    """'„So nicht."' gets the closing mark that belongs to it."""
    return re.sub(r"„([^„“\"]{1,200})\"", r"„\1“", text)


def passages(text: str, topic: str, most: int = 4) -> list[str]:
    """The best passages of consecutive sentences, none overlapping with another."""
    stems, found = _stems(topic), []
    for number, paragraph in enumerate(text.splitlines()):
        paragraph = re.sub(r"\s*\[\d+\]", "", " ".join(paragraph.split()))
        if len(paragraph.split()) < SHORT or _ELSEWHERE.search(paragraph) and len(paragraph.split()) < 45:
            continue
        sentences = SENTENCE.split(paragraph)
        for i in range(len(sentences)):
            in_a_row = i > 0 and sentences[i].endswith("?") and sentences[i - 1].endswith("?")  # the second of several questions
            if in_a_row or _POINTS_BACK.search(sentences[i]) or len(sentences[i].split()) < 4:
                continue
            for j in range(i + 2, min(i + 7, len(sentences)) + 1):
                part = sentences[i:j]
                words = sum(len(s.split()) for s in part)
                if words > LONG:
                    break
                whole = " ".join(part)
                counted = re.search(r"\bzweite\w*\b", whole) and not re.search(r"\berste\w*\b", whole)  # the first one is missing
                if words >= SHORT and whole[-1] in ".!?“\"" and not counted and not any(_ELSEWHERE.search(s) or s.endswith(":") for s in part):
                    found.append((_worth(part, stems, i == 0), number, i, j, _quoted(whole)))
    out: list[tuple[int, int, int, str]] = []
    for _, number, i, j, passage in sorted(found, key=lambda x: -x[0]):
        if all(n != number or j <= a or i >= b for n, a, b, _ in out):
            out.append((number, i, j, passage))
        if len(out) == most:
            break
    return [p for *_, p in out]


def strength(passage: str, topic: str) -> float:
    """What makes people stop: the topic, a figure, a beginning that promises something."""
    return _worth(SENTENCE.split(passage), _stems(topic), False)


def alike(a: str, b: str) -> bool:
    """Two articles often tell the same news: one post about it is enough."""
    one, two = ({w[:7] for w in re.findall(r"[a-z]{6,}|\d[\d.,]*\d", fold(x))} for x in (a, b))
    return len(one & two) >= 0.3 * max(min(len(one), len(two)), 1)


_SCENE = re.compile(r"„|\b(?:Viele|Die meisten|begegne\w*|Gespräch\w*|Erstgespräch\w*|Muster|häufig\w*|oft|Fehler|Missverständnis\w*|scheiter\w*)\b")
CLOSERS = {  # after a scene from daily life, and after a rule or a figure
    "Sie": (("Kennen Sie das?", "Wie ist das bei Ihnen?", "Wie gehen Sie damit um?"), ("Wussten Sie das?", "Haben Sie das schon einmal geprüft?")),
    "du": (("Kennst du das?", "Wie ist das bei dir?", "Wie gehst du damit um?"), ("Wusstest du das?", "Hast du das schon einmal geprüft?")),
}


def as_post(passage: str, address: str, number: int) -> str:
    """The passage in short paragraphs, as people read it on a phone, and a question at the end."""
    closers = CLOSERS[address][0 if _SCENE.search(passage) else 1]
    first, *rest = SENTENCE.split(passage)
    if len(first.split()) < 7 and rest:  # "Das stimmt nicht." is no paragraph of its own
        first = f"{first} {rest.pop(0)}"
    parts = [first, *(" ".join(rest[i : i + 2]) for i in range(0, len(rest), 2))]
    ask = [] if passage.rstrip("“\"").endswith("?") else [closers[number % len(closers)]]
    return "\n\n".join([*parts, *ask])


def _cards(page: PageResult, home: str) -> list[tuple[str, str]]:
    """Links to articles on an overview: a title of several words, or an address that spells one out."""
    base = page.url.split("?")[0].rstrip("/")
    out: dict[str, str] = {}
    for url, label in page.links:
        url = url.split("?")[0]
        path, words = urlsplit(url).path, " ".join(label.split())
        if registrable_domain(url) != home or url.rstrip("/") == base or _NO_ARTICLE.search(fold(f"{path}/")):
            continue
        slug = path.rstrip("/").rsplit("/", 1)[-1]
        if slug.count("-") >= 2 or (url.startswith(f"{base}/") and len(words.split()) >= 4):
            out[url] = out.get(url, "") if len(out.get(url, "")) > len(words) else words
    return list(out.items())


def _title(page: PageResult, label: str) -> str:
    """The heading of the article, else the first line of the link that is one."""
    if len(page.heading.split()) >= 2:
        return page.heading[:120]
    lines = [x.strip() for x in label.splitlines() if len(x.split()) >= 3 and not re.match(r"[\d.\s]+$", x.strip())]
    return lines[0][:120] if lines else page.about[:120]


def _overviews(start: PageResult, home: str, fetcher: Fetcher) -> list[PageResult]:
    """Where the articles are listed: the page itself or up to two pages it calls blog, magazine and the like."""
    out = [start] if _JOURNAL.search(fold(urlsplit(start.url).path)) else []
    for url, label in start.links:
        path, plain = urlsplit(url).path, url.split("?")[0]
        named = _JOURNAL.search(fold(f"{path} {label}")) and path.strip("/").count("/") <= 1 and not _NO_ARTICLE.search(fold(plain))
        if named and registrable_domain(url) == home and len(out) < 2 and plain.rstrip("/") not in {p.url.rstrip("/") for p in out}:
            page = fetcher.get(plain)
            out += [page] if page.ok else []
    return out


def find_articles(address: str, topic: str, fetcher: Fetcher, matcher: Embedder | None = None, most: int = 4) -> list[Article]:
    """address: a website, a blog or a single article of the sender's own. The articles that deal with the topic, best first."""
    start = open_site(address, fetcher)
    if not start.ok:
        return []
    home, stems = registrable_domain(start.url), _stems(topic)
    if urlsplit(start.url).path.strip("/").count("-") >= 2 and (own := passages(start.text, topic)):  # the address of one article
        return [Article(title=_title(start, ""), url=start.url, passages=own)]
    overviews = _overviews(start, home, fetcher)
    labels = {u: t for page in overviews for u, t in page.links}
    cards = list(dict(c for page in overviews for c in _cards(page, home)).items())
    near = [_about(f"{url} {label}", stems) for url, label in cards]
    ranked = sorted((c for c, n in zip(cards, near, strict=True) if n), key=lambda c: -near[cards.index(c)])
    if matcher and len(ranked) < most and cards:  # a title may deal with the topic without naming it
        want, *have = matcher.embed([topic, *(label or url.rsplit("/", 2)[-2] for url, label in cards)])
        rest = sorted(((float(want @ v), c) for v, c in zip(have, cards, strict=True) if c not in ranked), key=lambda x: -x[0])
        ranked += [c for value, c in rest if value >= 0.36]
    out = []
    for url, _ in ranked[: most + 2]:
        page = fetcher.get(url)
        if page.ok and (own := passages(page.text, topic)):
            out.append(Article(title=_title(page, labels.get(url, "")), url=page.url, passages=own))
        if len(out) == most:
            break
    return out
