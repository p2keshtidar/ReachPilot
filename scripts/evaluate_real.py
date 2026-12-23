"""How good is the search on real postings? Compares rankings with your own 👍/👎 from the "Treffer bewerten" page.

Run: python scripts/evaluate_real.py <campaign id>   -> prints a table and writes docs/eval-real.md

Only totals are written, never names or texts, so the report can be published.
"""

import argparse
import json
from datetime import date
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score
from sqlmodel import Session, select

from reachpilot.db import init_db
from reachpilot.models import BlindRating, Campaign, FitResult, Organisation, Score
from reachpilot.pipeline import _blend
from reachpilot.ranking import Ranker, rule_score
from reachpilot.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
MIN_LABELS = 20


def precision_at_k(y: np.ndarray, scores: np.ndarray, k: int) -> float:
    """Ties count with their average label, so that a method cannot win by luck of the order."""
    order = np.argsort(-scores, kind="stable")
    cut = scores[order[k - 1]]
    sure, tied = y[scores > cut], y[scores == cut]
    return float((sure.sum() + tied.mean() * (k - len(sure))) / k)


def load(session: Session, campaign_id: int) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    labels, feats, fits, positions = [], [], [], []
    for org in session.exec(select(Organisation).where(Organisation.campaign_id == campaign_id).order_by(Organisation.id)):
        fb = session.exec(select(BlindRating).where(BlindRating.organisation_id == org.id).order_by(BlindRating.id.desc())).first()
        score = session.exec(select(Score).where(Score.organisation_id == org.id)).first()
        if fb is None or score is None:
            continue
        fit = session.exec(select(FitResult).where(FitResult.organisation_id == org.id)).first()
        labels.append(fb.label)
        feats.append(json.loads(score.features_json))
        fits.append(fit.data_json if fit else None)
        positions.append(json.loads(org.raw_json).get("position"))
    y, X = np.array(labels), np.array(feats)
    if len(y) == 0:
        return y, {}
    rule = np.array([rule_score(x) for x in X])
    methods = {}
    if all(p is not None for p in positions):
        methods["Order on the job board"] = -np.array(positions, dtype=float)
    methods["Rules only (keywords, region, similarity)"] = rule
    methods["ReachPilot: rules + criteria check by the LLM"] = np.array([_blend(r, [], f)[0] for r, f in zip(rule, fits, strict=True)])
    learned = np.zeros(len(y))
    for i in range(len(y)):  # each item is scored by a model that has not seen its label
        rest = np.arange(len(y)) != i
        ranker = Ranker()
        ranker.fit(X[rest], y[rest])
        learned[i] = _blend(ranker.score(X[i])[0], [], fits[i])[0]
    methods["ReachPilot after learning from feedback"] = learned
    return y, methods


def report(y: np.ndarray, methods: dict[str, np.ndarray], mode: str, model: str) -> str:
    lines = [
        "# Evaluation on real results",
        "",
        f"{date.today().isoformat()} · mode `{mode}` · model `{model}` · {len(y)} results rated by hand, {int(y.sum())} of them fitting.",
        "Rated in random order with the score hidden. The learned version is measured leave-one-out.",
        "",
        "| Ranking | Precision@5 | Precision@10 | ROC-AUC |",
        "|---|---|---|---|",
        f"| Random | {y.mean():.2f} | {y.mean():.2f} | 0.50 |",
    ]
    for name, s in methods.items():
        lines.append(f"| {name} | {precision_at_k(y, s, 5):.2f} | {precision_at_k(y, s, 10):.2f} | {roc_auc_score(y, s):.2f} |")
    lines += [
        "",
        "One person, one search: the numbers show a tendency, not a general result. The rated results are the shortlist",
        "that ReachPilot picked for a full check, so matches lost before that step are not counted.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("campaign", type=int)
    args = parser.parse_args()
    settings = Settings()
    with Session(init_db(settings.db_url)) as session:
        camp = session.get(Campaign, args.campaign)
        if camp is None:
            raise SystemExit(f"Suche {args.campaign} gibt es nicht.")
        y, methods = load(session, args.campaign)
    if len(y) < MIN_LABELS or len(set(y.tolist())) < 2:
        raise SystemExit(
            f"Zu wenig Bewertungen: {len(y)} von mindestens {MIN_LABELS}, und es braucht 👍 und 👎. Bewerten: /campaigns/{args.campaign}/label"
        )
    model = {"ollama": settings.ollama_model, "anthropic": settings.anthropic_model, "openai": settings.openai_model}.get(settings.llm, settings.llm)
    text = report(y, methods, camp.mode, model)
    (ROOT / "docs/eval-real.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
