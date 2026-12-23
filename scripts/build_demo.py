"""Builds the static online demo in dist/ from recorded answers of a real model.

python scripts/build_demo.py            uses demo_site/recorded.json, no model needed (this runs on GitHub)
python scripts/build_demo.py --record   asks the model from .env again and saves its answers first
"""

import argparse
import json
import re
import shutil
import tempfile
import time
from html import unescape
from pathlib import Path

from fastapi.testclient import TestClient
from jinja2 import ChoiceLoader, FileSystemLoader

from reachpilot.app import create_app
from reachpilot.concepts import BY_ID
from reachpilot.demo import demo_services
from reachpilot.i18n import translator
from reachpilot.llm import make_llm
from reachpilot.llm.replay import RecordingLLM, ReplayLLM
from reachpilot.settings import Settings
from reachpilot.ui import templates

ROOT = Path(__file__).resolve().parents[1]
SITE, DIST = ROOT / "demo_site", ROOT / "dist"
RECORDED = SITE / "recorded.json"
SCENARIOS = [
    {
        "mode": "job_application",
        "concept": "job",
        "title": {"de": "Stelle suchen", "en": "Find a job"},
        "description": "Ich studiere Informatik und suche eine Werkstudentenstelle in KI, Daten oder Backend im Raum Frankfurt. "
        "Python ist Pflicht, kein Vertrieb.",
        "form": {"job_titles": "KI, Datenanalyse, Backend-Entwicklung", "must_have": "Python", "exclusions": "Vertrieb"},
    },
    {
        "mode": "sales",
        "concept": "customers",
        "title": {"de": "Kunden finden", "en": "Find customers"},
        "description": "Ich verkaufe ein Online-Reservierungssystem für Restaurants in Frankfurt. Ideal sind Betriebe ohne eigene Online-Buchung.",
        "form": {"industries": "Restaurant", "must_have": "Keine Online-Reservierung vorhanden"},
    },
    {
        "mode": "inquiry",
        "concept": "venue",
        "title": {"de": "Anbieter anfragen", "en": "Ask providers"},
        "description": "Ich suche ein Restaurant in Frankfurt für unsere Weihnachtsfeier mit 40 Personen.",
        "form": {"industries": "Restaurant", "must_have": "Platz für mindestens 40 Personen"},
    },
    {
        "mode": "audience",
        "concept": "offer",
        "title": {"de": "Bekannter werden", "en": "Become better known"},
        "description": "Ich eröffne im März ein kleines Café mit Kinderecke in Mainz und möchte, dass Eltern in der Umgebung davon erfahren.",
        "form": {
            "subject": "Café mit Kinderecke",
            "audience": "Eltern mit kleinen Kindern in Mainz",
            "facts": "Kuchen backen wir selbst.\nEs gibt eine Spielecke und einen Wickeltisch.\nGeöffnet Dienstag bis Sonntag.",
            "next_step": "Schreibt uns, was sich eure Kinder wünschen!",
        },
        "choices": {"platforms": ["Instagram", "Facebook"], "address": "du", "voice": "wir", "per_week": "2", "weeks": "2"},
    },
]


def form_values(page: str) -> dict[str, str]:
    form = page[page.index('class="intake"') :]
    values = {n: unescape(v) for n, v in re.findall(r'<input type="text"[^>]*name="(\w+)" value="([^"]*)"', form)}
    values |= {n: unescape(v) for n, v in re.findall(r'<textarea[^>]*name="(\w+)"[^>]*>(.*?)</textarea>', form, re.S)}
    chosen = re.search(r"<option selected>(\w+)</option>", form)
    return values | ({"employment_type": chosen.group(1)} if chosen else {})


def choose(html: str, choices: dict) -> str:
    """Show the choices of the recorded run in the form."""
    html = re.sub(
        r'(<input type="checkbox"[^>]*value="(\w+)"[^>]*?)\s*(?:checked)?>',
        lambda m: m[1] + (" checked>" if m[2] in choices["platforms"] else ">"),
        html,
    )
    for name in ("address", "voice"):
        block = re.search(rf'<select id="{name}".*?</select>', html, re.S).group(0)
        plain = block.replace("<option selected>", "<option >")
        html = html.replace(block, plain.replace(f"<option >{choices[name]}<", f"<option selected>{choices[name]}<"))
    for name in ("per_week", "weeks"):
        html = re.sub(rf'(name="{name}"[^>]*value=")\d+', rf"\g<1>{choices[name]}", html)
    return html


