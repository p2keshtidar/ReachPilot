import httpx
import pytest
import respx

from reachpilot.agent.research import LinkChoice, OrgFacts, Reading, _verify, contacts_in, research
from reachpilot.llm.fake import FakeLLM
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.web.fetcher import Fetcher, PageResult, readable

SITE = "https://www.trattoria-sole.de"
HOME = """<html><head><title>Trattoria Sole</title><script>var x=1;</script></head><body>
<h1>Trattoria Sole</h1><p>Italienische Küche in Bornheim seit 1998.</p>
<a href="/impressum">Impressum</a> <a href="/karriere">Karriere</a> <a href="https://facebook.com/sole">FB</a>
</body></html>"""
IMPRESSUM = """<html><body><p>Inhaber: Marco Rossi. E-Mail: info@trattoria-sole.de Tel. 069 123456</p>
<a href="mailto:events@trattoria-sole.de">Events</a></body></html>"""
KARRIERE = "<html><body><p>Wir suchen Servicekräfte (m/w/d).</p></body></html>"

PROFILE = TargetProfile(mode="sales", offer_summary="Online-Reservierungssystem für Restaurants")
CAND = Candidate(name="Trattoria Sole", city="Frankfurt", website=SITE, source="t", source_url="u")


class Clock:
    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def fetcher(delay=0.0, clock=None):
    clock = clock or Clock()
    return Fetcher(httpx.Client(), user_agent="ReachPilot-test", delay_s=delay, sleep=clock.sleep, now=clock.now)


def mock_site(robots="User-agent: *\nAllow: /"):
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(200, text=robots))
    respx.get(f"{SITE}/").mock(return_value=httpx.Response(200, html=HOME))
    respx.get(f"{SITE}/impressum").mock(return_value=httpx.Response(200, html=IMPRESSUM))
    respx.get(f"{SITE}/karriere").mock(return_value=httpx.Response(200, html=KARRIERE))


def facts_builder(emails):
    return lambda user: OrgFacts(summary="Italienisches Restaurant", emails=emails, phones=["069 123456"], hiring=True)


@respx.mock
def test_research_finds_email_on_imprint():
    mock_site()
    llm = FakeLLM({OrgFacts: facts_builder(["info@trattoria-sole.de", "events@trattoria-sole.de"])})
    res = research(CAND, PROFILE, fetcher(), llm)
    assert res.status == "ok"
    assert res.facts.emails == ["info@trattoria-sole.de", "events@trattoria-sole.de"]
    assert f"{SITE}/impressum" in res.sources
    assert all("facebook" not in s for s in res.sources)


@respx.mock
def test_llm_invented_email_dropped():
    mock_site()
    llm = FakeLLM({OrgFacts: facts_builder(["chef@trattoria-sole.de", "info@trattoria-sole.de"])})
    res = research(CAND, PROFILE, fetcher(), llm)
    assert "info@trattoria-sole.de" in res.facts.emails and "chef@trattoria-sole.de" not in res.facts.emails


@respx.mock
def test_llm_link_choice_limited_to_site_links():
    mock_site()
    llm = FakeLLM(
        {
            LinkChoice: lambda u: LinkChoice(urls=["https://evil.example/x", f"{SITE}/karriere"]),
            OrgFacts: facts_builder([]),
        }
    )
    res = research(CAND, PROFILE, fetcher(), llm)
    assert "https://evil.example/x" not in res.sources and f"{SITE}/karriere" in res.sources


@respx.mock
def test_robots_disallow_partial():
    mock_site(robots="User-agent: *\nDisallow: /")
    res = research(CAND, PROFILE, fetcher(), FakeLLM())
    assert res.status == "partial" and "robots.txt" in res.reason


@respx.mock
def test_timeout_partial():
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(side_effect=httpx.ConnectTimeout("timeout"))
    res = research(CAND, PROFILE, fetcher(), FakeLLM())
    assert res.status == "partial" and res.reason


