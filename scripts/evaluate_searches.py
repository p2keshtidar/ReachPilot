"""Do the results fit the request? Runs every line of eval/searches.tsv as a real search and checks the matches the page shows first.

python scripts/evaluate_searches.py [folder for database and results] [only lines that contain this, or 1/3 for the first third]

Needs the own map file (scripts/build_places.py) and the internet. No language model is asked and nothing is sent. A match counts as right when its
name, its entry on the map, its notice or the pages of its website contain what the request asked for (last column of the file). Of a vacancy only the
title counts."""

import json
import re
import sys
import time
from pathlib import Path

from sqlmodel import Session, select

import reachpilot.agent.skim as skim_module
import reachpilot.pipeline as pipeline
from reachpilot.concepts import BY_ID, TREE
from reachpilot.db import init_db
from reachpilot.embed import fold
from reachpilot.instant import instant_profile
from reachpilot.intent import micro_goal
from reachpilot.models import Campaign, Organisation
from reachpilot.services import make_services
from reachpilot.settings import Settings
from reachpilot.sources.own_map import OwnMap
from reachpilot.start import read_everything
from reachpilot.views import campaign_view

SHOWN = 10  # what people look at
NEAR = 50  # kilometres: the town is a part of the request too. Public contracts are looked for up to twice as far


def requests(file: Path) -> list[list[str]]:
    rows = [line.rstrip("\n").split("\t") for line in file.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    return [(r + [""] * 5)[:5] for r in rows]


def goal_of(goal: str, sub: str, text: str) -> str:
    chosen = next((c.id for c in TREE if c.id.startswith(f"{goal}--") and c.micro[0] == sub), goal) if sub else goal
    return micro_goal(text, chosen)


def is_near(match: dict, regions: list[str]) -> bool:
    km = (match["place"] or {}).get("km")
    if km is None:
        return not match["city"] or any(fold(r).split()[0] in fold(match["city"]) for r in regions) or not match["title"]
    return km <= (2 * NEAR if match["occasion"] else NEAR)


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "data/evaluation")
    only = sys.argv[2] if len(sys.argv) > 2 else ""
    folder.mkdir(parents=True, exist_ok=True)
    read_everything()  # a table that somebody changes during the run belongs to the next one
    services = make_services(Settings(data_dir=str(folder), demo=False))
    own = OwnMap(Path("data/places.db"))
    services.sources["openstreetmap"] = own
    for name in ("vergabe", "ausschreibungen", "cordis"):
        services.sources[name].warm()  # the archives are downloaded once, and not while the first search is measured
    skim_module.MOST = 80  # a search in the app looks at twice as many start pages
    texts: dict[str, str] = {}
    read = pipeline._read

    def remember(cand, *args, **more):
        reading = read(cand, *args, **more)
        texts[cand.source_url] = reading.text
        return reading

    pipeline._read = remember
    part = re.fullmatch(r"(\d)/(\d)", only)
    engine = init_db(f"sqlite:///{folder}/evaluation.db")
    results = []
    with Session(engine) as s:
        for number, (goal, sub, text, needs, place) in enumerate(requests(Path("eval/searches.tsv"))):
            if number % int(part[2]) != int(part[1]) - 1 if part else only not in text:
                continue
            concept = goal_of(goal, sub, text)
            plan = BY_ID[concept]
            profile = instant_profile(text, plan.mode, concept, own.is_town, own.is_district)
            if profile is None:
                print(f"KI    {text}", flush=True)
                results.append({"text": text, "state": "model"})
                continue
            profile.regions = profile.regions or [place or "Frankfurt am Main"]
            profile.max_results = 20
            camp = Campaign(mode=plan.mode, concept=concept, description=text, profile_json=profile.model_dump_json(), status="running")
            s.add(camp)
            s.commit()
            s.refresh(camp)
            start = time.time()
            pipeline.run_campaign(s, camp.id, services)
            view = campaign_view(s, camp.id)
            hits = [o for o in view["organisations"] if not (o["fit"] or {}).get("rejected")]
            most = max((o["proof"] for o in hits), default=0)
            shown = [o for o in hits if o["proof"] == most][:SHOWN] if view["wanted"] else hits[:SHOWN]
            raw = {o.id: o.raw_json for o in s.exec(select(Organisation).where(Organisation.campaign_id == camp.id))}
            patterns = [] if needs == "-" else needs.split(";")
            right = []
            for o in shown:
                quotes = " ".join(k["evidence"] for k in (o["fit"] or {}).get("criteria", []))
                all_of_it = fold(f"{o['name']}\n{o['title'] or ''}\n{quotes}\n{raw[o['id']]}\n{texts.get(o['source_url'], '')}")
                if o["title"]:  # somewhere in its text every vacancy names a computer: what it is called decides
                    all_of_it = fold(o["title"])
                right.append(all(re.search(p, all_of_it) for p in patterns) and is_near(o, profile.regions))
            proofs = [[k["evidence"] for k in (o["fit"] or {}).get("criteria", [])] for o in shown]
            row = {
                "text": text,
                "goal": concept,
                "kinds": profile.industries or profile.job_titles,
                "must": profile.must_have,
                "seconds": round(time.time() - start),
                "hits": len(hits),
                "proven": sum(o["proof"] == 2 for o in hits) if view["wanted"] else len(hits),
                "shown": len(shown),
                "right": sum(right),
                "top": [[o["name"], ok, (o["place"] or {}).get("km"), quotes] for o, ok, quotes in zip(shown, right, proofs, strict=True)],
                "log": [x for x in view["progress"].splitlines() if re.search("Fehler|Wenig|Treffer", x)],
            }
            results.append(row)
            mark = "ok  " if shown and sum(right) >= 0.8 * len(shown) else "LEER" if not shown else "PRÜF"
            print(
                f"{mark} {sum(right):2}/{len(shown):2} | belegt {row['proven']:2} von {len(hits):3} | {row['seconds']:2}s | {text} -> {row['kinds']} "
                f"{profile.must_have}",
                flush=True,
            )
            print("       " + "; ".join(f"{'' if ok else '✗ '}{o['name'][:30]}" for o, ok in list(zip(shown, right, strict=True))[:6]), flush=True)
            (folder / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    done = [r for r in results if "shown" in r]
    right, all_shown = sum(r["right"] for r in done), sum(r["shown"] for r in done)
    print(f"\n{len(done)} searches, {sum(r['shown'] > 0 for r in done)} with matches, {right} of {all_shown} right")


if __name__ == "__main__":
    main()
