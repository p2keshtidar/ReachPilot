"""All external dependencies of a run, bundled so tests and demo mode can swap them."""

import threading
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from reachpilot.air import Air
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
from reachpilot.sources.own_map import OwnMap, position
from reachpilot.street import Street
from reachpilot.voice import Voice
from reachpilot.web.fetcher import Fetcher


class Free:
    """Is anybody waiting for the language model? Several people can wait at the same time."""

    def __init__(self) -> None:
        self._change, self._waiting = threading.Condition(), 0

    def is_set(self) -> bool:
        return self._waiting <= 0

    def clear(self) -> None:
        with self._change:
            self._waiting += 1

    def set(self) -> None:
        with self._change:
            self._waiting -= 1
            self._change.notify_all()

    def wait(self, timeout: float | None = None) -> bool:
        with self._change:
            return self._change.wait_for(lambda: self._waiting <= 0, timeout)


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
    business: bool = False  # for customers: only sources whose terms allow it
    voice: Voice | None = None  # hears and speaks on this computer, if installed
    city: City | SmallCity | None = None  # houses and streets for the flight over the town
    air: Air | None = None  # aerial photos for the ground and the roofs of the town
    street: Street | None = None  # real photos of the streets
    live: Boards = field(default_factory=Boards)  # what running searches are doing, for the moving radar
    free: Free = field(default_factory=Free)  # nobody is waiting for the language model


def _lines(many: int) -> list[httpx.Client]:
    safe = httpx.create_ssl_context()  # one for all: reading the certificates takes longer than a page
    return [httpx.Client(timeout=30, verify=safe, limits=httpx.Limits(max_connections=60, max_keepalive_connections=6)) for _ in range(many)]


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
    own = Path(settings.places_db)
    if own.is_file():
        osm = OwnMap(own, None if settings.business else client, ua, Path(settings.data_dir) / "map")
    else:
        osm = None if settings.business else OSMSource(client, ua, Path(settings.data_dir) / "map", city)
    where = osm.position if osm else position
    data = OpenData(client, Path(settings.data_dir) / "open")
    public = {s.name: s(data, client, where) for s in (AwardSource, CallSource, ResearchSource)}
    sources = {**({"openstreetmap": osm} if osm else {}), **public}
    if not settings.business:  # the terms of both boards allow searches of one's own, not work for others
        sources = {"arbeitsagentur": BAJobSource(client), "arbeitnow": ArbeitnowSource(client, where), **sources}
    return Services(
        llm=make_llm(settings),
        embedder=make_embedder(settings),
        sources=sources,
        business=settings.business,
        fetcher=Fetcher(client, ua, settings.fetch_delay_s, check_address=True, lines=_lines(32)),
        email_channel=EmailChannel.from_settings(settings),
        sender_name=settings.sender_name,
        matcher=make_matcher(settings),
        meaning=make_meaning(make_matcher(settings)),
        quick=settings.quick,
        city=city,
        # some survey offices never answer over IPv6, and nobody should wait for that
        air=Air(httpx.Client(transport=httpx.HTTPTransport(local_address="0.0.0.0", retries=1)), Path(settings.data_dir) / "air"),
        street=Street(client, Path(settings.data_dir) / "street", city),
        voice=Voice(Path(settings.data_dir) / "voice"),
    )
