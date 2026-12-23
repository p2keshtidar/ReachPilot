import httpx
import respx

from reachpilot.agent.research import LinkChoice, OrgFacts, research
from reachpilot.llm.fake import FakeLLM
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.web.fetcher import Fetcher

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
    assert res.facts.emails == ["info@trattoria-sole.de"]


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
