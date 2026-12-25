"""Public job board of the Bundesagentur für Arbeit (no scraping, public REST API)."""

import base64

import httpx

from reachpilot.embed import fold
from reachpilot.geo import km_between, place_from
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import AGENCY_WISH, Candidate

HEADERS = {"X-API-Key": "jobboerse-jobsuche"}
WORKING_TIME = {"vollzeit": "vz", "teilzeit": "tz", "minijob": "mj"}
HOURS = {"arbeitszeitVollzeit": "Vollzeit", "arbeitszeitTeilzeit": "Teilzeit", "istGeringfuegigeBeschaeftigung": "Minijob"}
OFFER_KIND = {"praktikum": "34", "ausbildung": "4"}
MAX_TITLES, MAX_REGIONS, MAX_KEYWORDS, MAX_SKILLS, PAGES = 4, 3, 3, 2, 3
FEW_ENOUGH = {"werkstudent": "Werkstudent", "praktikum": "Praktikum"}  # kinds of jobs of which every single one near a town can be looked at


def _clean(text: str | None) -> str:
    return (text or "").replace("\ufffd", "").strip()


def _workplace(job: dict, centre: dict | None, region: str) -> tuple[str, dict]:
    """Town and position of the workplace nearest to the searched one: a posting can list twenty towns, and the first may be far away."""
    spots = job.get("stellenlokationen") or []
    placed = [s for s in spots if s.get("breite") and s.get("laenge")]
    if not centre or not placed:
        return ((spots[0].get("adresse") or {}).get("ort") or "" if spots else ""), {}
    lat, lon = centre["lat"], centre["lon"]
    best = min(placed, key=lambda s: km_between(lat, lon, s["breite"], s["laenge"]))
    return (best.get("adresse") or {}).get("ort") or "", place_from((lat, lon), (best["breite"], best["laenge"]), region)


