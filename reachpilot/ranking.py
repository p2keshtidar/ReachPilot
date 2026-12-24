"""Ranking: transparent rule score, plus a model that learns the user's taste from thumbs up/down."""

import numpy as np
from sklearn.linear_model import LogisticRegression

from reachpilot.agent.research import OrgFacts
from reachpilot.embed import Embedder, cosine, fold
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

FEATURE_NAMES = ["similarity", "keywords", "region", "hiring", "has_email", "excluded"]
N_FEATURES = len(FEATURE_NAMES)
WEIGHTS = np.array([0.5, 0.2, 0.15, 0.1, 0.05, -0.5])
MIN_LABELS = 10
OTHER_TOWN = 0.05  # may be next door or far away; ranked like far away, but nobody is told that Eschborn is outside Frankfurt


def org_text(cand: Candidate, facts: OrgFacts | None) -> str:
    parts = [cand.name, cand.title or "", cand.city]
    if facts:
        parts += [facts.summary, " ".join(facts.products_or_services), " ".join(facts.open_roles)]
    return " ".join(p for p in parts if p)


def features(profile: TargetProfile, cand: Candidate, facts: OrgFacts | None, embedder: Embedder) -> np.ndarray:
    text = org_text(cand, facts)
    low = fold(text)
    pv, ov = embedder.embed([profile.as_text(), text])
    terms = [fold(t) for t in profile.keywords + profile.job_titles + profile.industries if t.strip()]
    kw = sum(1 for t in terms if t in low) / len(terms) if terms else 0.0
    regions = [fold(r) for r in profile.regions]
    city = fold(cand.city)
    region = 1.0 if not regions or (city and any(r in city or city in r for r in regions)) else 0.0
    if cand.distance_km is not None:  # measured beats comparing city names
        region = 1.0 if cand.distance_km <= profile.radius_km else 0.0
    elif profile.remote_ok and cand.raw.get("remote"):
        region = 1.0
    elif city and not region:
        region = OTHER_TOWN
    hiring = 1.0 if (facts and facts.hiring) or profile.mode == "job_application" and cand.title else 0.0
    email = 1.0 if cand.email or (facts and facts.emails) else 0.0
    excluded = 1.0 if any(fold(x) in low for x in profile.exclusions if x.strip()) else 0.0
    return np.array([max(cosine(pv, ov), 0.0), kw, region, hiring, email, excluded], dtype=np.float32)


def rule_score(x: np.ndarray) -> float:
    return float(np.clip(np.dot(WEIGHTS, x[:N_FEATURES]), 0.0, 1.0))


def reasons_for(x: np.ndarray) -> list[str]:
    sim, kw, region, hiring, email, excluded = (float(v) for v in x[:N_FEATURES])
    out = []
    if excluded:
        out.append("Enthält ein Ausschluss-Stichwort")
    if sim >= 0.3:
        out.append(f"Inhaltlich ähnlich zu deinem Angebot ({sim:.0%})")
    if kw > 0:
        out.append(f"{kw:.0%} deiner Stichwörter gefunden")
    if not 0 < region < 0.5:  # OTHER_TOWN: no measured distance, no claim
        out.append("In deiner Region" if region else "Außerhalb deiner Region")
    if hiring:
        out.append("Sucht aktuell Personal")
    if email:
        out.append("Kontaktadresse vorhanden")
    return out


def prefilter_score(profile: TargetProfile, cand: Candidate, embedder: Embedder) -> float:
    """Cheap score on what the source already knows, to pick which candidates are worth reading in full."""
    x = features(profile, cand, None, embedder)
    title = fold(f"{cand.title or ''} {cand.name}")
    words = {w for t in profile.job_titles + profile.keywords for w in fold(t).split() if len(w) > 1}
    if not cand.title:  # a restaurant is no better match for having "Restaurant" in its name
        words = set()
    hits = sum(1 for w in words if w in title) / len(words) if words else 0.0
    kind = 1.0 if profile.employment_type and fold(profile.employment_type)[:7] in title else 0.0
    readable = 1.0 if cand.website or cand.description or cand.raw.get("refnr") else 0.0
    contact = 1.0 if cand.phone or cand.email else 0.0
    near = 1.0 - min((cand.distance_km or 0) / max(profile.radius_km, 1), 1.0)
    base = rule_score(x) if cand.title else 0.0
    return float(base + 0.6 * hits + 0.4 * kind + 0.5 * readable + 0.1 * contact + 0.1 * near)


class Ranker:
    """score = rule score, or a blend with a logistic regression once enough feedback exists.
    The model input is [handcrafted features, text embedding], so it can learn tastes rules can't express."""

    def __init__(self) -> None:
        self.model: LogisticRegression | None = None
        self.weight = 0.0  # share of the learned model in the final score

    @property
    def fitted(self) -> bool:
        return self.model is not None

    def fit(self, X: np.ndarray, y: np.ndarray) -> bool:
        if len(y) < MIN_LABELS or len(set(y.tolist())) < 2:
            self.model = None
            return False
        self.model = LogisticRegression(class_weight="balanced", max_iter=1000).fit(X, y)
        # trust the model more the more feedback exists: 10 labels -> 0.33, 40 -> 0.67, capped at 0.8
        self.weight = min(0.8, len(y) / (len(y) + 2 * MIN_LABELS))
        return True

    def score(self, x: np.ndarray) -> tuple[float, list[str]]:
        rule = rule_score(x)
        reasons = reasons_for(x)
        if self.model is None:
            return rule, reasons
        learned = float(self.model.predict_proba(x.reshape(1, -1))[0, 1])
        reasons.append(f"Passt zu deinen bisherigen Bewertungen ({learned:.0%})")
        return (1 - self.weight) * rule + self.weight * learned, reasons
