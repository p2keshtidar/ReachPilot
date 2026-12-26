"""Own accounts come first, contacts from the LinkedIn export show up at their company, and finds from other sites stay private."""

import io
import json
import zipfile
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.accounts import contacts_state, known_at, load_mine, possible, read_contacts, save_contacts, save_mine, site_name
from reachpilot.again import ABOUT_A_MATCH, make_way
from reachpilot.app import create_app
from reachpilot.concepts import BY_ID
from reachpilot.finds import tidy_link
from reachpilot.me import Me, save_me
from reachpilot.models import Campaign, Contact, Entry, Known, Organisation, Track
from reachpilot.numbers import to_crm
from reachpilot.path import linkedin_link
from reachpilot.profile import TargetProfile
from reachpilot.views import campaign_view
from tests.test_pipeline import make_services

EXPORT = """Notes:
"When exporting your connection data, you may notice that some of the email addresses are missing. You will only see email addresses for
connections who have allowed their connections to see or download their email address, see https://www.linkedin.com/help"

First Name,Last Name,URL,Email Address,Company,Position,Connected On
Anna,Beispiel,https://www.linkedin.com/in/anna-beispiel,anna@example.org,Trattoria Sole GmbH,"Einkauf, Küche",12 Dec 2024
Jörg,Muster,https://www.linkedin.com/in/joerg,,Müller & Söhne,Inhaber,01 Jan 2023
,,,,,,02 Jan 2023
Eva,Frei,javascript:alert(1),,,,03 Jan 2023
"""
PARTNER, SALES = "people-person-partner-fuers-leben-finden", "firms-company-kunden-gewinnen"


@pytest.fixture
def app(settings):
    with TestClient(create_app(settings, services=make_services())) as c:
        yield c


@pytest.fixture
def db(app):
    with Session(app.app.state.engine) as s:
        yield s


def search(db: Session, concept: str, status: str = "ready") -> Campaign:
    c = BY_ID[concept]
    p = TargetProfile(mode=c.mode, concept=concept, offer_summary=c.example, industries=["Restaurant"], regions=["Bad Homburg"])
    camp = Campaign(mode=c.mode, concept=concept, description=c.example, profile_json=p.model_dump_json(), status=status)
    db.add(camp)
    db.commit()
    db.refresh(camp)
    return camp


def match(db: Session, camp: Campaign, name: str = "Trattoria Sole", city: str = "Bad Homburg") -> Organisation:
    org = Organisation(campaign_id=camp.id, name=name, city=city, source="openstreetmap", dedupe_key=name, source_url="https://example.org")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def zipped(name: str, text: str = EXPORT) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("Profile.csv", "x")
        z.writestr(name, text)
    return out.getvalue()


def test_own_accounts_come_first_but_only_where_they_fit(app, db):
    partner, sales = search(db, PARTNER), search(db, SALES)
    before = app.get(f"/campaigns/{partner.id}").text
    assert before.index("<strong>Parship</strong>") < before.index("<strong>Bumble</strong>") and "/settings#sites" in before
    r = app.post("/settings/sites", data={"site": ["bumble.com", "linkedin.com", "evil.example"]}, follow_redirects=False)
    assert r.status_code == 303 and load_mine(db) == {"bumble.com", "linkedin.com"}
    after = app.get(f"/campaigns/{partner.id}").text
    assert after.index("<strong>Bumble</strong>") < after.index("<strong>Parship</strong>") and "dein Konto" in after
    assert "<strong>LinkedIn" not in after  # an account there does not make it a place for love
    assert "dein Konto" in app.get(f"/campaigns/{sales.id}").text
    page = app.get("/settings").text
    assert page.count(" checked") == 2 and 'value="linkedin.com" checked' in page
    app.post("/settings/sites", data={})
    db.expire_all()
    assert load_mine(db) == set()


def test_every_account_is_offered_once_and_under_a_plain_name():
    names = [a.name for a in possible()]
    assert len(set(names)) == len(names) and {"LinkedIn", "Facebook", "Parship", "Kleinanzeigen"} <= set(names)
    assert "North Data" not in names  # needs none
    assert site_name("https://de.linkedin.com/in/x") == "LinkedIn" and site_name("https://forum.example.org/a") == "example.org"