def wait(client: TestClient, cid: int, done: tuple[str, ...]) -> dict:
    while (data := client.get(f"/api/campaigns/{cid}").json())["status"] not in done:
        time.sleep(0.2)
    return data


def run_scenarios(client: TestClient) -> None:
    for s in SCENARIOS:
        page = client.post("/campaigns", data={"concept": s["concept"], "description": s["description"]})
        s["id"] = int(page.url.path.rsplit("/", 1)[1])
        wait(client, s["id"], ("intake",))
        # the form is shown the way a user would leave it, so that the recorded search belongs to it
        s["values"] = form_values(client.get(f"/campaigns/{s['id']}").text) | s["form"]
        s["intake"] = {}
        for lang in ("de", "en"):
            html = client.get(f"/campaigns/{s['id']}?lang={lang}").text
            for name, value in s["form"].items():
                html = re.sub(rf'(<input type="text"[^>]*name="{name}" value=")[^"]*', lambda m, v=value: m.group(1) + v, html)
                area = rf'(<textarea[^>]*name="{name}"[^>]*>).*?(</textarea>)'
                html = re.sub(area, lambda m, v=value: m.group(1) + v + m.group(2), html, flags=re.S)
            s["intake"][lang] = html
        if s["mode"] == "audience":
            for lang in ("de", "en"):
                s["intake"][lang] = choose(s["intake"][lang], s["choices"])
            client.post(f"/campaigns/{s['id']}/start", data={"goal": s["description"], "tone": "locker"} | s["form"] | s["choices"])
            s["result"] = wait(client, s["id"], ("ready", "failed"))
            if s["result"]["status"] == "failed":
                raise SystemExit(f"Scenario audience failed:\n{s['result']['progress']}")
            continue
        lists = ("job_titles", "industries", "regions", "nice_to_have", "keywords")
        now = {k: [x.strip() for x in s["values"].get(k, "").split(",") if x.strip()] for k in lists}
        now |= {"offer_summary": s["values"]["offer_summary"], "must_have": [s["form"]["must_have"]], "radius_km": int(s["values"]["radius_km"])}
        s["assist"] = client.post(f"/api/campaigns/{s['id']}/assist", json=now | {"employment_type": s["values"].get("employment_type", "")}).json()
        client.post(f"/campaigns/{s['id']}/start", data=s["values"] | {"max_drafts": "20", "use_documents": "on"})
        s["result"] = wait(client, s["id"], ("ready", "failed"))
        if s["result"]["status"] == "failed" or not s["result"]["organisations"]:
            raise SystemExit(f"Scenario {s['mode']} failed:\n{s['result']['progress']}")


def static(html: str, lang: str, page: str) -> str:
    """Turn server links into relative file links and add the demo banner."""
    up = "" if lang == "de" else "../"
    other = f"en/{page}" if lang == "de" else f"../{page}"
    html = re.sub(r'<link rel="(?:preconnect|stylesheet)" href="https://fonts[^>]*>\n?', "", html)  # no request to third parties
    html = re.sub(r"\s*<a href=\"/settings\".*?</a>", "", html, flags=re.S)
    html = re.sub(r'href="\?lang=\w+"', f'href="{other}"', html)
    html = re.sub(r'(?:href|action)="/campaigns/(\d+)/(?:refine|label|switch)"', 'data-off="1"', html)
    html = re.sub(r'href="/api/campaigns/(\d+)/calls.csv"', rf'href="{up}calls-\1.csv" download', html)
    html = re.sub(r'href="/api/campaigns/(\d+)/posts\.(\w+)"', rf'href="{up}posts-\1.\2" download', html)
    html = re.sub(r'href="/campaigns/(\d+)/form"', r'href="form-\1.html"', html)
    html = re.sub(r'href="/campaigns/(\d+)"', r'href="results-\1.html"', html)
    html = re.sub(r'action="/campaigns/(\d+)/start"', r'action="results-\1.html" data-result="results-\1.html"', html)
    html = re.sub(r'data-assist="/api/campaigns/(\d+)/assist"', rf'data-assist="{up}assist-\1.json"', html)
    html = re.sub(r'href="/orgs/(\d+)"', r'href="match-\1.html"', html)
    html = html.replace('action="/documents"', 'data-off="1"')
    html = html.replace('href="/documents"', 'href="documents.html"').replace('href="/"', 'href="index.html"')
    html = html.replace("/static/app.css", f"{up}static/app.css").replace("/static/app.js", f"{up}static/app.js")
    html = re.sub(r'href="https?://[^"]*\.example[^"]*"', 'href="#" data-invented="1"', html)  # invented sites do not exist
    text = {
        "de": "Online-Demo mit erfundenen Firmen und aufgezeichneten Antworten eines echten Sprachmodells.",
        "en": "Online demo with invented businesses and recorded answers of a real language model.",
    }[lang]
    banner = f'<div class="demo-banner">{text} <a href="https://github.com/p2keshtidar/ReachPilot">GitHub</a></div>'
    html = re.sub(r"<body[^>]*>", lambda m: f"{m.group(0)}\n{banner}", html, count=1).replace(
        "</head>", f'<link rel="stylesheet" href="{up}static/demo.css">\n</head>'
    )
    return html.replace('<script src="', f'<script src="{up}static/demo.js"></script>\n<script src="', 1)


