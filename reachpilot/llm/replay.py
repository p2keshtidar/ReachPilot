"""Records the answers of a real model and plays them back, so the online demo shows real output without a model."""

import hashlib
import json
from pathlib import Path

from reachpilot.llm.base import LLMError, LLMProvider, T, Usage


def _key(system: str, user: str, schema: type) -> str:
    return hashlib.sha256(f"{schema.__name__}\n{system}\n{user}".encode()).hexdigest()[:24]


def _play(found: dict, schema: type[T]) -> T:
    if "error" in found:
        raise LLMError(found["error"])
    return schema.model_validate(found["answer"])


class RecordingLLM:
    def __init__(self, inner: LLMProvider, known: dict | None = None) -> None:
        """known: answers of an earlier recording. The model is asked only for what is missing there."""
        self.inner, self.known, self.answers = inner, known or {}, {}

    @property
    def usage(self) -> Usage:
        return self.inner.usage

    def complete(self, system: str, user: str, schema: type[T]) -> T:
        key = _key(system, user, schema)
        if key in self.known:
            self.answers[key] = self.known[key]
            return _play(self.known[key], schema)
        try:
            answer = self.inner.complete(system, user, schema)
        except LLMError as e:
            self.answers[key] = {"error": str(e)}
            raise
        self.answers[key] = {"schema": schema.__name__, "answer": answer.model_dump(mode="json")}
        return answer

    def save(self, path: Path, model: str) -> None:
        path.write_text(json.dumps({"model": model, "answers": self.answers}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


class ReplayLLM:
    def __init__(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        self.model, self.answers, self.usage = data["model"], data["answers"], Usage()

    def complete(self, system: str, user: str, schema: type[T]) -> T:
        found = self.answers.get(_key(system, user, schema))
        if found is None:
            raise KeyError(f"No recorded answer for {schema.__name__}. Prompts or demo data changed: run python scripts/build_demo.py --missing")
        return _play(found, schema)
