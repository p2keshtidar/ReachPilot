"""Skimming many start pages finds the few that name what the user needs."""

import time

import httpx
import pytest
import respx

from reachpilot.agent.skim import _spread, points, skim
from reachpilot.profile import TargetProfile
from reachpilot.said import in_english
from reachpilot.sources.base import Candidate
from reachpilot.web.fetcher import Fetcher, PageResult, start_url
from reachpilot.writer import telling_quote

LAW = TargetProfile(mode="inquiry", offer_summary="Mein Vermieter hat mir gekündigt", must_have=["Mietrecht"], nice_to_have=["Beratung am Abend"])
SALES = TargetProfile(mode="sales", offer_summary="Reservierungssystem", must_have=["Keine Online-Reservierung vorhanden"])


def fetcher(**kw):
    return Fetcher(httpx.Client(), user_agent="t", delay_s=0, sleep=lambda s: None, **kw)


def cand(name, website="x"):
    site = f"https://{name}.example" if website else None
    return Candidate(name=name, website=site, source="openstreetmap", source_url=f"u#{name}")


def test_points_count_needs_wishes_and_contradictions():
    assert points(LAW, "Schwerpunkte: Mietrecht, Erbrecht") == 1.0
    assert points(LAW, "Mietrecht. Beratung auch am Abend.") == 1.3
    assert points(LAW, "Wir machen Medizinrecht") == 0
    assert points(SALES, "Tisch online reservieren") == -1.0 and points(SALES, "Reservierung unter 069 1") == 0
    assert points(LAW.model_copy(update={"must_have": ["Platz für 40 Personen"], "nice_to_have": []}), "Saal für 60 Personen") == 1.0


@respx.mock
def test_whoever_names_the_need_comes_first():
    pages = {"nah": "Medizinrecht", "mitte": "Arbeitsrecht", "weit": "Unsere Schwerpunkte: Mietrecht"}
    for name, text in pages.items():
        respx.get(f"https://{name}.example/robots.txt").mock(return_value=httpx.Response(404))
        respx.get(f"https://{name}.example/").mock(return_value=httpx.Response(200, html=f"<p>{text}</p>"))
    order, read, good = skim([cand("nah"), cand("mitte"), cand("ohne", ""), cand("weit")], LAW, fetcher())
    assert [c.name for c in order] == ["weit", "nah", "mitte", "ohne"] and (read, good) == (3, 1)


@respx.mock
def test_contradictions_go_last_and_broken_sites_do_not_matter():
    respx.get("https://tool.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://tool.example/").mock(return_value=httpx.Response(200, html="<p>Jetzt Tisch online reservieren</p>"))
    respx.get("https://aus.example/robots.txt").mock(side_effect=httpx.ConnectError("down"))
    respx.get("https://aus.example/").mock(side_effect=httpx.ConnectError("down"))
    order, read, good = skim([cand("tool"), cand("aus")], SALES, fetcher())
    assert [c.name for c in order] == ["aus", "tool"] and (read, good) == (1, 0)


def test_search_words_count_for_requests_but_not_for_sales():
    farm = TargetProfile(mode="inquiry", offer_summary="x", industries=["Hofladen"], keywords=["Bio-Milch", "Eier", "Hofladen"])
    assert points(farm, "Hofladen mit Bio-Milch und Eiern") == 0.6 and points(farm, "Hofladen mit Spargel") == 0
    assert points(farm, "Hofladen mit Milch und Eiern") == 0.3  # milk alone is no organic milk
    assert points(farm.model_copy(update={"mode": "sales"}), "Hofladen mit Bio-Milch und Eiern") == 0


def test_without_criteria_nothing_is_loaded():
    plain = TargetProfile(mode="inquiry", offer_summary="x")
    assert skim([cand("a")], plain, fetcher()) == ([cand("a")], 0, 0)


@respx.mock
def test_a_page_read_a_moment_ago_is_not_loaded_again():
    clock = [0.0]
    respx.get("https://a.example/robots.txt").mock(return_value=httpx.Response(404))
    page = respx.get("https://a.example/").mock(return_value=httpx.Response(200, html="<p>Hallo</p>"))
    f = fetcher(now=lambda: clock[0])
    assert f.get("https://a.example/").ok and f.get("https://a.example/").text == "Hallo" and page.call_count == 1
    clock[0] = 2000.0
    f.get("https://a.example/")
    assert page.call_count == 2


def test_start_url():
    assert start_url("www.a.de") == "https://www.a.de/" and start_url("http://a.de/x") == "http://a.de/x" and start_url(None) == ""


def test_a_request_quotes_only_what_it_is_about():
    text = "Von der ersten Beratung bis zur erfolgreichen Durchsetzung Ihrer Ansprüche.\nWir beraten Mieter und Vermieter im Mietrecht seit 1990."
    assert "Mietrecht" in telling_quote(text, "Mietrecht", ["Anwalt"])
    assert telling_quote(text, "Ich brauche Beratung, bevor die Frist abläuft", ["Anwalt"], 2) == ""
    slogan = "Egal ob im Verkauf oder in der Produktion: Werde auch du Teil unserer Familie"
    assert telling_quote(slogan, "Wir verkaufen Kassen für den Verkauf", ["Bäckerei"]) == ""  # that is for applicants


