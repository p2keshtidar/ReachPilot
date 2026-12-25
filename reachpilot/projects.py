"""One big undertaking, several searches: a wedding needs a place, food, photos and flowers. See projects.txt.

Each part is an ordinary search with its own page. This module only recognises the undertaking, fills the requests and starts them."""

import re
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel
from sqlmodel import Session, select

from reachpilot.audience import audiences
from reachpilot.concepts import get
from reachpilot.embed import fold
from reachpilot.instant import instant_profile
from reachpilot.models import Campaign, Entry, FitResult, Organisation, Post, Project, Score, Track


class Part(BaseModel):
    concept: str
    title: tuple[str, str]
    request: str


class Kind(BaseModel):
    id: str
    title: tuple[str, str]
    words: list[str]
    parts: list[Part] = []


@lru_cache(maxsize=1)
def kinds() -> dict[str, Kind]:
    out: dict[str, Kind] = {}
    for line in (Path(__file__).parent / "projects.txt").read_text(encoding="utf-8").splitlines():
        cells = [x.strip() for x in line.lstrip("= ").split("|")]
        if line.startswith("="):
            now = out[cells[0]] = Kind(id=cells[0], title=(cells[1], cells[2]), words=[fold(w.strip()) for w in cells[3].split(",")])
        elif line.strip() and not line.startswith("#"):
            now.parts.append(Part(concept=f"firms-{cells[0]}", title=(cells[1], cells[2]), request=cells[3]))
    return out


def recognise(text: str) -> Kind | None:
    """'Wir heiraten im Juni in Potsdam': all words of one phrase are there, and the sentence does not ask for a single thing."""
    low = set(re.findall(r"[a-z0-9]+", fold(text)))
    if low & {"suche", "suchen", "sucht", "brauche", "brauchen", "need", "looking"}:  # "Wir heiraten und suchen einen Fotografen" is one search
        return None
    return next((k for k in kinds().values() if any(set(phrase.split()) <= low for phrase in k.words)), None)


def request(part: Part, place: str, people: int = 0, when: str = "") -> str:
    """The sentence of one part with place, size and date. What is not known leaves no gap."""
    text = part.request.replace("{in}", f"in {place}").replace("{fuer}", f"für {people} Personen" if people else "")
    text = text.replace(" {am}.", f". Zeitraum: {when}." if when else ".").replace("{am}", "")
    return re.sub(r"\s+([.,])", r"\1", re.sub(r"\s{2,}", " ", text)).strip()


def begin(session: Session, kind: Kind, chosen: list[int], place: str, km: int, people: int = 0, when: str = "", documents: bool = False) -> Project:
    project = Project(kind=kind.id, title=kind.title[0], place=place)
    session.add(project)
    session.commit()
    session.refresh(project)
    for i in chosen:
        part = kind.parts[i]
        mode, said = get(part.concept).mode, request(part, place, people, when)
        profile = instant_profile(said, mode, part.concept, lambda name: name == place)
        if profile is None:
            continue
        if part.title[1] != "Venue":  # only a room has to be big enough
            profile.must_have = [x for x in profile.must_have if not x.startswith("Platz für")]
        profile = profile.model_copy(update={"regions": [place], "radius_km": km, "max_results": 10, "use_documents": documents})
        camp = Campaign(mode=mode, concept=part.concept, description=said, profile_json=profile.model_dump_json(), status="running")
        camp.project_id = project.id
        session.add(camp)
    session.commit()
    return project


def _headed(project: Project, camp: Campaign) -> tuple[str, str]:
    """In a campaign every part names its audience, elsewhere its goal."""
    if project.kind != "campaign":
        return get(camp.concept, camp.mode).title
    german = camp.description.split(": ", 1)[0]
    if german == "Orte für den Aushang":
        return german, "Places for the notice"
    return next((a.name for a in audiences() if a.name[0] == german), (german, german))


def _plan(session: Session, camp: Campaign) -> dict:
    """A posting plan as a part of a campaign: how many texts, for which places, and the next ones."""
    posts = list(session.exec(select(Post).where(Post.campaign_id == camp.id).order_by(Post.day, Post.id)))
    title = next((a.name for a in audiences() if camp.description.startswith(f"{a.name[0]}: ")), get(camp.concept, camp.mode).title)
    return {
        "id": camp.id,
        "title": title,
        "status": "running" if camp.status in ("running", "drafting") else camp.status,
        "words": "Zeitung Werbeagentur",
        "posts": len(posts),
        "platforms": list(dict.fromkeys(p.platform for p in posts)),
        "matches": len(posts),
        "best": [{"id": x.id, "name": f"{x.day[8:]}.{x.day[5:7]}. {x.topic}"} for x in {p.day: p for p in reversed(posts)}.values()][::-1][:3],
        "contacted": 0,
        "replies": 0,
        "done": bool(posts) and all(p.status == "published" for p in posts),
    }


def overview(session: Session, project: Project) -> dict:
    """Every part with its state, how many matches, and the best three."""
    names = {p.concept: p.title for p in kinds()[project.kind].parts} if project.kind in kinds() else {}
    parts = []
    for camp in session.exec(select(Campaign).where(Campaign.project_id == project.id).order_by(Campaign.id)):
        if camp.mode == "audience":
            parts.append(_plan(session, camp))
            continue
        rows = session.exec(
            select(Organisation, Score, FitResult)
            .join(Score, Score.organisation_id == Organisation.id)
            .join(FitResult, FitResult.organisation_id == Organisation.id, isouter=True)
            .where(Organisation.campaign_id == camp.id)
            .order_by(Score.value.desc())
        ).all()
        hits = [o for o, _, fit in rows if not (fit and '"rejected":true' in fit.data_json)]
        ids = [o.id for o in hits]
        states = [t.state for t in session.exec(select(Track).where(Track.organisation_id.in_(ids)))]
        replies = {e.organisation_id for e in session.exec(select(Entry).where(Entry.organisation_id.in_(ids), Entry.kind == "reply"))}
        parts.append(
            {
                "id": camp.id,
                "title": names.get(camp.concept) or _headed(project, camp),
                "status": camp.status,
                "words": " ".join(get(camp.concept, camp.mode).industries),
                "matches": len(hits),
                "best": [{"id": o.id, "name": o.name} for o in hits[:3]],
                "contacted": sum(s != "open" for s in states),
                "replies": len(replies),
                "done": "won" in states,
            }
        )
    return {"parts": parts, "done": sum(p["done"] for p in parts), "running": any(p["status"] in ("new", "running") for p in parts)}