class BAJobSource:
    name = "arbeitsagentur"
    BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
    URL = f"{BASE}/pc/v6/jobs"
    DETAIL_API = f"{BASE}/pc/v4/jobdetails/"
    DETAIL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def _queries(self, profile: TargetProfile) -> list[dict]:
        """One request per wanted title (plus the main keywords) and place, so no wish depends on a single phrase."""
        kind = fold(profile.employment_type)
        titles = profile.job_titles[:MAX_TITLES]
        words = titles + [k for k in profile.keywords[:MAX_KEYWORDS] + profile.industries[:2] if titles and profile.employment_type]
        words = words or profile.keywords[:1] or [profile.offer_summary]
        skills = [m.split(":")[-1].strip() for m in profile.must_have]
        skills = [s for s in skills if len(s) > 1 and len(s.split()) == 1][:MAX_SKILLS] if titles else []
        common = {"page": "1", "size": "100"}
        if kind in WORKING_TIME:
            common["arbeitszeit"] = WORKING_TIME[kind]
        if any(AGENCY_WISH.search(fold(x)) for x in profile.exclusions):
            common |= {"zeitarbeit": "false", "pav": "false"}
        if not kind or kind in WORKING_TIME:
            common["angebotsart"] = "1"  # regular jobs: somebody who is an electrician does not look for an apprenticeship as one
        out, seen = [], set()
        if skills and (not kind or kind in WORKING_TIME):  # the board also searches the full text: "Entwickler Python" finds what no title names
            words = [f"{titles[0]} {s}" for s in skills] + words
        elif skills:
            words = skills + words
        for w in words:
            if kind and kind not in WORKING_TIME and kind not in fold(w):
                w = f"{profile.employment_type} {w}"
            if w in seen:
                continue
            seen.add(w)
            params = common | {"was": w, "_names": next((s for s in skills if w.endswith(s)), "")}
            low = fold(w)
            for key, code in OFFER_KIND.items():
                if key[:7] in low:
                    params["angebotsart"] = code
            for region in profile.regions[:MAX_REGIONS]:
                out.append(params | {"wo": region, "umkreis": str(profile.radius_km)})
            if profile.remote_ok:
                out.append(params | {"was": f"{w} Homeoffice"})  # the API has no working filter; hits are checked below
            if not profile.regions and not profile.remote_ok:
                out.append(params)
        if kind in FEW_ENOUGH:  # no word of "Werkstudent DevOps" says "Informatik". The titles are compared by meaning afterwards
            every = common | {"was": FEW_ENOUGH[kind], "_names": None} | ({"angebotsart": OFFER_KIND[kind]} if kind in OFFER_KIND else {})
            near = [{"wo": region, "umkreis": str(profile.radius_km)} for region in profile.regions[:MAX_REGIONS]]
            out += [every | place | {"page": str(page)} for place in near for page in range(1, PAGES + 1)]
        return out

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        """The chosen distance first. If that brings only a handful, twice as far: nearer postings still come first."""
        found = self._search(profile)
        if len(found) < 20 and profile.regions and profile.radius_km < 100:
            wide = self._search(profile.model_copy(update={"radius_km": max(50, 2 * profile.radius_km)}))
            found |= {k: c for k, c in wide.items() if k not in found}
        return list(found.values())[:limit]

    def _search(self, profile: TargetProfile) -> dict[str, Candidate]:
        found: dict[str, Candidate] = {}
        full = True
        for params in self._queries(profile):
            names = params.pop("_names")
            if params["page"] != "1" and not full:  # the page before was the last one
                continue
            r = self.client.get(self.URL, params=params, headers=HEADERS, timeout=30)
            r.raise_for_status()
            answer = r.json()
            full = len(answer.get("ergebnisliste") or []) >= int(params["size"])
            centre = next(iter((answer.get("woOutput") or {}).get("koordinaten") or []), None) if "wo" in params else None
            for position, job in enumerate(answer.get("ergebnisliste") or []):
                employer, refnr = _clean(job.get("firma")), job.get("referenznummer", "")
                if not employer or refnr in found:
                    continue
                if profile.remote_ok and "wo" not in params and not job.get("homeofficemoeglich"):
                    continue
                town, place = _workplace(job, centre, params.get("wo", ""))
                found[refnr] = Candidate(
                    name=employer,
                    city=town,
                    title=_clean(job.get("stellenangebotsTitel")) or job.get("hauptberuf"),
                    legal_basis="job_posting",
                    source=self.name,
                    source_url=self.DETAIL.format(refnr=refnr),
                    distance_km=job.get("entfernung") if "wo" in params else None,
                    raw=({"_place": place} if place else {})
                    | {
                        "refnr": refnr,
                        "position": position,  # rank on the job board itself, the baseline in scripts/evaluate_real.py
                        "job_url": job.get("externeURL"),
                        "published": job.get("datumErsteVeroeffentlichung"),
                        "remote": bool(job.get("homeofficemoeglich")),
                        "hours": sorted({v for k, v in HOURS.items() if any(x.startswith(k) and job[x] is True for x in job)}),
                        "names": names or "",  # the posting was found by this must-have, so its text most likely contains it
                        "by_kind": names is None,  # found only because it is a student job near the town
                    },
                )
        return found

    def count(self, profile: TargetProfile, term: str) -> int:
        """How many postings a search word would bring, with the user's place and employment type."""
        one = profile.model_copy(
            update={"job_titles": [term], "keywords": [], "industries": [], "must_have": [], "remote_ok": False, "regions": profile.regions[:1]}
        )
        params = {k: v for k, v in self._queries(one)[0].items() if k != "_names"} | {"size": "1"}
        r = self.client.get(self.URL, params=params, headers=HEADERS, timeout=15)
        r.raise_for_status()
        return int(r.json().get("maxErgebnisse") or 0)

    def enrich(self, cand: Candidate) -> None:
        """Load the full posting text: the title alone does not tell whether a job fits."""
        key = base64.b64encode(cand.raw["refnr"].encode()).decode()
        r = self.client.get(self.DETAIL_API + key, headers=HEADERS, timeout=30)
        r.raise_for_status()
        cand.description = _clean(r.json().get("stellenangebotsBeschreibung"))
