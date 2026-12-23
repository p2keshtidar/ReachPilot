from fastapi.testclient import TestClient

from reachpilot.app import create_app
from reachpilot.settings import Settings


def run(mode, description, tmp_path):
    s = Settings(db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0)
    with TestClient(create_app(s)) as client:
        cid = client.post("/api/campaigns", json={"mode": mode, "description": description}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        return client.get(f"/api/campaigns/{cid}").json(), client.get(f"/campaigns/{cid}").text


def test_demo_sales_campaign(tmp_path):
    data, html = run("sales", "Ich verkaufe ein Online-Reservierungssystem für Restaurants in Frankfurt", tmp_path)
    assert data["status"] == "ready" and len(data["organisations"]) >= 5
    first = data["organisations"][0]
    assert first["message"]["status"] == "draft" and first["message"]["body"]
    assert first["message"]["channel"] == "call"  # no consent -> phone, never cold email
    assert any(c["kind"] == "email" for c in first["contacts"])
    assert "Trattoria Sole" in html


def test_demo_job_campaign(tmp_path):
    data, _ = run("job_application", "Werkstudent Backend-Entwicklung mit Python in Frankfurt", tmp_path)
    assert len(data["organisations"]) >= 5
    assert data["organisations"][0]["message"]["channel"] == "email"
    assert data["organisations"][0]["message"]["subject"].startswith("Bewerbung als")
    names = [o["name"] for o in data["organisations"]]
    assert names[0] == "Nordlicht Software GmbH" or "Nordlicht Software GmbH" in names[:3]
    assert "Sternlogic GmbH" not in names  # the demo profile excludes sales roles


def test_demo_sorts_out_restaurant_with_online_booking(tmp_path):
    data, html = run("sales", "Ich verkaufe ein Reservierungssystem für Restaurants in Frankfurt, ideal ohne eigene Online-Buchung", tmp_path)
    fits = {o["name"]: o["fit"] for o in data["organisations"]}
    assert fits["Weinstube Römerberg"]["rejected"] and not fits["Trattoria Sole"]["rejected"]
    assert "Aussortiert (1)" in html


def test_demo_posting_plan_works_offline(tmp_path):
    s = Settings(db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0)
    with TestClient(create_app(s)) as client:
        page = client.post("/campaigns", data={"mode": "audience", "description": "Wir bieten Schwimmkurse für Kinder in Hanau an."})
        form = {
            "goal": "Wir bieten Schwimmkurse für Kinder in Hanau an.",
            "audience": "Eltern in Hanau",
            "subject": "Schwimmkurse",
            "platforms": "Facebook",
            "weeks": "2",
        }
        plan = client.post(f"{page.url}/start", data=form | {"facts": "Die Kurse finden im Hallenbad statt."}).text
    assert plan.count("data-post=") >= 3 and "Schwimmkurse" in plan
