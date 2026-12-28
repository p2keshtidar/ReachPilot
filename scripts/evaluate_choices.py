"""Does every answer in the form act on the search? For every goal some buttons are pressed, then the search runs for real.

python scripts/evaluate_choices.py [folder for database and results] [only goals that contain this] [1/3 for the first third of them] [seed]

Needs the own map file (scripts/build_places.py) and the internet. No language model is asked and nothing is sent. Counted are the matches the page
shows first: how many of them show what was chosen, on the map or with a quote from their website. Read the quotes in results.json as well."""

import json
import random
import sys
import time
from pathlib import Path

from sqlmodel import Session

import reachpilot.agent.skim as skim_module
import reachpilot.pipeline as pipeline
from reachpilot.choices import defaults, questions_of, state_of
from reachpilot.concepts import TREE, Concept
from reachpilot.db import init_db
from reachpilot.intake import filled
from reachpilot.models import Campaign, Organisation
from reachpilot.profile import DEFAULT_RADIUS, TargetProfile, from_goal
from reachpilot.services import make_services
from reachpilot.settings import Settings
from reachpilot.sources.own_map import Area, OwnMap
from reachpilot.start import read_everything
from reachpilot.views import campaign_view

TOWNS = ("Frankfurt am Main", "Leipzig", "Hannover", "Köln", "Stuttgart", "Münster", "Kassel", "Nürnberg", "Bremen", "Mannheim")
SHOWN = 10
WISHES = ("all", "any", "one", "nice")


def opened(plan: Concept, town: str) -> TargetProfile:
    """The form of a goal as somebody opens it who has typed the town only."""
    said = f"{plan.goal[0]}: {plan.micro[0]}" if plan.micro[0] else plan.goal[0]
    return TargetProfile(
        mode=plan.mode,
        concept=plan.id,
        offer_summary=f"{said} in {town}",
        industries=defaults(plan.id, plan.mode),
        must_have=plan.must,
        nice_to_have=plan.nice,
        exclusions=plan.no,
        regions=[town],
        radius_km=plan.radius or DEFAULT_RADIUS.get(plan.mode, 25),
        employment_type=plan.employment,
        max_results=20,
        max_drafts=0,
        use_documents=False,
        **from_goal(plan),
    )


def presses(plan: Concept, dice: random.Random) -> list[dict[str, list[str]]]:
    """Which buttons to press, two tries for each goal: an answer to one question, answers to two questions at once, or another kind of place."""
    asked = [q for q in questions_of(plan.id) if q.how in WISHES]
    kinds = [q for q in questions_of(plan.id) if q.how == "kind"]
    first = {kinds[0].key: [dice.choice(kinds[0].choices).word]} if kinds and not defaults(plan.id, plan.mode) else {}
    one = {q.key: [dice.choice(q.choices).word] for q in asked}
    out = [first | {key: words} for key, words in one.items()]
    if len(one) > 1:
        out.append(first | dict(list(one.items())[:2]))
    if kinds and defaults(plan.id, plan.mode):
        out.append({kinds[0].key: [dice.choice(kinds[0].choices).word]})
    return dice.sample(out, min(len(out), 2))


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "data/evaluation")
    only, part, seed = (sys.argv[2:] + ["", "1/1", "1"][len(sys.argv[2:]) :])[:3]
    this, parts = map(int, part.split("/"))
    folder.mkdir(parents=True, exist_ok=True)
    read_everything()  # a table that somebody changes during the run belongs to the next one
    services = make_services(Settings(data_dir=str(folder), demo=False))
    services.sources["openstreetmap"] = OwnMap(Path("data/places.db"))
    for name in ("vergabe", "ausschreibungen", "cordis"):
        services.sources[name].warm()  # the archives are downloaded once, and not while the first search is measured
    skim_module.MOST = 80  # a search in the app looks at twice as many start pages
    engine, results = init_db(f"sqlite:///{folder}/evaluation.db"), []
    goals = [c for c in TREE if c.mode != "audience" and (c.mode != "job_application" or c.from_map) and only in c.id]
    with Session(engine) as s:
        for number, plan in enumerate(goals):
            if number % parts != this - 1:
                continue
            dice = random.Random(f"{seed} {plan.id}")
            for pressed in presses(plan, dice):
                before = opened(plan, dice.choice(TOWNS))
                state = state_of(before)
                given = {k: v for k, v in state.chosen.items() if v}  # what is ticked when the form opens
                given |= {"offer_summary": [before.offer_summary], "industries": [", ".join(state.kinds)], "regions": before.regions, **pressed}
                given |= {"nice_to_have": [", ".join(plan.nice)], "exclusions": [", ".join(plan.no)]}
                profile = filled(before, given)
                camp = Campaign(mode=plan.mode, concept=plan.id, description=before.offer_summary, status="running")
                camp.profile_json = profile.model_dump_json()
                s.add(camp)
                s.commit()
                s.refresh(camp)
                start = time.time()
                pipeline.run_campaign(s, camp.id, services)
                hits = [o for o in campaign_view(s, camp.id)["organisations"] if not (o["fit"] or {}).get("rejected")]
                wanted = {w for words in pressed.values() for w in words if w not in profile.industries}
                kinds = [w for words in pressed.values() for w in words if w in profile.industries]
                shown = []
                for o in hits[:SHOWN]:
                    checks = [k for k in (o["fit"] or {}).get("criteria", []) if k["text"] in wanted or not wanted]
                    nice = [k for k in (o["fit"] or {}).get("nice", []) if k["text"] in wanted]
                    met = [k for k in [*checks, *nice] if k["verdict"] == "yes"]
                    asked = [k["verdict"] == "yes" for k in (o["fit"] or {}).get("criteria", []) if k["text"] in kinds]  # it has to say so itself
                    on_map = o["source"] != "openstreetmap" or Area([("", 0, 0.0, 0.0, s.get(Organisation, o["id"]).raw_json)]).of(kinds)
                    shown.append(
                        {
                            "name": o["name"],
                            "km": (o["place"] or {}).get("km"),
                            "all": len(met) >= len(wanted) and (not kinds or bool(any(asked) if asked else on_map)),
                            "quotes": [k["evidence"] for k in met],
                        }
                    )
                row = {
                    "goal": plan.id,
                    "pressed": [w for words in pressed.values() for w in words],
                    "town": before.regions[0],
                    "kinds": profile.industries,
                }
                row |= {"must": profile.must_have, "seconds": round(time.time() - start), "hits": len(hits), "shown": shown}
                results.append(row)
                good = sum(x["all"] for x in shown)
                print(
                    f"{good:2}/{len(shown):2} von {len(hits):3} | {row['seconds']:2}s | {plan.id.split('-', 2)[2]} | {row['pressed']} {row['town']}",
                    flush=True,
                )
                (folder / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    all_shown = sum(len(r["shown"]) for r in results)
    print(f"\n{len(results)} searches, {sum(x['all'] for r in results for x in r['shown'])} of {all_shown} matches show what was chosen")


if __name__ == "__main__":
    main()
