"""Which job titles fit? The quick comparison of words and meanings against the language model, on real titles.

python scripts/evaluate_titles.py            words, and meanings if Ollama has the small model
python scripts/evaluate_titles.py --llm      also the language model from .env (takes minutes)"""

import argparse
import time
from itertools import groupby
from pathlib import Path

from sklearn.metrics import roc_auc_score

from reachpilot.agent.triage import sort_titles
from reachpilot.embed import make_matcher
from reachpilot.llm import make_llm
from reachpilot.profile import TargetProfile
from reachpilot.quick import sort_by_words
from reachpilot.settings import get_settings
from reachpilot.sources.base import Candidate

VALUE = {"exact": 1.0, "related": 0.6, "different": 0.0, "": 0.5}


def read(file: Path) -> list[tuple[list[str], list[tuple[bool, str]]]]:
    rows = [x.split("\t") for x in file.read_text(encoding="utf-8").splitlines() if x and x[0] != "#"]
    return [(k.split(", "), [(r[1] == "yes", r[2]) for r in part if r[1] != "unclear"]) for k, part in groupby(rows, lambda r: r[0])]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--llm", action="store_true")
    args = parser.parse_args()
    groups, settings = read(Path(__file__).resolve().parents[1] / "eval/titles.tsv"), get_settings()
    matcher = make_matcher(settings)
    ways = {"Words": lambda p, c: sort_by_words(p, c, None)}
    if matcher:
        matcher.embed(["wake up"])
        ways["Words and meaning"] = lambda p, c: sort_by_words(p, c, matcher)
    if args.llm:
        llm = make_llm(settings)
        ways["Language model"] = lambda p, c: sort_titles(p, c, llm)
    print("| Way | Right (fits or not) | ROC-AUC | Time |\n|---|---|---|---|")
    for name, way in ways.items():
        start, truth, said = time.time(), [], []
        for wanted, titles in groups:
            cands = [Candidate(name="x", title=t, source="s", source_url=str(i)) for i, (_, t) in enumerate(titles)]
            way(TargetProfile(mode="job_application", offer_summary=", ".join(wanted), job_titles=wanted), cands)
            truth += [fits for fits, _ in titles]
            said += [VALUE[c.match] for c in cands]
        right = sum((v >= 0.5) == t for v, t in zip(said, truth, strict=True)) / len(truth)
        print(f"| {name} | {right:.0%} | {roc_auc_score(truth, said):.2f} | {time.time() - start:.1f} s |")


if __name__ == "__main__":
    main()
