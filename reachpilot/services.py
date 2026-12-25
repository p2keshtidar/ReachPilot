"""All external dependencies of a run, bundled so tests and demo mode can swap them."""

import threading
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from reachpilot.city import City, SmallCity
from reachpilot.embed import Embedder, make_embedder, make_matcher
from reachpilot.live import Boards
from reachpilot.llm import LLMProvider, make_llm
from reachpilot.meaning import Meaning, make_meaning
from reachpilot.opendata import OpenData
from reachpilot.send.channels import EmailChannel
from reachpilot.settings import Settings
from reachpilot.sources.arbeitnow import ArbeitnowSource
from reachpilot.sources.ba_jobs import BAJobSource
from reachpilot.sources.base import Source
from reachpilot.sources.open_data import AwardSource, CallSource, ResearchSource
from reachpilot.sources.osm import OSMSource
from reachpilot.voice import Voice
from reachpilot.web.fetcher import Fetcher


def _set(event: threading.Event) -> threading.Event:
    event.set()
    return event


@dataclass
class Services:
    llm: LLMProvider
    embedder: Embedder
    sources: dict[str, Source]
    fetcher: Fetcher
    email_channel: EmailChannel | None = None
    sender_name: str = ""
    attachments: list[Path] = field(default_factory=list)
    matcher: Embedder | None = None  # small embedding model for the quick search
    meaning: Meaning | None = None  # the same model, for the goal of a sentence
    quick: bool = False
    voice: Voice | None = None  # hears and speaks on this computer, if installed
    city: City | SmallCity | None = None  # houses and streets for the flight over the town
    live: Boards = field(default_factory=Boards)  # what running searches are doing, for the moving radar
    free: threading.Event = field(default_factory=lambda: _set(threading.Event()))  # nobody is waiting for the language model


def user_agent(settings: Settings) -> str:
    contact = settings.contact_email or "no-contact-configured"
    return f"ReachPilot/0.1 (+contact: {contact})"


def make_services(settings: Settings) -> Services:
    if settings.demo:
        from reachpilot.demo import demo_services

        return demo_services(settings)
    client = httpx.Client(timeout=30, limits=httpx.Limits(max_connections=120, max_keepalive_connections=60))
    ua = user_agent(settings)
    city = City(client, Path(settings.data_dir) / "city")
    osm = OSMSource(client, ua, Path(settings.data_dir) / "map", city)
    data = OpenData(client, Path(settings.data_dir) / "open")
    public = {s.name: s(data, client, osm.position) for s in (AwardSource, CallSource, ResearchSource)}
    return Services(
        llm=make_llm(settings),
        embedder=make_embedder(settings),
        sources={"arbeitsagentur": BAJobSource(client), "arbeitnow": ArbeitnowSource(client, osm.position), "openstreetmap": osm, **public},
        fetcher=Fetcher(client, ua, settings.fetch_delay_s, check_address=True),
        email_channel=EmailChannel.from_settings(settings),
        sender_name=settings.sender_name,
        matcher=make_matcher(settings),
        meaning=make_meaning(make_matcher(settings)),
        quick=settings.quick,
        city=city,
        voice=Voice(Path(settings.data_dir) / "voice"),
    )
