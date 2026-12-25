"""Builds the static online demo in dist/ from recorded answers of a real model.

python scripts/build_demo.py            uses demo_site/recorded.json, no model needed (this runs on GitHub)
python scripts/build_demo.py --record   asks the model from .env again and saves its answers first
python scripts/build_demo.py --missing  asks it only for answers that are not recorded yet, and drops those nobody needs any more
"""

import argparse
import json
import re
import shutil
import sys
import tempfile
import time
from datetime import date
from html import unescape
from pathlib import Path

from fastapi.testclient import TestClient
from jinja2 import ChoiceLoader, FileSystemLoader

from reachpilot.app import create_app
from reachpilot.concepts import BY_ID, TREE
from reachpilot.demo import demo_services
from reachpilot.i18n import translator
from reachpilot.intent import for_browser
from reachpilot.llm import make_llm
from reachpilot.llm.replay import RecordingLLM, ReplayLLM
from reachpilot.said import speaker
from reachpilot.settings import Settings
from reachpilot.spots import TRADES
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
    {  # an invented painter's business: its profile comes from its invented website, the companies from the invented open data
        "mode": "sales",
        "concept": "firms-company-nachunternehmer-werden",
        "offer": 1,
        "title": {"de": "Für eine Firma, mit Anlass", "en": "For a company, with an occasion"},
        "description": "Ein Malerbetrieb sucht im Raum Frankfurt Baufirmen, die gerade einen großen Auftrag gewonnen haben.",
        "website": "malerbetrieb-buntwerk.example",
        "form": {},
        "choices": {"where": "1", "sources": ["awards"]},
    },
    {  # the same company on LinkedIn: good paragraphs of its own articles become posts
        "mode": "audience",
        "concept": "people-company-kunden-ueber-linkedin-gewinnen",
        "title": {"de": "Beiträge aus eigenen Artikeln", "en": "Posts from your own articles"},
        "description": "Der Malerbetrieb möchte mit Wissen über Fassaden auffallen.",
        "website": "malerbetrieb-buntwerk.example",
        "form": {},
        "choices": {"platforms": ["LinkedIn"], "address": "Sie", "voice": "wir", "per_week": "2", "weeks": "3"},
    },
]
FIRM = len(SCENARIOS) - 1  # number of the example with the company, its posts follow


def form_values(page: str) -> dict[str, str]:
    form = page[page.index('class="intake"') :]
    values = {n: unescape(v) for n, v in re.findall(r'<input type="text"[^>]*?name="(\w+)"[^>]*? value="([^"]*)"', form)}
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
    limit = time.monotonic() + (60 if len(sys.argv) < 2 else 600)
    while (data := client.get(f"/api/campaigns/{cid}").json())["status"] not in done:
        if data["status"] == "failed" or time.monotonic() > limit:  # most often an answer that is not recorded yet
            raise RuntimeError(f"Search {cid} did not finish, try --missing: {data['progress'][-300:]}")
        time.sleep(0.2)
    return data


def run_scenarios(client: TestClient) -> None:
    client.put("/api/me", json=ME)
    firm = 0
    for s in SCENARIOS:
        if "website" in s:
            firm = firm or client.post("/api/firms", json={"website": s["website"]}).json()["id"]
            way = "people" if s["mode"] == "audience" else "firms"
            page = client.post(f"/firm/{firm}/start", data={"offer": s.get("offer", 0), "way": way, "region": "Frankfurt am Main", "radius": "50"})
        else:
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
            asked = s["values"] if "website" in s else {"goal": s["description"], "tone": "locker"} | s["form"]
            client.post(f"/campaigns/{s['id']}/start", data=asked | s["choices"])
            s["result"] = wait(client, s["id"], ("ready", "failed"))
            if s["result"]["status"] == "failed":
                raise SystemExit(f"Scenario audience failed:\n{s['result']['progress']}")
            continue
        lists = ("job_titles", "industries", "regions", "nice_to_have", "keywords")
        now = {k: [x.strip() for x in s["values"].get(k, "").split(",") if x.strip()] for k in lists}
        now |= {"offer_summary": s["values"]["offer_summary"], "radius_km": int(s["values"]["radius_km"])}
        now["must_have"] = [s["form"]["must_have"]] if "must_have" in s["form"] else []
        s["assist"] = client.post(f"/api/campaigns/{s['id']}/assist", json=now | {"employment_type": s["values"].get("employment_type", "")}).json()
        if "website" in s:  # counted while the form is filled in, and shown again in the demo
            s["counts"] = client.post(f"/api/campaigns/{s['id']}/places", json={k: now[k] for k in ("regions", "radius_km")}).json()
            for lang in ("de", "en"):
                s["intake"][lang] = re.sub(r'(name="sources" value="awards" )', r"\1checked ", s["intake"][lang])
        client.post(f"/campaigns/{s['id']}/start", data=s["values"] | {"max_drafts": "20", "use_documents": "on"} | s.get("choices", {}))
        s["result"] = wait(client, s["id"], ("ready", "failed"))
        if board := client.app.state.services.live.get(s["id"]):
            s["live"] = board.view()
        if s["result"]["status"] == "failed" or not s["result"]["organisations"]:
            raise SystemExit(f"Scenario {s['mode']} failed:\n{s['result']['progress']}")


