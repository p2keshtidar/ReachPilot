"""Towns, chains and portals have one page for each of many places. What stands on the next page is about somebody else."""

import httpx
import pytest
import respx

from reachpilot.agent.research import read_pages
from reachpilot.agent.skim import skim
from reachpilot.dedupe import dedupe_key, every_firm_once, merge_candidates
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.web import site
from reachpilot.web.fetcher import Fetcher, first_page
from reachpilot.web.site import is_gone, leads_to_the_same, page_of, site_of

FLAT = TargetProfile(mode="inquiry", offer_summary="Ferienwohnung mit Pool", industries=["Ferienwohnung"], must_have=["Pool"], regions=["Lindau"])


@pytest.fixture
def shared(monkeypatch):
    monkeypatch.setattr(site, "shared", lambda: frozenset({"stadt.example", "portal.example", "*.baukasten.example"}))


def place(name, website="", km=0.0, town="", **raw):
    where = {"_place": {"lat": 50 + km / 111.2, "lon": 9.0, "km": km}}
    return Candidate(name=name, website=website or None, city=town, source="openstreetmap", source_url=f"u#{name}{km}", raw=where | raw)


def web(pages: dict[str, str]) -> Fetcher:
    respx.get(url__regex=r".*/robots.txt").mock(return_value=httpx.Response(404))
    for url, html in pages.items():
        respx.get(url).mock(return_value=httpx.Response(200, html=html))
    return Fetcher(httpx.Client(follow_redirects=True), user_agent="t", delay_s=0, sleep=lambda s: None)


def test_the_table_of_shared_websites():
    known = site.shared()
    assert {"edeka.de", "berlin.de", "*.eatbu.com"} <= known and "example.org" not in known and all(x == x.lower().strip() for x in known)


def test_whose_website_it_is(shared):
    assert site_of("https://www.sole.example/karte") == "sole.example"
    assert site_of("https://sole.baukasten.example/") == "sole.baukasten.example" != site_of("https://luna.baukasten.example/")
    page = "https://www.stadt.example/kultur/museum/index.html"
    assert leads_to_the_same("https://www.stadt.example/kultur/museum/fuehrungen", page)
    assert not leads_to_the_same("https://www.stadt.example/kultur/theater", page) and not leads_to_the_same("https://stadt.example/impressum", page)
    assert leads_to_the_same("https://www.stadt.example/rathaus", "https://www.stadt.example/")  # the page of the town itself
    assert leads_to_the_same("https://sole.example/karte", "https://www.sole.example/restaurant")
    assert leads_to_the_same(page, page) and not leads_to_the_same("mailto:a@stadt.example", page)
    assert not leads_to_the_same("https://stadt.example/ort.php?id=2", "https://stadt.example/ort.php?id=1")
    assert not leads_to_the_same("https://stadt.example/theater", "https://stadt.example/?ort=1")
    assert is_gone(page, "https://www.stadt.example/") and is_gone(page, "https://www.stadt.example/de/index.html")
    assert not is_gone("https://sole.example/alt", "https://sole.example/") and not is_gone("https://stadt.example/", "https://stadt.example/de/")


def test_different_places_with_one_website_stay_different(shared):
    """Of the 21 swimming pools of a large town 13 were left, because one company runs most of them."""
    pools = [place(n, f"https://baeder.example/{n.lower()}", km) for n, km in (("Nordbad", 0), ("Südbad", 4), ("Ostbad", 7))]
    libraries = [place(n, "https://www.stadt.example/", km) for n, km in (("Bücherei Nord", 0), ("Bücherei Süd", 4))]
    builder = [place("Sole", "https://sole.baukasten.example"), place("Luna", "https://luna.baukasten.example", 0.1)]
    same_name = [place("Gemeindehaus", km=0), place("Gemeindehaus", km=3)]
    for several in (pools, libraries, builder, same_name):
        assert [c.name for c in merge_candidates(several)] == [c.name for c in several]
    assert len({dedupe_key(c) for c in [*libraries, *builder]}) == 4


def test_one_place_with_two_entries_is_one(shared):
    house = [place("Hotel Krone", "https://krone.example/hotel"), place("Restaurant Krone", "https://krone.example/restaurant", 0.05)]
    chain = [place("Fitwerk", "https://fitwerk.example/nord", 0, "Ulm"), place("Fitwerk", "https://fitwerk.example/sued", 30, "Biberach")]
    brand = [place("Kette", km=0, brand="Kette"), place("Kette", km=3, brand="Kette")]
    twice = [place("Schule am See", km=0), place("Schule am See", km=0.2)]
    unknown = [Candidate(name=n, website="https://firma.example", source="csv", source_url=n) for n in ("Firma", "Firma Werk 2")]
    for pair in (house, chain, brand, twice, unknown):
        assert len(merge_candidates(pair)) == 1, pair
    assert [merge_candidates(x)[0].raw.get("_branches") for x in (house, chain, brand)] == [None, 2, 2]  # a restaurant in a hotel is no branch


