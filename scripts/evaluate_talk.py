"""How well does the assistant understand what to do with a list of matches?

python scripts/evaluate_talk.py          the rules alone, no model needed
python scripts/evaluate_talk.py --llm    what the rules leave open goes to the model from .env"""

import argparse
import time
from pathlib import Path

from reachpilot.llm import make_llm
from reachpilot.settings import get_settings
from reachpilot.talk import command, guess, read

NAMES = ["Fahrradladen am Markt", "Zweirad Beispiel", "Die Speiche", "Rad und Tat", "Kettenwerk", "Velo Nord"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--llm", action="store_true")
    parser.add_argument("--file", default="eval/orders.tsv")
    llm = make_llm(get_settings()) if parser.parse_args().llm else None
    lines = (Path(__file__).resolve().parents[1] / parser.parse_args().file).read_text(encoding="utf-8").splitlines()
    rows = [x.split("\t") for x in lines if x and x[0] != "#"]
    right = by_rule = wrong_rule = 0
    seconds = 0.0
    for text, order, numbers in rows:
        got = command(text, NAMES)
        rule = got.order != "none"
        if not rule:
            first, sure = guess(text, NAMES)
            if sure or not llm:
                got, rule = first, sure
        if not rule and llm:
            start = time.perf_counter()
            got = read(text, NAMES, llm)
            seconds += time.perf_counter() - start
        want = [int(n) for n in numbers.split(",") if n]
        ok = got.order == order and (not want or got.which == want)
        right += ok
        by_rule += rule
        wrong_rule += rule and not ok
        if not ok:
            print(f"  {text!r}: {got.order} {got.which}, wanted {order} {want}{' (rule)' if rule else ''}")
    asked = len(rows) - by_rule
    print(
        f"{right}/{len(rows)} right, {by_rule} answered by rules ({wrong_rule} of them wrong)",
        f"{seconds / max(asked, 1):.1f} s per question to the model",
    )


if __name__ == "__main__":
    main()