ME = {"name": "Alex Demo", "street": "Musterstraße 1", "postcode": "60311", "city": "Frankfurt am Main", "phone": "069 90009 000"}
REPLIES = {
    "job_application": "Vielen Dank für Ihre Bewerbung. Wir möchten Sie gern kennenlernen. Passt Ihnen Donnerstag, der 14. Januar, um 15 Uhr? "
    "Bitte bringen Sie Ihre Zeugnisse mit.",
    "sales": "Guten Tag, das klingt interessant. Was kostet das System im Monat, und können wir es vorher testen?",
    "inquiry": "Gern! Unser Nebenraum kostet 180 € am Abend, das Menü 34,50 € pro Person. Wie viele Gäste erwarten Sie genau?",
}


ANSWERS = [  # to the party search, so that the page with all replies has something to compare
    "Guten Tag, gern! Unser Nebenraum kostet 120 € am Abend, das Menü 33 € pro Person. Der 11. Dezember wäre noch frei.",
    "Hallo, für Ihre Feier bieten wir ein Buffet für 41 € pro Person an, der Raum kostet nichts extra. Wir erheben 200 € Kaution. "
    "Wie viele von Ihnen essen vegetarisch?",
    "Guten Tag, leider sind wir im Dezember schon ausgebucht.",
]


def use_the_desk(client: TestClient) -> None:
    """A little history, so that "Today" has something to show."""
    party = next(s for s in SCENARIOS if s["mode"] == "inquiry")["result"]["organisations"]
    for o, text in zip(party, ANSWERS, strict=False):
        client.post(f"/api/orgs/{o['id']}/reply", json={"text": text})
        client.put(f"/api/orgs/{o['id']}/track", json={"due": ""})
    client.put("/api/me", json=ME)
    sales = next(s for s in SCENARIOS if s["mode"] == "sales")["result"]["organisations"]
    client.put(f"/api/orgs/{sales[0]['id']}/track", json={"state": "contacted", "via": "letter"})
    client.put(f"/api/orgs/{sales[0]['id']}/track", json={"due": date.today().isoformat()})
    client.post(f"/api/orgs/{sales[1]['id']}/call", json={"outcome": "interested", "note": "Möchte die Preise sehen"})
    found = [o["id"] for o in SCENARIOS[FIRM - 1]["result"]["organisations"]]
    for key in ("find", "notice", "connect"):
        client.post(f"/api/orgs/{found[0]}/step", json={"key": key})
    client.put(f"/api/orgs/{found[0]}/track", json={"due": date.today().isoformat()})
    for i in found[1:3]:
        client.put(f"/api/orgs/{i}/track", json={"state": "contacted", "via": "letter"})
    client.post(f"/api/orgs/{found[1]}/consent", json={"words": "Ja, rufen Sie mich gern an.", "way": "Telefon"})


