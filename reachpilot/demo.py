"""Demo mode: invented organisations and websites, a rule-based fake LLM. Runs fully offline.

Start with:  REACHPILOT_DEMO=1 uvicorn reachpilot.main:app
"""

import json
import re
from datetime import date, timedelta
from pathlib import Path

import httpx

from reachpilot.agent.fit import FitCheck
from reachpilot.agent.research import LinkChoice, OrgFacts
from reachpilot.city import SmallCity
from reachpilot.embed import HashEmbedder, fold
from reachpilot.llm.fake import FakeLLM, keywords
from reachpilot.profile import TargetProfile
from reachpilot.services import Services, user_agent
from reachpilot.settings import Settings
from reachpilot.social import BriefDraft, PostText, Topic, Topics
from reachpilot.sources.base import Candidate
from reachpilot.web.fetcher import Fetcher
from reachpilot.writer import Draft, Letter

DATA = Path(__file__).resolve().parent / "demo_data"
CITIES = ["Frankfurt am Main", "Offenbach am Main", "Darmstadt", "Wiesbaden", "Mainz", "Hanau", "Eschborn", "Mannheim"]
INDUSTRY_WORDS = {"restaurant": "Restaurant", "gastro": "Gastronomie", "cafe": "Cafe", "software": "Software", "hotel": "Hotel"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"\+?\d[\d /-]{6,}\d")


class DemoSource:
    def __init__(self, name: str, items: list[dict]) -> None:
        self.name, self.items = name, items

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        return [_dated(Candidate(**i)) for i in self._of_trade(profile)][:limit]

    def count(self, profile: TargetProfile) -> int:
        return len(self._of_trade(profile))

    def _of_trade(self, profile: TargetProfile) -> list[dict]:
        """A painter who wants to work for builders is not shown cleaning contracts."""
        codes = tuple(profile.trades)
        return [i for i in self.items if not codes or not i.get("raw", {}).get("cpv") or i["raw"]["cpv"].startswith(codes)]


def _dated(cand: Candidate) -> Candidate:
    """Contracts and deadlines are stored as days from today, so that the demo never looks out of date."""
    cand = cand.model_copy(deep=True)
    occasion = cand.raw.get("occasion", {})
    for key in ("day", "since", "start", "end", "until"):
        if isinstance(occasion.get(key), int):
            occasion[key] = (date.today() + timedelta(days=occasion[key])).isoformat()
    return cand


def _section(user: str, title: str) -> str:
    m = re.search(rf"^{title}:[ \t]*(.*)$", user, re.MULTILINE)
    return m.group(1).strip() if m else ""


def profile_builder(user: str) -> TargetProfile:
    desc = user.split("Description:", 1)[-1].strip()
    low = fold(desc)
    regions = [c for c in CITIES if fold(c.split()[0]) in low] or ["Frankfurt am Main"]
    industries = [v for k, v in INDUSTRY_WORDS.items() if k in low]
    skip = {"verkaufe", "biete", "suche", "ideal", "ohne", "eigene", "inhabergeführte", "sind", "betriebe"}
    kws = [k.rstrip(".,") for k in keywords(desc, 12) if fold(k.rstrip(".,")) not in {fold(x) for x in skip}][:6]
    titles = [desc.split(" in ")[0][:60]] if "Mode: job_application" in user else []
    if titles:
        must = [s for s in ("Python", "Java", "SQL") if re.search(rf"\b{s}\b", desc)]
    else:
        must = ["Keine Online-Reservierung vorhanden"] if re.search(r"ohne[^.]*(reservierung|buchung)", low) else []
    return TargetProfile(
        must_have=must,
        offer_summary=desc[:160],
        keywords=kws,
        industries=industries,
        regions=regions,
        job_titles=titles,
        exclusions=["Vertrieb", "Sales"] if titles else [],
        roles_to_address=["Inhaber:in"] if not titles else ["Personalabteilung"],
    )


def facts_builder(user: str) -> OrgFacts:
    pages = user.split("### ")[1:]
    first = pages[0].split("\n", 1)[1] if pages else ""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", first) if len(s.strip()) > 25 and s.strip()[-1] in ".!?"]
    corpus = " ".join(pages)
    return OrgFacts(
        summary=" ".join(sentences[:2]) or "Keine Beschreibung gefunden.",
        hiring=bool(re.search(r"suchen|stellen ein|Verstärkung|Werkstudierende", corpus)),
        emails=list(dict.fromkeys(EMAIL.findall(corpus))),
        phones=list(dict.fromkeys(p.strip() for p in PHONE.findall(corpus)))[:2],
        relevant_quotes=sentences[1:2],
    )


