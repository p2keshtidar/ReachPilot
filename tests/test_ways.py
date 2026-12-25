"""Other ways to reach somebody: the catalogue is complete, only what fits is shown, and nothing is made up."""

import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.app import create_app
from reachpilot.concepts import ALL, TREE, get
from reachpilot.desk import workday
from reachpilot.me import Me
from reachpilot.models import Campaign, Contact, Entry, Organisation
from reachpilot.profile import TargetProfile
from reachpilot.ways import GROUP, GROUPS, filled, for_many, for_match, group_of, load_ways, ways
from tests.test_pipeline import make_services


@pytest.fixture
def app(settings):
    with TestClient(create_app(settings, services=make_services())) as c:
        yield c


def match(app, mode="sales", concept="firms-company-kunden-gewinnen", name="Trattoria Sole GmbH", raw="{}", contacts=("address",), offer=""):
    with Session(app.app.state.engine) as s:
        profile = TargetProfile(mode=mode, concept=concept, offer_summary=offer or "Ich verkaufe ein System für Reservierungen.", regions=["Mainz"])
        camp = Campaign(mode=mode, concept=concept, description="x", status="ready", profile_json=profile.model_dump_json())
        s.add(camp)
        s.commit()
        org = Organisation(
            campaign_id=camp.id, name=name, city="Mainz", source="openstreetmap", source_url="u", raw_json=raw, website="https://a.example"
        )
        org.dedupe_key = org.name_key = name
        s.add(org)
        s.commit()
        for kind in contacts:
            s.add(
                Contact(
                    organisation_id=org.id, kind=kind, value="Max Muster, Inhaber" if kind == "person" else "Gasse 1, 55116 Mainz", source_url="u"
                )
            )
        s.commit()
        return camp.id, org.id


def shown(app, cid, oid):
    with Session(app.app.state.engine) as s:
        return for_match(s, s.get(Organisation, oid), s.get(Campaign, cid), Me(name="Alex Demo"))


def test_the_catalogue_is_complete():
    assert len({w.id for w in ways()}) == len(ways()) >= 45 and set(GROUP) == {c.id for c in ALL} and set(GROUP.values()) - {""} == set(GROUPS)
    for w in ways():
        assert all(w.title) and all(w.why) and w.text and w.light in ("go", "care") and (w.light == "go" or all(w.law)), w.id
        assert set(re.findall(r"\{(\w+)\}", w.text)) <= {"name", "hallo", "ich", "angebot", "ort", "anlass", "gruss"}, w.id
    for key in GROUPS:
        assert sum(key in w.groups for w in ways()) >= 3, key
    assert sum(bool(group_of(c)) for c in TREE) > 0.9 * len(TREE)


def test_a_mistake_names_the_way():
    with pytest.raises(ValueError, match="flug"):
        load_ways("= flug | Fliegen | Fly\nfor=voegel\nwhy=a | b\ntext\nx")


def test_only_what_is_known_is_offered(app):
    cid, oid = match(app, contacts=())
    few = {w.id for w in shown(app, cid, oid)}
    assert "postkarte" not in few and "besuch" not in few and "gratulation" not in few and "vorstellung" in few
    raw = '{"occasion": {"kind": "award", "title": "Neubau einer Turnhalle"}, "opening_hours": "Mo-Fr 08:00-17:00"}'
    cid, oid = match(app, name="Haus Zwei", raw=raw)
    many = shown(app, cid, oid)
    assert many[0].id == "gratulation" and "Neubau einer Turnhalle" in many[0].text and "besuch" in {w.id for w in many}
    assert "paeckchen" not in {w.id for w in many}  # maybe one person alone, not a company


def test_offices_get_no_presents(app):
    cid, oid = match(app, name="Stadt Mainz", concept="firms-company-oeffentliche-auftraggeber")
    assert not {"muster", "paeckchen", "besuch", "fruehstueck"} & {w.id for w in shown(app, cid, oid)}


