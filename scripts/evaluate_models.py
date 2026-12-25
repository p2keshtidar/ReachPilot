"""Which local language model serves this app best on this computer? Measures what the app really asks for: choosing from a list, reading
without making things up, writing German. Speed counts too, because somebody is waiting.

python scripts/evaluate_models.py llama3.1 ministral-3:8b
python scripts/evaluate_models.py qwen3.5:4b --url http://127.0.0.1:11500 --texts out.txt   also writes the posts, to be read by a person"""

import argparse
import time
from pathlib import Path

from reachpilot.agent.fit import ROLE, SYSTEM, FitCheck, norm
from reachpilot.agent.goals import ask
from reachpilot.llm.base import LLMError
from reachpilot.llm.ollama import OllamaLLM
from reachpilot.social import FORMATS, PLATFORMS, POST_SYSTEM, Brief, PostText, bad_sentences, clumsy_sentences

ROOT = Path(__file__).resolve().parents[1]


def rows(name: str) -> list[list[str]]:
    lines = (ROOT / "eval" / name).read_text(encoding="utf-8").splitlines()
    return [x.split("\t") for x in lines if x and x[0] != "#"]


def goals(llm: OllamaLLM) -> str:
    some = rows("goals_unseen.tsv")[::4]
    start, right, near = time.perf_counter(), 0, 0
    for text, ids, *_ in some:
        found = ask(text, llm)
        right += found[:1] != [] and found[0] in ids.split("|")
        near += bool(set(found) & set(ids.split("|")))
    return f"{right / len(some):.0%} / {near / len(some):.0%} | {(time.perf_counter() - start) / len(some):.1f} s"


def reading(llm: OllamaLLM) -> str:
    start, right, literal, quotes, false_yes = time.perf_counter(), 0, 0, 0, 0
    some = rows("reading.tsv")
    system = SYSTEM.replace("{role}", ROLE["inquiry"])
    for wish, text, verdict in some:
        user = f"The user looks for: einen Anbieter\nIndustries: -\nWishes: -\nFurther details: -\n\nCriteria:\n1. {wish}\n\nText:\n{text}"
        try:
            check = next(iter(llm.complete(system, user, FitCheck).checks), None)
        except LLMError:
            check = None
        said = check.verdict if check else "unknown"
        right += said == verdict
        false_yes += said == "yes" and verdict != "yes"
        if check and said != "unknown":
            quotes += 1
            literal += bool(check.evidence.strip()) and norm(check.evidence) in norm(text)
    each = (time.perf_counter() - start) / len(some)
    return f"{right / len(some):.0%} | {false_yes} | {literal / max(quotes, 1):.0%} | {each:.1f} s"


def writing(llm: OllamaLLM, out: list[str]) -> str:
    start, bad, sentences, failed = time.perf_counter(), 0, 0, 0
    before = llm.usage.output_tokens
    posts = rows("posts.tsv")
    for goal, audience, lines, platform, kind, address in posts:
        facts = lines.replace(" | ", "\n")
        p, b = PLATFORMS[platform], Brief(goal=goal, audience=audience, facts=facts, platforms=[platform], address=address)
        voice = "ich" if goal.startswith("Ich") else "wir"
        system = POST_SYSTEM.format(platform=platform, style=p.style, words=p.words, kind=FORMATS[kind], voice=voice, tone=b.tone, address=address)
        user = f"Audience: {audience}\nTopic: {goal}\nMessage: {goal}\n\nFacts about the sender and the offer:\n{goal}\n{facts}"
        try:
            text = llm.complete(system, user, PostText).text
        except LLMError:
            failed += 1
            continue
        wrong = bad_sentences(text, f"{goal}\n{facts}") + clumsy_sentences(text, address)
        bad += len(wrong)
        sentences += max(text.count(".") + text.count("!") + text.count("?"), 1)
        out += [f"[{platform}, {address}] {goal}", text, *(f"   refused: {x}" for x in wrong), ""]
    seconds = time.perf_counter() - start
    return f"{bad} of {sentences} | {failed} | {seconds / len(posts):.1f} s | {(llm.usage.output_tokens - before) / seconds:.0f}"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("models", nargs="+")
    p.add_argument("--url", default="http://localhost:11434")
    p.add_argument("--texts", type=Path)
    a = p.parse_args()
    print(
        "| Model | Goal first / among three | Time | Reading right | Says yes without proof | Quotes word for word | Time "
        "| Sentences refused | Failed | Time per post | Tokens per s |\n|" + "---|" * 11
    )
    out: list[str] = []
    for name in a.models:
        llm = OllamaLLM(a.url, name)
        try:
            ask("Hallo", llm)  # loading is not part of the time
            out.append(f"===== {name}")
            print(f"| {name} | {goals(llm)} | {reading(llm)} | {writing(llm, out)} |", flush=True)
        except LLMError as e:
            print(f"| {name} | {e} |")
    if a.texts:
        a.texts.write_text("\n".join(out), encoding="utf-8")


if __name__ == "__main__":
    main()