def test_what_stands_on_the_page_about_the_team_is_found_too():
    """'Farsi' is seldom on the start page of a practice."""
    pages = {
        "https://eins.example/": (
            "Willkommen in der Praxis Eins",
            [("https://eins.example/team", "Unser Team"), ("https://eins.example/agb", "AGB")],
        ),
        "https://eins.example/team": ("Wir sprechen Deutsch und Persisch", []),
        "https://zwei.example/": ("Willkommen in der Praxis Zwei", [("https://zwei.example/team", "Team"), ("https://anders.example/", "Partner")]),
        "https://zwei.example/team": ("Wir sprechen Deutsch und Englisch", []),
    }
    asked = []

    class Web:
        def get(self, url, patience=15):
            asked.append(url)
            text, links = pages[url]
            return PageResult(url, True, text, links)

    cands = [Candidate(name=n, source="openstreetmap", source_url=n, website=f"https://{n}.example/", distance_km=1) for n in ("zwei", "eins")]
    p = TargetProfile(mode="inquiry", offer_summary="Arzt", industries=["Arztpraxis"], must_have=["Farsi"])
    skim([c.model_copy(update={"raw": {}}) for c in cands], p, Web(), until=time.monotonic())
    assert sorted(asked) == ["https://eins.example/", "https://zwei.example/"]  # the time is over: nobody looks behind the start pages
    asked.clear()
    found, read, good = skim(cands, p, Web())
    assert [c.name for c in found] == ["eins", "zwei"] and found[0].raw["_pages"] == ["https://eins.example/team"]
    assert (read, good) == (2, 1) and "https://eins.example/agb" not in asked and "https://anders.example/" not in asked


def test_what_somebody_wishes_from_an_employer_stands_on_the_page_about_jobs():
    pages = {
        "https://eins.example/": ("Malerbetrieb Eins", [("https://eins.example/farben", "Leistungen"), ("https://eins.example/jobs", "Karriere")]),
        "https://eins.example/jobs": ("Auch Quereinsteiger sind willkommen", []),
        "https://zwei.example/": ("Malerbetrieb Zwei", [("https://zwei.example/farben", "Leistungen")]),
    }
    asked = []

    class Web:
        def get(self, url, patience=15):
            asked.append(url)
            text, links = pages[url]
            return PageResult(url, True, text, links)

    cands = [Candidate(name=n, source="openstreetmap", source_url=n, website=f"https://{n}.example/", distance_km=1) for n in ("zwei", "eins")]
    work = {"mode": "job_application", "concept": "firms-person-initiativ-bewerben--im-handwerk", "from_map": True, "industries": ["Maler"]}
    found, _, good = skim(cands, TargetProfile(offer_summary="Stelle", nice_to_have=["Quereinsteiger"], picked=["Quereinsteiger"], **work), Web())
    assert [c.name for c in found] == ["eins", "zwei"] and good == 1 and found[0].raw["_pages"] == ["https://eins.example/jobs"]
    assert "https://zwei.example/farben" not in asked  # a page about paint says nothing about working there
    asked.clear()
    skim(cands, TargetProfile(offer_summary="Stelle", nice_to_have=["Karriere"], **work), Web())  # nobody has chosen what the goal brings along
    assert sorted(asked) == ["https://eins.example/", "https://zwei.example/"]


def test_the_second_house_of_a_chain_waits_unless_it_alone_shows_what_is_needed():
    says = {"Eins": "Sauna", "Zwei": "Sauna", "Drei": "Zimmer", "Vier": "Zimmer"}  # Eins and Drei belong to somebody on the list

    class Web:
        def get(self, url, patience=15):
            return PageResult(url, True, says[url.split("//")[1].split(".")[0].capitalize()], [])

    cands = [Candidate(name=n, website=f"https://{n.lower()}.example", source="openstreetmap", source_url=n, distance_km=1) for n in says]
    for c in cands:
        c.raw["_again"] = c.name in ("Eins", "Drei")
    found, _, _ = skim(cands, TargetProfile(mode="sales", offer_summary="Hotels", industries=["Hotel"], must_have=["Sauna"]), Web())
    assert [c.name for c in found] == ["Zwei", "Eins", "Vier", "Drei"]


@respx.mock
@pytest.mark.parametrize(
    "page",
    [
        "This domain is now reserved. English Deutsch Español Nederlands",
        "This domain name is managed by Dovendi. I am interested",
        "Hier entsteht eine neue Internet-Präsenz.",
        "Das Angebot von a.example wurde eingestellt. Ob Carport oder Garage: Wir helfen bei der Baugenehmigung",
        "Web Server's Default Page. You see this page because there is no Web site at this address.",
        "Die Internetpräsenz ist zur Zeit nicht erreichbar.",
        "Making sure you're not a bot! Loading...",
    ],
)
def test_a_parked_domain_is_no_website(page):
    respx.get("https://a.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://a.example/").mock(return_value=httpx.Response(200, html=f"<p>{page}</p>"))
    found = fetcher().get("https://a.example/")
    assert not found.ok and in_english(found.reason) == "There is no website at this address at the moment"


def test_every_website_is_visited_once_before_anybody_is_visited_twice():
    """Three pages of one website in a row would wait for each other, and 32 readers with them."""
    urls = [
        (0, "https://a.example/1"),
        (0, "https://a.example/2"),
        (1, "https://www.b.example/1"),
        (0, "https://a.example/3"),
        (1, "https://b.example/2"),
    ]
    assert [url[-11:] for _, url in _spread(urls)] == ["a.example/1", "b.example/1", "a.example/2", "b.example/2", "a.example/3"]
