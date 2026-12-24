"""Learns where businesses of a trade usually are, and tests it on towns it has never seen. Writes reachpilot/spots.json.

    python scripts/train_spots.py             train and test, about a minute the first time
    python scripts/train_spots.py --test      only test the weights that are there

For every trade: houses that have such a business are compared with houses that do not, in the same town. The trade itself is not part of the
description, otherwise the model would only learn that cafés are next to cafés. The number is the area under the ROC curve: how often a real
site gets a higher value than a random house. 50 % would be guessing."""

import argparse
import json
import warnings
from pathlib import Path

import httpx
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from reachpilot.city import City
from reachpilot.spots import FEATURES, TRADES, Area, built, features, load

ROOT = Path(__file__).resolve().parents[1]
LEARN = {
    "Frankfurt": (50.1115, 8.6805), "Köln": (50.9384, 6.9470), "Leipzig": (51.3400, 12.3750), "Hannover": (52.3745, 9.7386),
    "Nürnberg": (49.4530, 11.0770), "Bremen": (53.0760, 8.8080), "Dresden": (51.0560, 13.7400), "Mannheim": (49.4880, 8.4690),
    "Augsburg": (48.3690, 10.8980), "Bonn": (50.7340, 7.0990), "Kiel": (54.3210, 10.1350), "Mainz": (49.9990, 8.2710),
    "Braunschweig": (52.2650, 10.5230), "Aachen": (50.7760, 6.0840), "Rostock": (54.0890, 12.1330), "Würzburg": (49.7930, 9.9310),
}  # fmt: skip
TEST = {
    "Freiburg": (47.9960, 7.8494), "Kassel": (51.3140, 9.4960), "Erfurt": (50.9780, 11.0290), "Münster": (51.9620, 7.6260), "Karlsruhe": (49.0090, 8.4040),  # noqa: E501
}  # fmt: skip


def examples(area: Area, key: str, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    trade = TRADES[key]
    table = features(area, trade)
    taken = {(int(y), int(x)) for kind, x, y, _ in area.places if kind in trade.kinds}
    here = np.array(sorted(taken)).reshape(-1, 2)
    free = np.array([c for c in np.argwhere(built(area)) if tuple(c) not in taken])
    if len(here) < 3:
        return np.zeros((0, table.shape[-1])), np.zeros(0)
    some = free[rng.choice(len(free), min(len(free), max(400, 5 * len(here))), replace=False)]
    rows = np.concatenate([here, some])
    return table[rows[:, 0], rows[:, 1]], np.r_[np.ones(len(here)), np.zeros(len(some))]


warnings.filterwarnings("ignore", category=FutureWarning)  # "C" gets a new name in scikit-learn 1.14


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--test", action="store_true")
    only_test = parser.parse_args().test
    city, rng = City(httpx.Client(), ROOT / "data/city"), np.random.default_rng(1)
    towns = {name: load(city, at) for name, at in (TEST if only_test else LEARN | TEST).items()}
    file = ROOT / "reachpilot/spots.json"
    model = (
        json.loads(file.read_text(encoding="utf-8"))
        if only_test
        else {"features": FEATURES, "towns": list(LEARN), "tested": list(TEST), "trades": {}}
    )
    print("| Trade | Sites learned from | Unseen towns | People alone |\n|---|---|---|---|")
    total = []
    for key, trade in TRADES.items():
        if not only_test:
            parts = [examples(towns[t], key, rng) for t in LEARN]
            x, y = np.concatenate([p[0] for p in parts]), np.concatenate([p[1] for p in parts])
            mean, spread = x.mean(0), np.where(x.std(0) < 1e-3, 1, x.std(0))
            fit = LogisticRegression(C=0.05, class_weight="balanced", max_iter=2000).fit((x - mean) / spread, y)
            model["trades"][key] = {
                "mean": [round(float(v), 4) for v in mean], "spread": [round(float(v), 4) for v in spread],
                "weights": [round(float(v), 4) for v in fit.coef_[0]], "bias": round(float(fit.intercept_[0]), 4), "sites": int(y.sum()),
            }  # fmt: skip
        w = model["trades"][key]
        found = []
        for t in TEST:
            x, y = examples(towns[t], key, rng)
            if y.sum() >= 3:
                value = (x - np.array(w["mean"])) / np.array(w["spread"]) @ np.array(w["weights"])
                found.append((roc_auc_score(y, value), roc_auc_score(y, x[:, 0])))
        if found:
            good, simple = np.mean(found, axis=0)
            w["auc"] = round(float(good), 3)
            total.append((good, simple))
            print(f"| {trade.name[0]} | {w['sites']} | **{good:.0%}** | {simple:.0%} |")
    good, simple = np.mean(total, axis=0)
    print(f"| Average | | **{good:.0%}** | {simple:.0%} |")
    if not only_test:
        file.write_text(json.dumps(model, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
