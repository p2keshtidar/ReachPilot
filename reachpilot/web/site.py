"""Whose website is it? The pages of a small business are all about the business. A town, a chain or a portal has one page for each of many places,
and what stands on the next page is about somebody else."""

import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from reachpilot.embed import fold

# Job boards, portals and social networks: their name says nothing about who a page is about, and their own addresses reach nobody there.
SHARED_DOMAINS = set(
    """smartrecruiters.com personio.de personio.com softgarden.io dvinci-hr.com workday.com myworkdayjobs.com successfactors.com
    successfactors.eu sapsf.eu teamtailor.com join.com recruitee.com greenhouse.io lever.co stepstone.de indeed.com linkedin.com xing.com
    arbeitsagentur.de google.com facebook.com instagram.com youtube.com youtu.be tiktok.com twitter.com x.com linktr.ee wikipedia.org
    archive.org goo.gl whatsapp.com wa.me booking.com airbnb.de airbnb.com fewo-direkt.de traum-ferienwohnungen.de bestfewo.de
    ferienhausmiete.de hometogo.de holidaycheck.de hrs.de hotel.de expedia.de trivago.de gruppenhaus.de tripadvisor.de tripadvisor.com
    yelp.de yelp.com lieferando.de speisekarte.de speisekartenweb.de opentable.de quandoo.de thefork.de restaurantguru.com treatwell.de
    planity.com jameda.de doctolib.de arzt-auskunft.de kinderaerzte-im-netz.de sanego.de apotheken.de gelbeseiten.de dasoertliche.de
    11880.com cylex.de meinestadt.de golocal.de mobile.de autoscout24.de immobilienscout24.de immowelt.de kleinanzeigen.de ebay.de
    anwalt.de foursquare.com""".split()
)
_TWO_LEVEL = {"co.uk", "com.au", "co.at", "or.at", "com.tr", "co.jp"}


@lru_cache(maxsize=1)
def shared() -> frozenset[str]:
    lines = (Path(__file__).parents[1] / "shared.txt").read_text(encoding="utf-8").splitlines()
    return frozenset(x for x in lines if x and x[0] != "#")


def host(url: str) -> str:
    return fold(urlsplit(url if "://" in url else f"http://{url}").hostname or "").removeprefix("www.")


def registrable_domain(url: str) -> str:
    labels = [x for x in host(url).split(".") if x]
    n = 3 if ".".join(labels[-2:]) in _TWO_LEVEL else 2
    return ".".join(labels[-n:])


def folder(url: str) -> str:
    """Everything below this part of the address is about one place: '/kultur/museum' for '/kultur/museum/index.html'."""
    return re.sub(r"(?:/(?:index|home|start(?:seite)?|default))?(?:\.\w{2,5})?/?$", "", urlsplit(url).path)


def page_of(url: str | None) -> str:
    """One name for one page, whether or not it is written with 'www.' or 'index.html'."""
    if not url:
        return ""
    full = url if "://" in url else f"http://{url}"
    return "?".join(filter(None, (f"{host(full)}{folder(full)}", urlsplit(full).query)))


def is_start(url: str) -> bool:
    """'/', '/index.html' and '/de/' are the start page of a website, '/?ort=12' is not."""
    return not urlsplit(url).query and bool(re.fullmatch(r"(?:/[a-z]{2}(?:[-_][a-zA-Z]{2})?)?", folder(url)))


def site_of(url: str) -> str:
    """'www.sole.de/karte' belongs to 'sole.de', but 'sole.eatbu.com' and 'luna.eatbu.com' are two restaurants."""
    domain = registrable_domain(url)
    return host(url) if f"*.{domain}" in shared() else domain


def is_shared(url: str) -> bool:
    return host(url) in shared() or registrable_domain(url) in SHARED_DOMAINS


def leads_to_the_same(link: str, page: str) -> bool:
    """Whether a link on the page of a place still speaks of that place."""
    if urlsplit(link).scheme not in ("http", "https") or site_of(link) != site_of(page):
        return False
    if is_start(page) or not is_shared(page):
        return True
    here = folder(page)
    itself = folder(link) == here and urlsplit(link).query == urlsplit(page).query
    return host(link) == host(page) and (itself or bool(here) and urlsplit(link).path.startswith(f"{here}/"))


def is_gone(asked: str, answered: str) -> bool:
    """The page of the place does not exist any more, and the town or the chain shows its start page instead."""
    return not is_start(asked) and is_shared(answered) and is_start(answered)
