import threading
import time

import httpx
import respx
from fastapi.testclient import TestClient

from reachpilot import pipeline
from reachpilot.agent.fit import FitCheck
from reachpilot.agent.research import OrgFacts
from reachpilot.app import create_app
from reachpilot.embed import HashEmbedder
from reachpilot.llm.fake import FakeLLM
from reachpilot.profile import TargetProfile
from reachpilot.services import Services
from reachpilot.sources.base import Candidate
from reachpilot.web.fetcher import Fetcher
from reachpilot.writer import Draft, Letter


class ListSource:
    def __init__(self, name, cands):
        self.name, self.cands = name, cands

    def search(self, profile, limit):
        return list(self.cands)


CANDS = [
    Candidate(
        name="Sole GmbH",
        city="Frankfurt am Main",
        website="https://sole.example",
        phone="069 111",
        source="t",
        source_url="t#1",
        title="Werkstudent Python",
    ),
    Candidate(name="Sole", city="Frankfurt am Main", website="https://www.sole.example/kontakt", source="t", source_url="t#2"),  # duplicate by domain
    Candidate(
        name="Offline AG",
        city="Frankfurt am Main",
        website="https://offline.example",
        email="jobs@offline.example",
        source="t",
        source_url="t#3",
        title="Werkstudent Data",
    ),
]


class FakeSMTP:
    sent = []

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        pass

    def login(self, *a):
        pass

    def send_message(self, m):
        FakeSMTP.sent.append(m)


def make_services():
    from reachpilot.send.channels import EmailChannel

    llm = FakeLLM(
        {
            FitCheck: lambda u: FitCheck(match="exact", reason="passt"),
            TargetProfile: lambda u: TargetProfile(offer_summary="Werkstudent Python", keywords=["Python"], regions=["Frankfurt am Main"]),
            OrgFacts: lambda u: OrgFacts(summary="Software", hiring=True, emails=["info@sole.example"]),
            Letter: lambda u: Draft(subject="Hallo", body="Text", call_script="Anruf", form_text="Formular", linkedin_text="Hi", claims_used=[]),
        }
    )
    fetcher = Fetcher(httpx.Client(), user_agent="t", delay_s=0, sleep=lambda s: None)
    src = ListSource("arbeitsagentur", CANDS)
    return Services(
        llm=llm,
        embedder=HashEmbedder(),
        sources={"arbeitsagentur": src, "openstreetmap": ListSource("openstreetmap", CANDS)},
        fetcher=fetcher,
        email_channel=EmailChannel(FakeSMTP, "me@example.org", "", ""),
    )


def mock_web():
    respx.get("https://sole.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://sole.example/").mock(return_value=httpx.Response(200, html="<p>Sole – Software. info@sole.example</p>"))
    respx.get("https://offline.example/robots.txt").mock(side_effect=httpx.ConnectError("down"))
    respx.get("https://offline.example/").mock(side_effect=httpx.ConnectError("down"))


def client_and_engine(settings):
    app = create_app(settings, services=make_services())
    return app


@respx.mock
def test_end_to_end_job_mode(settings):
    mock_web()
    FakeSMTP.sent.clear()
    app = client_and_engine(settings)
    with TestClient(app) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "Werkstudent Python Frankfurt"}).json()["id"]
        assert client.post(f"/api/campaigns/{cid}/run").status_code == 202
        data = client.get(f"/api/campaigns/{cid}").json()
        assert data["status"] == "ready"
        assert sorted(o["name"] for o in data["organisations"]) == ["Offline AG", "Sole GmbH"]
        statuses = {o["name"]: o["research_status"] for o in data["organisations"]}
        assert statuses["Offline AG"] == "partial"
        assert all(o["message"]["status"] == "draft" for o in data["organisations"])
        scores = [o["score"] for o in data["organisations"]]
        assert scores == sorted(scores, reverse=True)

        # nothing is sent before approval
        r = client.post(f"/api/campaigns/{cid}/send").json()
        assert r["sent"] == 0 and FakeSMTP.sent == []

        client.post(f"/api/campaigns/{cid}/approve-batch")
        r = client.post(f"/api/campaigns/{cid}/send").json()
        assert r["sent"] == 2 and {m["To"] for m in FakeSMTP.sent} == {"info@sole.example", "jobs@offline.example"}

        # re-run adds no duplicates
        client.post(f"/api/campaigns/{cid}/run")
        assert len(client.get(f"/api/campaigns/{cid}").json()["organisations"]) == 2