@pytest.mark.parametrize(
    "data",
    [
        EXPORT.encode(),
        ("\ufeff" + EXPORT).encode(),
        EXPORT.encode("cp1252"),
        zipped("Connections.csv"),
        zipped("Basic_LinkedInDataExport/Connections.csv"),
        EXPORT.replace(
            "First Name,Last Name,URL,Email Address,Company,Position,Connected On",
            "Vorname,Nachname,URL,E-Mail-Adresse,Unternehmen,Position,Verbunden am",
        ).encode(),
    ],
)
def test_the_linkedin_export_is_read_in_every_shape(data):
    anna, joerg, eva = read_contacts(data)
    assert (anna.name, anna.company_key, anna.position, anna.url) == (
        "Anna Beispiel",
        "trattoria-sole",
        "Einkauf, Küche",
        "https://www.linkedin.com/in/anna-beispiel",
    )
    assert joerg.name == "Jörg Muster" and eva.url == "" and "anna@example.org" not in str([anna, joerg, eva])


@pytest.mark.parametrize("data", [b"", b"PK\x03\x04broken", b"Name;Ort\nA;B", zipped("Messages.csv"), EXPORT.split("Anna")[0].encode()])
def test_other_files_are_refused_and_the_old_list_stays(app, db, data):
    save_contacts(db, read_contacts(EXPORT.encode()))
    r = app.post("/settings/contacts", files={"file": ("x.csv", data)})
    assert r.status_code == 422 and 'role="alert"' in r.text
    assert contacts_state(db)["many"] == 3


def test_who_is_known_at_a_company(session):
    save_contacts(session, read_contacts(EXPORT.encode()), date(2026, 12, 26))
    orgs = [
        (1, "Trattoria Sole", ""),
        (2, "Trattoria Sole Bad Homburg", "Bad Homburg"),
        (3, "Trattoria Solento", ""),
        (4, "GmbH", ""),
        (5, "Müller & Söhne KG", ""),
    ]
    found = known_at(session, orgs)
    assert [[p["name"] for p in found[i]] for i in range(1, 6)] == [["Anna Beispiel"], ["Anna Beispiel"], [], [], ["Jörg Muster"]]
    save_contacts(session, read_contacts(EXPORT.replace("Anna,Beispiel", "Ina,Neu").encode()))  # the new file replaces the old one
    assert [p["name"] for p in known_at(session, orgs)[1]] == ["Ina Neu"]


def test_contacts_on_the_pages_and_gone_with_one_click(app, db):
    camp = search(db, SALES)
    org = match(db, camp)
    assert app.post("/settings/contacts", files={"file": ("Connections.csv", EXPORT.encode())}).status_code == 200
    assert "3 Kontakte" in app.get("/settings").text
    for page in (f"/campaigns/{camp.id}", f"/orgs/{org.id}"):
        text = app.get(page).text
        assert "Du kennst dort:" in text and "Anna Beispiel" in text and "keywords=Gesch%C3%A4ftsf%C3%BChrung%20Trattoria%20Sole" in text
    assert app.delete("/api/known").status_code == 200
    assert "Anna Beispiel" not in app.get(f"/orgs/{org.id}").text and not db.exec(select(Known)).all()


def test_no_search_on_linkedin_where_private_people_look_for_a_place(app, db):
    camp = search(db, PARTNER)
    match(db, camp)
    assert "Auf LinkedIn suchen" not in app.get(f"/campaigns/{camp.id}").text
    assert linkedin_link("Bau & Co. GmbH", "Dr. Max Muster", []).endswith("Max%20Muster%20Bau%20%26%20Co.")


def add(app, camp: Campaign, **data):
    return app.post(f"/api/campaigns/{camp.id}/finds", json={"url": "https://www.parship.de/profil/42", "name": "Lena"} | data)


def test_a_find_gets_a_message_a_state_and_a_reminder(app, db):
    save_me(db, Me(name="Kim Muster"))
    camp = search(db, PARTNER)
    r = add(app, camp, note="mag Wandern", due="2027-01-04")
    assert r.status_code == 201
    page, listed = app.get(f"/orgs/{r.json()['id']}").text, app.get(f"/campaigns/{camp.id}").text
    assert "Hallo Lena," in page and "[Name]" not in page and "[dein Vorname]" not in page and "Kim" in page
    assert "mag Wandern" in page and 'value="2027-01-04"' in page and "https://www.parship.de/profil/42" in page
    assert "Deine Funde (1)" in listed and "Parship" in listed
    assert app.put(f"/api/orgs/{r.json()['id']}/track", json={"state": "contacted"}).status_code == 200
    db.expire_all()
    track = db.exec(select(Track)).one()
    assert track.state == "contacted" and track.due > date.today().isoformat()
    track.due = date.today().isoformat()
    db.add(track)
    db.commit()
    assert "Lena" in app.get("/today").text