def draft_builder(user: str) -> Draft:
    org = _section(user, "Organisation").split(",")[0]
    sender = _section(user, "Sender name") or "Alex Demo"
    title = _section(user, "Posting title")
    docs = user.split("Sender documents:", 1)[-1]
    job = "Mode: job_application" in user
    prefix = "Erfahrung" if job else "Angebot"
    claim = next((s.strip() for s in docs.splitlines() if s.startswith(prefix)), "")
    claim = claim.split(":", 1)[-1].strip().rstrip(".")
    try:
        summary = json.loads(_section(user, "Research")).get("summary", "")
    except json.JSONDecodeError:
        summary = ""
    if job:
        body = (
            f"Sehr geehrte Damen und Herren,\n\nIhre Ausschreibung „{title}“ hat mich sofort angesprochen. {summary}\n\n"
            f"Zu mir: {claim}. Gern bringe ich das bei {org} ein.\n\n"
            f"Viele Grüße\n{sender}"
        )
    else:
        body = f"Guten Tag,\n\nich bin auf {org} aufmerksam geworden: {summary}\n\nMein Angebot: {claim}.\n\nViele Grüße\n{sender}"
    return Draft(
        subject=("Anfrage an " if "Mode: inquiry" in user else "Eine Idee für ") + org,
        body=body,
        call_script=f"Guten Tag, hier ist {sender}. Ich rufe an, weil {org} gut zu meinem Angebot passt. Sind Sie die richtige Ansprechperson dafür?",
        form_text=body[:600],
        linkedin_text=f"Hallo! Ich habe mir {org} angesehen und würde mich gern kurz mit Ihnen austauschen. Viele Grüße, {sender}"[:300],
        claims_used=[claim] if claim else [],
    )


def fit_builder(user: str) -> FitCheck:
    head, text = user.split("\n\nText:\n", 1)
    first = next((x.strip() for x in text.splitlines() if len(x) > 30 and x.strip().endswith(".")), "")
    if _section(head, "Industries") != "-":  # sales and inquiry: is it the wanted kind of business?
        match = "exact" if re.search(r"restaurant|kueche|bistro|stube|taverna", fold(text)) else "related"
    else:
        goal = {fold(w) for w in keywords(head.split("\n", 1)[0], 20)} - {"user", "looks", "werkstudent", "frankfurt"}
        hits = sum(1 for w in goal if w[:6] in fold(text))
        match = "exact" if hits >= 2 else "related" if hits else "different"
    return FitCheck(main_task=first, reason=first, match=match)


def topics_builder(user: str) -> Topics:
    if "Facts:" in user:
        lines = [x.strip() for x in user.split("Facts:\n", 1)[1].split("\n\n")[0].splitlines() if len(x.split()) >= 3]
        return Topics(topics=[Topic(title=" ".join(x.rstrip(".").split()[:8]), point=x) for x in lines])
    subjects = ("Zeit", "Aufwand", "Nutzen", "Alltag", "Erfahrung", "Wünsche", "Planung", "Hürden", "Vergleich", "Vertrauen", "Kosten", "Anfang")
    return Topics(topics=[Topic(title=f"Frage zum Thema {x}", point=f"Was {x} für die Zielgruppe bedeutet.") for x in subjects])


def post_builder(user: str) -> PostText:
    topic, message = _section(user, "Topic"), _section(user, "Message")
    if "Facts about" in user:
        return PostText(text=message)
    word = topic.rsplit(" ", 1)[-1]
    return PostText(text=f"Welche Rolle spielt das Thema {word} bei Ihnen? Was wäre Ihnen dabei am wichtigsten? Womit würden Sie anfangen?")


def demo_llm() -> FakeLLM:
    return FakeLLM(
        {
            FitCheck: fit_builder,
            TargetProfile: profile_builder,
            OrgFacts: facts_builder,
            Letter: draft_builder,
            BriefDraft: lambda u: BriefDraft(platforms=["LinkedIn"]),
            Topics: topics_builder,
            PostText: post_builder,
            LinkChoice: lambda u: LinkChoice(urls=[]),
        }
    )


def demo_fetcher(settings: Settings) -> Fetcher:
    sites = json.loads((DATA / "sites.json").read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        html = sites.get(url) or sites.get(url.rstrip("/") + "/")
        return httpx.Response(200, html=f"<html><body>{html}</body></html>") if html else httpx.Response(404)

    return Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), user_agent(settings), delay_s=0)


def demo_services(settings: Settings) -> Services:
    orgs = json.loads((DATA / "organisations.json").read_text(encoding="utf-8"))
    return Services(
        llm=demo_llm(),
        embedder=HashEmbedder(),
        sources={name: DemoSource(name, items) for name, items in orgs.items()},
        fetcher=demo_fetcher(settings),
        email_channel=None,
        sender_name=settings.sender_name or "Alex Demo",
        city=SmallCity(DATA / "city"),
    )


def seed_demo_documents(session, embedder) -> None:
    from sqlmodel import select

    from reachpilot.models import Document
    from reachpilot.rag import add_document

    if session.exec(select(Document)).first() is None:
        add_document(session, "demo_cv.md", (DATA / "demo_cv.md").read_text(encoding="utf-8"), embedder)
