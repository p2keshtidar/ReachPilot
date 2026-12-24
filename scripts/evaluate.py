"""Measure ranking quality on the labeled demo set: rule score vs. learned from feedback (5-fold CV).

Run: python scripts/evaluate.py   -> prints the table of docs/eval.md, section Ranking
"""

import json
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold

from reachpilot.agent.research import OrgFacts
from reachpilot.embed import HashEmbedder
from reachpilot.profile import TargetProfile
from reachpilot.ranking import Ranker, features, org_text, rule_score
from reachpilot.sources.base import Candidate

ROOT = Path(__file__).resolve().parents[1]
PROFILE = TargetProfile(
    mode="job_application",
    offer_summary="Werkstudent in Backend-Entwicklung, Daten oder KI mit Python und Java",
    keywords=["Python", "Backend", "KI", "Data"],
    job_titles=["Werkstudent Backend", "Werkstudent KI", "Werkstudent Data"],
    regions=["Frankfurt am Main", "Eschborn", "Offenbach", "Darmstadt", "Bad Homburg", "Remote"],
)


def precision_at_k(y: np.ndarray, scores: np.ndarray, k: int = 10) -> float:
    return float(y[np.argsort(-scores)[:k]].mean())


def main() -> None:
    rows = [json.loads(line) for line in (ROOT / "data/demo/labeled_jobs.jsonl").read_text().splitlines() if line]
    emb = HashEmbedder()
    feats, texts = [], []
    for r in rows:
        c = Candidate(name=r["company"], city=r["city"], title=r["title"], source="demo", source_url=f"demo#{r['id']}")
        facts = OrgFacts(summary=r["description"], hiring=True)
        feats.append(features(PROFILE, c, facts, emb))
        texts.append(org_text(c, facts))
    F = np.array(feats)
    X = np.hstack([F, emb.embed(texts)])
    y = np.array([r["label"] for r in rows])

    rule = np.array([rule_score(f) for f in F])
    learned = np.zeros(len(y))
    for train, test in StratifiedKFold(5, shuffle=True, random_state=0).split(X, y):
        rk = Ranker()
        rk.fit(X[train], y[train])
        learned[test] = [rk.score(x)[0] for x in X[test]]

    base = y.mean()
    print("| Method | Precision@10 | ROC-AUC |\n|---|---|---|")
    print(f"| Random | {base:.2f} | 0.50 |")
    print(f"| Rule score (keywords, region, similarity) | {precision_at_k(y, rule):.2f} | {roc_auc_score(y, rule):.2f} |")
    print(f"| Rule + learned from feedback | {precision_at_k(y, learned):.2f} | {roc_auc_score(y, learned):.2f} |")


if __name__ == "__main__":
    main()