def test_a_find_is_entered_once_and_needs_a_real_link(app, db):
    camp = search(db, PARTNER)
    assert add(app, camp).status_code == 201
    assert add(app, camp, url="www.parship.de/profil/42?utm_source=x#top").status_code == 409
    for url in ("javascript:alert(1)", "Lena aus Bad Homburg", "ftp://x.de/a", "file:///etc/passwd"):
        assert add(app, camp, url=url).status_code == 422, url
    assert app.post("/api/campaigns/999/finds", json={"url": "https://a.de"}).status_code == 404
    assert tidy_link("linkedin.com/in/x?trk=abc") == "https://linkedin.com/in/x"
    assert tidy_link("https://www.kleinanzeigen.de/s?id=7&utm_medium=y") == "https://www.kleinanzeigen.de/s?id=7"


def test_a_first_request_on_linkedin_is_short_and_offers_nothing(app, db):
    camp = search(db, SALES)
    r = add(app, camp, url="https://www.linkedin.com/in/max", name="Max Muster", firm="Trattoria Sole")
    body = next(m for m in db.exec(select(Entry.text).where(Entry.organisation_id == r.json()["id"])))
    assert body == "Eingetragen von LinkedIn"
    page = app.get(f"/orgs/{r.json()['id']}").text
    text = page.split('id="body"')[1].split(">", 1)[1].split("</textarea>")[0]
    assert text.startswith("Guten Tag Max Muster,") and "Trattoria Sole" in text and len(text) <= 200


@pytest.mark.parametrize("concept", [c for c in BY_ID if BY_ID[c].mode != "audience"][::23])
def test_every_goal_has_words_for_a_find(app, db, concept):
    r = add(app, search(db, concept), name="")
    assert r.status_code == 201
    page = app.get(f"/orgs/{r.json()['id']}").text
    text = page.split('id="body"')[1].split(">", 1)[1].split("</textarea>")[0]
    assert len(text) > 40 and "[Name]" not in text and "{" not in text


def test_finds_stay_out_of_reports_models_and_later_searches(app, db):
    camp = search(db, PARTNER)
    find, org = add(app, camp).json()["id"], match(db, camp)
    view = campaign_view(db, camp.id)
    assert [o["id"] for o in view["organisations"]] == [org.id]
    assert "Lena" not in json.dumps(view, default=str) and "Lena" not in to_crm(db)
    assert app.post(f"/api/orgs/{find}/draft").status_code == 409
    for e in db.exec(select(Entry).where(Entry.organisation_id == find)):
        db.delete(e)
    db.commit()
    assert make_way(db, camp.id) == 1 and db.get(Organisation, find)  # an old search run again clears its matches, never a find


def test_a_find_is_deleted_completely_and_a_match_is_not(app, db):
    camp = search(db, PARTNER)
    find, org = add(app, camp, note="x").json()["id"], match(db, camp)
    db.add(Contact(organisation_id=find, kind="person", value="Lena"))
    db.commit()
    assert app.delete(f"/api/orgs/{org.id}").status_code == 409
    assert app.delete(f"/api/orgs/{find}").status_code == 200
    db.expire_all()
    assert db.get(Organisation, find) is None and db.get(Organisation, org.id)
    for table in ABOUT_A_MATCH:
        assert not db.exec(select(table).where(table.organisation_id == find)).all(), table
    assert app.get(f"/orgs/{find}").status_code == 404


def test_unknown_accounts_are_not_stored(session):
    save_mine(session, ["linkedin.com", "northdata.de", "x"])
    assert load_mine(session) == {"linkedin.com"}


def test_the_new_pages_speak_english_too(app, db):
    camp = search(db, SALES)
    find = add(app, camp).json()["id"]
    for page, words in (("/settings", "My sites"), (f"/campaigns/{camp.id}", "Your finds"), (f"/orgs/{find}", "Delete this find")):
        assert words in app.get(f"{page}?lang=en").text
