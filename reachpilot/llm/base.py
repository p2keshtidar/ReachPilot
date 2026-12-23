"""Provider-independent LLM interface returning validated pydantic objects."""

import json
import re
import time
from dataclasses import dataclass
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

# EUR per 1M tokens (input, output). Approximate list prices, used for the cost meter only.
PRICES_EUR = {
    "claude-sonnet-4-5": (2.8, 14.0),
    "claude-haiku-4-5": (0.95, 4.7),
    "gpt-4o-mini": (0.14, 0.56),
    "gpt-4o": (2.3, 9.3),
}
DEFAULT_PRICE = (3.0, 15.0)


class LLMError(Exception):
    """The model did not return a valid answer, even after one repair attempt."""


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_eur: float = 0.0

    def add(self, model: str, inp: int, out: int, free: bool = False) -> None:
        self.input_tokens += inp
        self.output_tokens += out
        if not free:
            pin, pout = PRICES_EUR.get(model, DEFAULT_PRICE)
            self.cost_eur += inp / 1e6 * pin + out / 1e6 * pout


class LLMProvider(Protocol):
    usage: Usage

    def complete(self, system: str, user: str, schema: type[T]) -> T: ...


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json(text: str) -> object:
    text = _FENCE.sub("", text.strip()).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


class BaseJSONProvider:
    """Shared logic: ask for JSON matching the schema, validate, repair once, else LLMError."""

    model: str = ""
    free: bool = False

    def __init__(self) -> None:
        self.usage = Usage()

    def _raw(self, system: str, user: str, json_schema: dict) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    retry_delay_s: float = 5.0

    def _call(self, system: str, user: str, json_schema: dict) -> str:
        """Network errors become LLMError; rate limits / overload (429, 5xx) are retried once after a pause."""
        for attempt in (1, 2):
            try:
                return self._raw(system, user, json_schema)
            except httpx.HTTPStatusError as e:
                code = e.response.status_code
                if attempt == 1 and (code == 429 or code >= 500):
                    time.sleep(self.retry_delay_s)
                    continue
                raise LLMError(f"KI-Anbieter antwortet mit HTTP {code}: {e.response.text[:200]}") from e
            except httpx.HTTPError as e:
                raise LLMError(f"KI-Anbieter nicht erreichbar ({type(e).__name__}): {e}") from e
        raise LLMError("unreachable")  # pragma: no cover

    def complete(self, system: str, user: str, schema: type[T]) -> T:
        json_schema = schema.model_json_schema()
        raw = self._call(system, user, json_schema)
        try:
            return schema.model_validate(parse_json(raw))
        except (ValidationError, json.JSONDecodeError, ValueError) as first:
            repair = f"{user}\n\nYour previous answer was invalid: {str(first)[:800]}\nAnswer again with ONLY a JSON object that matches the schema."
            raw = self._call(system, repair, json_schema)
            try:
                return schema.model_validate(parse_json(raw))
            except (ValidationError, json.JSONDecodeError, ValueError) as second:
                raise LLMError(f"Invalid model output for {schema.__name__}: {str(second)[:300]}") from second