def write_site(client: TestClient, model: str) -> None:
    shutil.rmtree(DIST, ignore_errors=True)
    shutil.copytree(ROOT / "reachpilot/static", DIST / "static")
    for name in ("demo.js", "demo.css"):
        shutil.copy(SITE / name, DIST / "static" / name)
    (DIST / ".nojekyll").touch()
    for s in SCENARIOS:
        if s["mode"] == "audience":
            for kind in ("ics", "csv"):
                (DIST / f"posts-{s['id']}.{kind}").write_text(client.get(f"/api/campaigns/{s['id']}/posts.{kind}").text, encoding="utf-8", newline="")
            continue
        (DIST / f"assist-{s['id']}.json").write_text(json.dumps(s["assist"], ensure_ascii=False), encoding="utf-8")
        (DIST / f"calls-{s['id']}.csv").write_text(client.get(f"/api/campaigns/{s['id']}/calls.csv").text, encoding="utf-8")
    templates.env.loader = ChoiceLoader([templates.env.loader, FileSystemLoader(SITE)])
    start = FileSystemLoader(SITE).load(templates.env, "index.html")
    shown = [x | {"door": BY_ID[x["concept"]].door} for x in SCENARIOS]
    for lang in ("de", "en"):
        out = DIST if lang == "de" else DIST / "en"
        out.mkdir(exist_ok=True)
        pages = {"index.html": start.render(lang=lang, t=translator(lang), page="start", scenarios=shown, model=model)}
        pages["documents.html"] = client.get(f"/documents?lang={lang}").text
        for s in SCENARIOS:
            progress = json.dumps(s["result"]["progress"].splitlines(), ensure_ascii=False).replace("</", "<\\/")
            data = f'<script type="application/json" id="demo-progress">{progress}</script>'
            pages[f"form-{s['id']}.html"] = s["intake"][lang].replace("</main>", f"{data}</main>")
            pages[f"results-{s['id']}.html"] = client.get(f"/campaigns/{s['id']}?lang={lang}").text
            for o in s["result"]["organisations"]:
                pages[f"match-{o['id']}.html"] = client.get(f"/orgs/{o['id']}?lang={lang}").text
        for name, html in pages.items():
            (out / name).write_text(static(html, lang, name), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(_env_file=None, demo=True, db_url=f"sqlite:///{tmp}/demo.db", data_dir=tmp, fetch_delay_s=0)
        services = demo_services(settings)
        real = Settings()
        services.llm = RecordingLLM(make_llm(real)) if args.record else ReplayLLM(RECORDED)
        with TestClient(create_app(settings, services=services)) as client:
            run_scenarios(client)
            if args.record:
                name = {"ollama": real.ollama_model, "anthropic": real.anthropic_model, "openai": real.openai_model}.get(real.llm, real.llm)
                services.llm.save(RECORDED, name)
            write_site(client, json.loads(RECORDED.read_text(encoding="utf-8"))["model"])
    print(f"{sum(1 for _ in DIST.rglob('*.html'))} pages in {DIST}")


if __name__ == "__main__":
    main()