def test_no_website_partial():
    res = research(CAND.model_copy(update={"website": None}), PROFILE, fetcher(), FakeLLM())
    assert res.status == "partial" and "Website" in res.reason


@respx.mock
def test_delay_between_requests_same_host():
    mock_site()
    clock = Clock()
    f = fetcher(delay=2.0, clock=clock)
    f.get(f"{SITE}/")
    f.get(f"{SITE}/impressum")
    assert sum(clock.sleeps) >= 2.0


@respx.mock
def test_page_text_strips_scripts_and_collects_links():
    mock_site()
    page = fetcher().get(f"{SITE}/")
    assert page.ok and "Italienische Küche" in page.text and "var x" not in page.text
    assert (f"{SITE}/impressum", "Impressum") in page.links


def test_facts_about_the_reader_are_no_facts_about_the_organisation():
    corpus = "MarOle's Hofladen in Barbing bei Regensburg. Wir verkaufen Eier und Kartoffeln aus eigenem Anbau. Seit 1998 für Sie da."
    offer = "Wir betreiben drei Cafés in Regensburg und suchen Lieferanten für Bio-Milch und Eier."
    facts = OrgFacts(
        summary="MarOle's Hofladen verkauft Eier und Kartoffeln aus eigenem Anbau. Der Hofladen betreibt drei Cafés in Regensburg. "
        "Seit 1950 in Barbing. Telefon 0941 123456. Hier sind die Fakten:",
        products_or_services=["Eier", "Bio-Milch", "Kartoffeln"],
        relevant_quotes=["Wir verkaufen Eier und Kartoffeln", "Beste Bio-Milch der Region"],
    )
    v = _verify(facts, corpus, set(), offer)
    assert v.summary == "MarOle's Hofladen verkauft Eier und Kartoffeln aus eigenem Anbau."
    only_name = _verify(facts.model_copy(update={"summary": "MarOle's Hofladen"}), corpus, set(), offer, "MarOle's Hofladen")
    assert only_name.summary == "Im Angebot: Eier, Kartoffeln."
    assert v.products_or_services == ["Eier", "Kartoffeln"] and v.relevant_quotes == ["Wir verkaufen Eier und Kartoffeln"]


def test_contacts_are_copied_by_code():
    text = "Praxis Sole\nTelefon: 069 / 12 34 56-0\nFax: 069 12345699\nTel. +49 (0)69 1234560\n"
    text += "info@sole.example\ndatenschutz@sole.example\njobs@sole.example"
    reading = Reading([PageResult("https://sole.example/", ok=True, text=text)], {"https://sole.example/kontakt", "https://sole.example/team"})
    found = contacts_in(reading)
    assert found.emails == ["info@sole.example", "jobs@sole.example"] and found.form == "https://sole.example/kontakt"
    assert found.phones == ["+49 (0)69 1234560"] or found.phones == ["069 / 12 34 56-0"]
    assert contacts_in(reading, applying=True).emails[0] == "jobs@sole.example"
    assert "emails" not in OrgFacts.model_json_schema()["properties"]


@pytest.mark.parametrize(
    "content, header, expected",
    [
        ("<p>Räder für Zähringen</p>".encode("cp1252"), "text/html", "Räder für Zähringen"),
        ('<meta charset="iso-8859-1"><p>Größe – 5 €</p>'.encode("cp1252"), "text/html", "Größe – 5 €"),
        ("<p>Räder</p>".encode(), "text/html", "Räder"),
        ('<meta charset="utf-8"><p>Räder'.encode() + b"\xff</p>", "text/html", "Räder\ufffd"),
        ("<p>Räder</p>".encode("latin-1"), "text/html; charset=ISO-8859-1", "Räder"),
        (b'<meta charset="erfunden"><p>R\xe4der</p>', "text/html", "Räder"),
    ],
)
def test_umlauts_of_old_websites_survive(content, header, expected):
    assert expected in readable(httpx.Response(200, content=content, headers={"content-type": header}))