@respx.mock
def test_sales_mode_without_consent_blocked(settings):
    mock_web()
    FakeSMTP.sent.clear()
    app = client_and_engine(settings)
    with TestClient(app) as client:
        cid = client.post("/api/campaigns", json={"mode": "sales", "description": "Ich verkaufe Software"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        data = client.get(f"/api/campaigns/{cid}").json()
        sole = next(o for o in data["organisations"] if o["name"] == "Sole GmbH")
        assert sole["message"]["channel"] == "letter"  # no consent: neither email nor a call
        for o in data["organisations"]:
            client.post(f"/api/messages/{o['message']['id']}/approve")
        r = client.post(f"/api/campaigns/{cid}/send").json()
        assert r["sent"] == 0 and FakeSMTP.sent == []

        # user marks consent for Offline AG's address -> email allowed after approval
        off = next(o for o in data["organisations"] if o["name"] == "Offline AG")
        contact = next(c for c in off["contacts"] if c["kind"] == "email")
        client.patch(f"/api/contacts/{contact['id']}", json={"legal_basis": "consent"})
        client.post(f"/api/messages/{off['message']['id']}/approve")
        r = client.post(f"/api/campaigns/{cid}/send").json()
        assert r["sent"] == 1 and FakeSMTP.sent[0]["To"] == "jobs@offline.example"


@respx.mock
def test_feedback_reorders_and_call_list(settings):
    mock_web()
    app = client_and_engine(settings)
    with TestClient(app) as client:
        cid = client.post("/api/campaigns", json={"mode": "sales", "description": "x"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        orgs = client.get(f"/api/campaigns/{cid}").json()["organisations"]
        assert client.post(f"/api/orgs/{orgs[0]['id']}/feedback", json={"label": 0}).status_code == 200
        csv_text = client.get(f"/api/campaigns/{cid}/calls.csv").text
        assert "Sole GmbH" in csv_text and "069 111" in csv_text


def test_failed_source_recorded(settings):
    class Boom:
        name = "arbeitsagentur"

        def search(self, p, limit):
            raise httpx.ConnectError("no network")

    services = make_services()
    services.sources = {"arbeitsagentur": Boom()}
    app = create_app(settings, services=services)
    with TestClient(app) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "x"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        data = client.get(f"/api/campaigns/{cid}").json()
        assert data["status"] == "ready" and "arbeitsagentur" in data["progress"] and data["organisations"] == []


def test_invalid_mode_rejected(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        assert client.post("/api/campaigns", json={"mode": "spam", "description": "x"}).status_code == 422


@respx.mock
def test_two_names_with_one_website_are_asked_once(settings):
    """Two banks have merged. Both are still on the map, and both old addresses lead to the new one."""
    respx.get(url__regex=r".*/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://alte-bank.example/").mock(return_value=httpx.Response(301, headers={"location": "https://neue-bank.example/"}))
    page = "<p>Neue Bank</p><p>info@neue-bank.example schlichtung@verband.example poststelle@amt.example</p>"
    respx.get("https://neue-bank.example/").mock(return_value=httpx.Response(200, html=page))
    services = make_services()
    services.fetcher = Fetcher(httpx.Client(follow_redirects=True), user_agent="t", delay_s=0, sleep=lambda s: None)
    banks = [
        Candidate(name=n, city="Erfurt", website=f"https://{n.lower().replace(' ', '-')}.example", source="openstreetmap", source_url=n)
        for n in ("Neue Bank", "Alte Bank")
    ]
    services.sources = {"openstreetmap": ListSource("openstreetmap", banks)}
    with TestClient(create_app(settings, services=services)) as client:
        cid = client.post("/api/campaigns", json={"mode": "sales", "description": "Software für Banken"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        data = client.get(f"/api/campaigns/{cid}").json()
    assert len(data["organisations"]) == 1 and "gleiche Website wie" in data["progress"]
    assert [c["value"] for c in data["organisations"][0]["contacts"] if c["kind"] == "email"] == ["info@neue-bank.example"]


def test_a_club_asks_a_bank_for_support_once_and_not_each_of_its_branches(settings):
    raw = [{"_place": {"lat": 51.3 + i / 100, "lon": 9.5, "km": i}, "brand": "Kreditus"} for i in range(3)]
    banks = [Candidate(name=f"Kreditus {n}", source="openstreetmap", source_url=n, raw=r) for n, r in zip(("Mitte", "", "Nord"), raw, strict=True)]
    for goal, names in (("firms-group-sponsoren-finden", 2), ("firms-group-raum-finden", 3)):  # a room is looked for in every house
        services = make_services()
        services.sources = {"openstreetmap": ListSource("openstreetmap", banks)}
        profile = TargetProfile(mode="inquiry", concept=goal, offer_summary="Turnier", industries=["Bank"], regions=["Kassel"]).model_dump()
        with TestClient(create_app(settings, services=services)) as client:
            asked = {"mode": "inquiry", "concept": goal, "description": "Turnier in Kassel", "profile": profile}
            cid = client.post("/api/campaigns", json=asked).json()["id"]
            client.post(f"/api/campaigns/{cid}/run")
            data = client.get(f"/api/campaigns/{cid}").json()
        assert len(data["organisations"]) == names, goal


def test_a_source_that_hangs_does_not_hold_up_the_search(settings, monkeypatch):
    class Hangs(ListSource):
        def search(self, profile, limit):
            waiting.wait(30)
            return []

    waiting, real = threading.Event(), pipeline._timely
    monkeypatch.setattr(pipeline, "_timely", lambda find, until: lambda p, n: pipeline._ASKED.submit(find, p, n).result(timeout=0.2))
    services = make_services()
    services.quick = True
    services.sources = {"arbeitsagentur": Hangs("arbeitsagentur", []), "arbeitnow": ListSource("arbeitnow", CANDS[:1])}
    with TestClient(create_app(settings, services=services)) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "Werkstudent Python"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        data = client.get(f"/api/campaigns/{cid}").json()
    waiting.set()
    assert "arbeitsagentur: antwortet gerade nicht" in data["progress"] and "arbeitnow: 1 Treffer" in data["progress"]
    assert real(lambda p, n: [p, n], time.monotonic())(1, 2) == [1, 2]


@respx.mock
def test_shops_of_one_firm_are_asked_once_even_if_their_website_wants_no_visitors(settings):
    respx.get(url__regex=r".*/robots.txt").mock(return_value=httpx.Response(200, text="User-agent: *\nDisallow: /"))
    services = make_services()
    services.fetcher = Fetcher(httpx.Client(follow_redirects=True), user_agent="t", delay_s=0, sleep=lambda s: None)
    names = ("Bäckerei Krumig", "Café Krumig", "Kaffeestube am Markt")
    shops = [
        Candidate(name=n, city="Fulda", website="https://krumig.example/laeden", source="openstreetmap", source_url=n, raw={"_place": spot})
        for n, spot in zip(names, ({"lat": 50.5 + i / 100, "lon": 9.7, "km": i} for i in range(3)), strict=True)
    ]
    services.sources = {"openstreetmap": ListSource("openstreetmap", shops)}
    with TestClient(create_app(settings, services=services)) as client:
        cid = client.post("/api/campaigns", json={"mode": "sales", "description": "Kassen für Bäckereien"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        data = client.get(f"/api/campaigns/{cid}").json()
    assert [(o["name"], o["why"][-1]) for o in data["organisations"]] == [("Bäckerei Krumig", "2 Standorte in der Nähe")]
    assert "Kaffeestube am Markt: gleiche Website wie Bäckerei Krumig" in data["progress"]