def test_a_seller_writes_to_a_firm_and_not_to_each_of_its_shops(shared):
    """Five of the first ten bakeries around a town were shops of the same baker."""
    shops = [
        place("Bäckerei Krumig", "https://krumig.example", brand="Bäckerei Krumig"),
        place("Café Krumig im Baumarkt", "https://www.krumig.example/laeden", 1),
        place("Krumigs", "", 2, brand="Bäckerei Krumig"),
        place("Bäckerei Mehlig", "https://mehlig.example", 3),
        place("Bäcker Krumig", "", 4),
        place("Backstube", "", 5),
    ]
    once = every_firm_once(shops)
    assert [(c.name, c.raw.get("_branches")) for c in once] == [("Bäckerei Krumig", 4), ("Bäckerei Mehlig", None), ("Backstube", None)]


def test_places_of_one_owner_take_turns_with_others(shared):
    """Merchants under one sign and the offices of a town decide for themselves, but ten of them in a row are a poor list."""
    merchants = [place("Frischo Meierling", "https://frischo.example/1"), place("Frischo Schulzig", "https://frischo.example/2", 1)]
    offices = [place("Stadtarchiv", "https://stadt.example/archiv"), place("Gartenamt", "https://stadt.example/garten", 1)]
    for pair, shops in ((merchants, 2), (offices, None)):
        once = every_firm_once([*pair, place("Zuletzt")])
        assert [c.name for c in once] == [pair[0].name, "Zuletzt", pair[1].name] and once[0].raw.get("_branches") == shops
    dealers = [place("Autohaus Nord", "", 0, brand="Blitz", shop="car"), place("Autohaus Süd", "", 1, brand="Blitz", shop="car")]
    own = [place("Funk Nord", "https://funk-nord.example", 0, brand="Funkring"), place("Funk Süd", "https://funk-sued.example", 1, brand="Funkring")]
    for different in (dealers, own):
        assert every_firm_once(different) == different


def test_one_page_has_one_name():
    same = ("https://www.korn.example/", "http://korn.example", "korn.example/index.html")
    assert {page_of(x) for x in same} == {"korn.example"} and page_of(None) == page_of("") == ""
    assert page_of("https://korn.example/ort.php?id=1") != page_of("https://korn.example/ort.php?id=2")


@respx.mock
def test_a_portal_proves_nothing_about_a_single_flat(shared):
    """'Pool' stood on the page about holiday homes in Croatia, and the portal itself was named as the contact of the flat."""
    here = "https://www.portal.example/82709/"
    links = '<ul><li><a href="/poolhaeuser/kroatien/">Poolhäuser</a><li><a href="/impressum">Impressum</a><li><a href="/82709/preise">Preise</a></ul>'
    pages = {here: f"<p>Ruhige Wohnung am Waldrand.</p>{links}", "https://www.portal.example/poolhaeuser/kroatien/": "<p>Häuser mit Pool</p>"}
    pages |= {"https://www.portal.example/impressum": "<p>info@portal.example</p>", f"{here}preise": "<p>60 Euro die Nacht</p>"}
    fetcher, flat = web(pages), place("Ferienwohnung Seeblick", here)
    order, read, good = skim([flat], FLAT, fetcher)
    assert (read, good) == (1, 0) and "_pages" not in flat.raw
    pages = read_pages(flat, FLAT, fetcher, None).pages
    assert here in [p.url for p in pages] and {p.url for p in pages} <= {here, f"{here}preise"}
    assert "Poolhäuser" not in pages[0].text and "Preise" in pages[0].text  # the menu of the portal says nothing about this flat


@respx.mock
def test_the_page_of_a_place_that_is_gone(shared):
    fetcher = web({"https://www.stadt.example/": "<p>Willkommen in unserer Stadt</p>"})
    respx.get("https://www.stadt.example/kultur/alt").mock(return_value=httpx.Response(302, headers={"location": "https://www.stadt.example/"}))
    assert not first_page("https://www.stadt.example/kultur/alt", fetcher).ok and first_page("https://www.stadt.example/", fetcher).ok
