"""Does the app understand the replies of strangers? Kind of reply, measured on texts by a language model that never saw replies.txt.

python scripts/evaluate_replies.py                    measures on eval/replies_unseen.tsv
python scripts/evaluate_replies.py --write new.tsv    lets the language model from .env write new replies, labels not checked"""

import argparse
from collections import Counter
from pathlib import Path

from pydantic import BaseModel, Field

from reachpilot.llm import make_llm
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.replies import read_reply
from reachpilot.settings import get_settings

ROOT = Path(__file__).resolve().parents[1]
MEANINGS = {
    "appointment": "proposes a date or time for a meeting, call, visit or interview",
    "question": "has questions or needs more information before going on",
    "offer": "names a price or makes an offer",
    "interest": "is interested or says yes, without a date and without a price",
    "decline": "politely says no",
    "received": "only confirms that the message arrived",
    "away": "is an automatic out-of-office reply",
    "stop": "does not want to be contacted again",
}
SCENES = (
    "a company answers a job application",
    "a restaurant or craftsman answers a private request",
    "a shop answers a sales letter",
    "a firm answers a club looking for support",
)


class Replies(BaseModel):
    replies: list[str] = Field(json_schema_extra={"minItems": 2, "maxItems": 2})


def write(llm: LLMProvider, file: Path) -> None:
    lines = ["# written by a language model with scripts/evaluate_replies.py --write, labels not checked"]
    for kind, meaning in MEANINGS.items():
        for scene in SCENES:
            system = "You write realistic German emails, 2 to 5 sentences, as busy people write them. No placeholders in brackets."
            try:
                found = llm.complete(system, f"Situation: {scene}. The reply {meaning}. Write 2 different replies.", Replies).replies
            except LLMError:
                continue
            lines += [f"{' '.join(r.split())}\t{kind}" for r in found if len(r.split()) > 3]
        print(kind, flush=True)
    file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--file", type=Path, default=ROOT / "eval/replies_unseen.tsv")
    p.add_argument("--write", type=Path)
    p.add_argument("--show", action="store_true", help="print every mistake")
    a = p.parse_args()
    if a.write:
        write(make_llm(get_settings()), a.write)
        return
    rows = [x.split("\t") for x in a.file.read_text(encoding="utf-8").splitlines() if x and x[0] != "#"]
    right, sure, sure_right, wrong = 0, 0, 0, Counter()
    for text, kinds in rows:
        found = read_reply(text, "inquiry", "")
        ok = found.kind in kinds.split("|")
        right, sure, sure_right = right + ok, sure + found.sure, sure_right + (ok and found.sure)
        if not ok:
            wrong[f"{kinds} read as {found.kind}"] += 1
            if a.show:
                print(f"{kinds} -> {found.kind}: {text}")
    print(f"{right} of {len(rows)} right ({right / len(rows):.0%}); sure about {sure}, {sure_right / max(sure, 1):.0%} of them right")
    print("\n".join(f"  {n} x {what}" for what, n in wrong.most_common()))


if __name__ == "__main__":
    main()