def test_the_text_uses_what_is_known_and_leaves_gaps_for_the_rest(app):
    cid, oid = match(app, contacts=("address", "person"))
    text = next(w.text for w in shown(app, cid, oid) if w.id == "postkarte")
    assert (
        text.startswith("Guten Tag Max Muster,\n\nich verkaufe ein System")
        and "[Telefon oder E-Mail]" in text
        and text.endswith("Viele Grüße\nAlex Demo")
    )
    assert "{" not in "".join(w.text for w in shown(app, cid, oid))
    assert filled("{hallo}\n{anlass}\n{angebot}", {"hallo": "Guten Tag,", "angebot": "Wir bauen Tische."}) == "Guten Tag,\n\nwir bauen Tische."


def test_going_a_way_is_remembered(app):
    cid, oid = match(app)
    page = app.get(f"/orgs/{oid}").text
    assert "Andere Wege zu diesem Treffer" in page and 'class="gap"' in page and 'data-body=\'{"way":"postkarte"}\'' in page
    r = app.post(f"/api/orgs/{oid}/way", json={"way": "postkarte"}).json()
    assert r == {"state": "contacted", "due": workday(date.today() + timedelta(days=10)).isoformat()}
    assert shown(app, cid, oid)[-1].id == "postkarte" and "Weg gegangen: Eine Postkarte" in app.get(f"/orgs/{oid}").text
    assert "Took this way: Write a postcard by hand" in app.get(f"/orgs/{oid}?lang=en").text
    assert "Write a postcard by hand" in app.get("/numbers?lang=en").text
    assert app.post(f"/api/orgs/{oid}/way", json={"way": "brieftaube"}).status_code == 404


def test_asking_a_friend_is_not_yet_a_contact(app):
    _, oid = match(app)
    assert app.post(f"/api/orgs/{oid}/way", json={"way": "vorstellung"}).json()["state"] == "open"
    with Session(app.app.state.engine) as s:
        assert [e.kind for e in s.exec(select(Entry))] == ["step"]


def test_ideas_beside_a_plan_and_the_overview(app):
    assert {"meilenstein", "countdown"} <= {w.id for w in for_many(get("people-group-spenden-sammeln"))}
    assert for_many(get("people-person-partner-fuers-leben-finden")) == []  # no table on the market for love
    page = app.get("/ways").text
    assert all(f'id="to-{key}"' in page for key in GROUPS) and 'href="/ways"' in app.get("/").text
    ids = re.findall(r'id="(way-[^"]+)"', page)
    assert len(ids) == len(set(ids)) and "ways to reach somebody" in app.get("/ways?lang=en").text


def ask(app, cid, text, org=0):
    return app.post("/api/talk", json={"text": text, "page": cid, "org": org, "lang": "de"}).json()


@pytest.mark.parametrize("text", ["Wie komme ich sonst an die ran?", "Der hat nicht geantwortet", "Hast du andere Ideen?", "Die melden sich nicht"])
def test_the_assistant_knows_other_ways(app, text):
    cid, oid = match(app)
    a = ask(app, cid, text, oid)
    assert len(a["options"]) == 3 and "würde ich das versuchen" in a["say"]
    then = ask(app, cid, a["options"][0]["text"], oid)
    assert then["go"].startswith(f"/orgs/{oid}#way-{oid}-") and f'id="{then["go"].split("#")[1]}"' in app.get(f"/orgs/{oid}").text
    assert app.get(f"/orgs/{oid}").text.count("Antwort da</span>") == 0  # "nicht geantwortet" is no answer


def test_today_suggests_another_way_when_nobody_answered(app):
    _, oid = match(app)
    app.post(f"/api/orgs/{oid}/way", json={"way": "postkarte"})
    app.put(f"/api/orgs/{oid}/track", json={"due": date.today().isoformat()})
    page = app.get("/today").text
    assert "Oder ganz anders:" in page and f"#way-{oid}-" in page and f"#way-{oid}-postkarte" not in page