PAGES = [  # address on the server -> file in the demo
    (r"/", "index.html"),
    (r"/today", "today.html"),
    (r"/documents", "documents.html"),
    (r"/numbers", "numbers.html"),
    (r"/firm(?:/\d+)?", "firm.html"),
    (r"/firm/\d+/start", f"form-{FIRM}.html"),
    (r"/campaigns/(\d+)", r"results-\1.html"),
    (r"/campaigns/(\d+)/form", r"form-\1.html"),
    (r"/campaigns/(\d+)/answers", r"answers-\1.html"),
    (r"/campaigns/(\d+)/start", r"results-\1.html"),
    (r"/audience", "audience.html"),
    (r"/ways", "ways.html"),
    (r"/spot", "spot-cafe.html"),
    (r"/campaigns/(\d+)/tour", r"tour-\1.html"),
    (r"/campaigns/(\d+)/city(?:\?.*)?", r"city-\1.html"),
    (r"/campaigns/(\d+)/(letters|calls)", r"\2-\1.html"),
    (r"/campaigns/(\d+)/calls\?skip=.*", r"calls-\1.html"),
    (r"/orgs/(\d+)", r"match-\1.html"),
    (r"/orgs/(\d+)/letter", r"letter-\1.html"),
]
FILES = [
    (r"/static/([^?]*)(?:\?.*)?", r"static/\1"),
    (r"/api/campaigns/(\d+)/calls\.csv", r"calls-\1.csv"),
    (r"/api/campaigns/(\d+)/matches\.csv", r"matches-\1.csv"),
    (r"/api/campaigns/(\d+)/posts\.(\w+)", r"posts-\1.\2"),
    (r"/api/campaigns/(\d+)/assist", r"assist-\1.json"),
    (r"/api/campaigns/(\d+)/places", r"places-\1.json"),
    (r"/api/crm\.csv", "crm.csv"),
    (r"/campaigns/(\d+)/tour\.gpx(?:\?.*)?", r"tour-\1.gpx"),
    (r"/api/orgs/(\d+)/letter\.docx", r"letter-\1.docx"),
]


def static(html: str, lang: str, page: str) -> str:
    """Turn server links into relative file links and add the demo banner."""
    up = "" if lang == "de" else "../"
    other = f"en/{page}" if lang == "de" else f"../{page}"
    search = re.search(r"(?:results|compare)-(\d+)", page)

    def link(m: re.Match) -> str:
        attribute, url, anchor = m[1], unescape(m[2]), m[3] or ""
        if "lang=" in url:
            return f'{attribute}="{other}"'
        if attribute == "action" and url.endswith("/tour"):
            return 'data-off="action"'  # another order has to be calculated
        if url == "/compare" and search:
            return f'{attribute}="compare-{search[1]}.html"'
        for rules, start in ((PAGES, ""), (FILES, up)):
            for pattern, target in rules:
                if re.fullmatch(pattern, url):
                    return f'{attribute}="{start}{re.sub(pattern, target, url)}{anchor}"' + (
                        " download" if url.startswith("/api") and attribute == "href" else ""
                    )
        return f'data-off="{attribute}"'  # needs the server

    html = re.sub(r'\s*<a href="/settings[^"]*".*?</a>', "", html, flags=re.S)
    html = re.sub(r'(action="(/campaigns/\d+/start)")', r'\1 data-result="\2"', html)
    html = re.sub(r'\b(href|src|action|data-assist|data-places|data-result)="(/[^"#]*)(#[^"]*)?"', link, html)
    html = re.sub(r'\s*<a href="/train[^"]*".*?</a>', "", html, flags=re.S)  # needs the language model
    html = re.sub(r'"ask": "[^"]*"', '"ask": ""', html)
    html = re.sub(r'(<form class="spot-form") action="[^"]*"', r"\1", html)
    html = html.replace("/api/city/{x}/{y}", f"{up}city/{{x}}-{{y}}.json")
    html = re.sub(r'"href": "/orgs/(\d+)"', r'"href": "match-\1.html"', html)
    html = re.sub(r'href="https?://[^"]*\.example[^"]*"', 'href="#" data-invented="1"', html)  # invented sites do not exist
    text = {
        "de": "Online-Demo mit erfundenen Firmen und aufgezeichneten Antworten eines echten Sprachmodells.",
        "en": "Online demo with invented businesses and recorded answers of a real language model.",
    }[lang]
    banner = f'<div class="demo-banner">{text} <a href="https://github.com/p2keshtidar/ReachPilot">GitHub</a></div>'
    html = re.sub(r"<body[^>]*>", lambda m: f"{m.group(0)}\n{banner}", html, count=1)
    ours = f'<link rel="stylesheet" href="{up}static/demo.css">\n'
    if 'class="sheet' not in html:  # letters are only for looking and printing
        ours += "".join(f'<script src="{up}static/{name}.js"></script>\n' for name in ("goals", "demo"))
    return html.replace("</head>", f"{ours}</head>")


def write_site(client: TestClient, model: str) -> None:
    shutil.rmtree(DIST, ignore_errors=True)
    shutil.copytree(ROOT / "reachpilot/static", DIST / "static")
    for name in ("demo.js", "goals.js", "demo.css"):
        shutil.copy(SITE / name, DIST / "static" / name)
    finder = for_browser()
    (DIST / "static/goals.json").write_text(json.dumps(finder, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (DIST / ".nojekyll").touch()
    (DIST / "city").mkdir()
    small = client.app.state.services.city
    for name in small.only:
        (DIST / f"city/{name}.json").write_bytes(small.square(*map(int, name.split("-"))))
    with (DIST / "static/demo.js").open("a", encoding="utf-8") as script:
        script.write(f"window.demoSquares = {json.dumps(sorted(small.only))};\n")
    use_the_desk(client)
    for s in SCENARIOS:
        api = f"/api/campaigns/{s['id']}"
        if s["mode"] == "audience":
            for kind in ("ics", "csv"):
                (DIST / f"posts-{s['id']}.{kind}").write_text(client.get(f"{api}/posts.{kind}").text, encoding="utf-8", newline="")
            continue
        (DIST / f"assist-{s['id']}.json").write_text(json.dumps(s["assist"], ensure_ascii=False), encoding="utf-8")
        if "counts" in s:
            (DIST / f"places-{s['id']}.json").write_text(json.dumps(s["counts"]), encoding="utf-8")
        for kind in ("calls", "matches"):
            (DIST / f"{kind}-{s['id']}.csv").write_text(client.get(f"{api}/{kind}.csv").text, encoding="utf-8")
        if "website" not in s:  # the reply of the other sales example is enough
            last = s["result"]["organisations"][-1]["id"]
            answer = client.post(f"/api/orgs/{last}/reply", json={"text": REPLIES[s["mode"]]}).json()
            client.put(f"/api/orgs/{last}/track", json={"state": "open", "due": ""})
            (DIST / f"reply-{s['mode']}.json").write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
        way = client.get(f"/campaigns/{s['id']}/tour.gpx")
        if way.status_code == 200:
            (DIST / f"tour-{s['id']}.gpx").write_text(way.text, encoding="utf-8")
        for o in s["result"]["organisations"]:
            word = client.get(f"/api/orgs/{o['id']}/letter.docx")
            if word.status_code == 200:
                (DIST / f"letter-{o['id']}.docx").write_bytes(word.content)
    (DIST / "crm.csv").write_text(client.get("/api/crm.csv").text, encoding="utf-8")
    templates.env.loader = ChoiceLoader([templates.env.loader, FileSystemLoader(SITE)])
    shown = [x | {"door": BY_ID[x["concept"]].door} for x in SCENARIOS]
    forms = {s["mode"]: f"form-{s['id']}.html" for s in SCENARIOS if "website" not in s}
    forms |= {"company": f"form-{FIRM}.html", "posts": f"form-{FIRM + 1}.html"}
    with_reason = [c.id for c in TREE if set(c.sources) - {"map"}]
    modes = {c.id: "company" if c.id in with_reason else "posts" if c.plan == "selling" else c.mode for c in TREE}
    goals = json.dumps({"pages": forms, "modes": modes}, separators=(",", ":"))
    for lang in ("de", "en"):
        out = DIST if lang == "de" else DIST / "en"
        out.mkdir(exist_ok=True)

        def page(url: str, lang: str = lang) -> str:
            r = client.get(f"{url}{'&' if '?' in url else '?'}lang={lang}")
            return r.text if r.status_code == 200 else ""

        examples = templates.env.get_template("examples.html").render(lang=lang, scenarios=shown, model=model)
        start = re.sub(r'<p class="big-things">.*?</p>', "", page("/"), flags=re.S)
        start = re.sub(r'<section class="for-firm">.*?</section>', "", start, flags=re.S)
        start = re.sub(r'<section id="previous">.*?</section>', lambda m, x=examples: x, start, flags=re.S)
        start = start.replace("</main>", f'<script type="application/json" id="demo-pages">{goals}</script></main>')
        pages = {"index.html": start, "today.html": page("/today"), "documents.html": page("/documents")}
        pages["audience.html"] = page("/audience?text=Wir+er%C3%B6ffnen+in+Frankfurt+ein+Caf%C3%A9+mit+Spielecke&place=Frankfurt+am+Main")
        pages |= {"ways.html": page("/ways"), "numbers.html": page("/numbers"), "firm.html": page("/firm/1")}
        for trade in TRADES:
            pages[f"spot-{trade}.html"] = page(f"/spot?trade={trade}&place=Frankfurt+am+Main")
        for s in SCENARIOS:
            progress = json.dumps(speaker(lang)(s["result"]["progress"]).splitlines(), ensure_ascii=False).replace("</", "<\\/")
            data = f'<script type="application/json" id="demo-progress">{progress}</script>'
            if s["mode"] != "audience":  # the moving radar replays what this search really did
                own = speaker(lang)
                dots = [d | ({"reason": own(d["reason"])} if d.get("reason") else {}) for d in s["live"]["dots"]]
                board = json.dumps(s["live"] | {"dots": dots}, ensure_ascii=False).replace("</", "<\\/")
                view = {"id": s["id"], "profile": {"thorough": False}, "progress": ""}
                stage = templates.env.get_template("_parts.html").module.stage(view, translator(lang))
                data += f'<script type="application/json" id="demo-live">{board}</script><template id="demo-stage">{stage}</template>'
            pages[f"form-{s['id']}.html"] = s["intake"][lang].replace("</main>", f"{data}</main>")
            pages[f"results-{s['id']}.html"] = page(f"/campaigns/{s['id']}")
            if s["mode"] == "audience":
                continue
            ids = [o["id"] for o in s["result"]["organisations"]]
            pages[f"compare-{s['id']}.html"] = page("/compare?" + "&".join(f"id={i}" for i in ids) + "&all=1")
            if s["mode"] != "audience":
                pages[f"answers-{s['id']}.html"] = page(f"/campaigns/{s['id']}/answers")
            pages[f"tour-{s['id']}.html"] = page(f"/campaigns/{s['id']}/tour")
            pages[f"city-{s['id']}.html"] = page(f"/campaigns/{s['id']}/city")
            pages[f"letters-{s['id']}.html"] = page(f"/campaigns/{s['id']}/letters")
            pages[f"calls-{s['id']}.html"] = page(f"/campaigns/{s['id']}/calls")
            for i in ids:
                match = page(f"/orgs/{i}").replace(
                    'maxlength="20000" required></textarea>', f'maxlength="20000" required>{REPLIES[s["mode"]]}</textarea>'
                )
                pages |= {f"match-{i}.html": match, f"letter-{i}.html": page(f"/orgs/{i}/letter")}
        for name, html in pages.items():
            if html:
                shown_page = static(html, lang, name)
                for link in set(re.findall(r'href="(city-\d+\.html)"', shown_page)) - pages.keys() | {k for k, v in pages.items() if not v}:
                    shown_page = shown_page.replace(f'href="{link}"', 'data-off="href"')  # its matches lie outside the small 3D town
                (out / name).write_text(shown_page, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--missing", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(_env_file=None, demo=True, db_url=f"sqlite:///{tmp}/demo.db", data_dir=tmp, fetch_delay_s=0)
        services = demo_services(settings)
        real = Settings()
        known = json.loads(RECORDED.read_text(encoding="utf-8"))["answers"] if args.missing else None
        services.llm = RecordingLLM(make_llm(real), known) if args.record or args.missing else ReplayLLM(RECORDED)
        with TestClient(create_app(settings, services=services)) as client:
            run_scenarios(client)
            if args.record or args.missing:
                name = {"ollama": real.ollama_model, "anthropic": real.anthropic_model, "openai": real.openai_model}.get(real.llm, real.llm)
                services.llm.save(RECORDED, name)
            write_site(client, json.loads(RECORDED.read_text(encoding="utf-8"))["model"])
    print(f"{sum(1 for _ in DIST.rglob('*.html'))} pages in {DIST}")


if __name__ == "__main__":
    main()
