"""Deterministic offline provider for tests and demo mode."""

import re
import types
from collections.abc import Callable
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel

from reachpilot.llm.base import T, Usage

_WORD = re.compile(r"[A-Za-zÄÖÜäöüß][\wÄÖÜäöüß\-+#.]{2,}")
_STOP = {"und", "oder", "der", "die", "das", "für", "mit", "ich", "wir", "ein", "eine", "the", "and", "for"}


def keywords(text: str, n: int = 6) -> list[str]:
    seen: list[str] = []
    for w in _WORD.findall(text):
        if w.lower() not in _STOP and w not in seen:
            seen.append(w)
    return seen[:n]


def _value(annotation: Any, name: str, user: str) -> Any:
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        return None if len(args) < len(get_args(annotation)) else _value(args[0], name, user)
    if origin is Literal:
        return get_args(annotation)[0]
    if origin is list:
        (inner,) = get_args(annotation) or (str,)
        return keywords(user, 3) if inner is str else []
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return build_default(annotation, user)
    if annotation is bool:
        return False
    if annotation is int:
        return 1
    if annotation is float:
        return 0.5
    return (" ".join(user.split()[:25]) or name)[:200]


def build_default(schema: type[T], user: str) -> T:
    data = {}
    for name, field in schema.model_fields.items():
        if not field.is_required():
            continue
        data[name] = _value(field.annotation, name, user)
    return schema.model_validate(data)


class FakeLLM:
    """Returns canned objects. `builders` maps a schema class to a function(user_text) -> instance."""

    model = "fake"

    def __init__(self, builders: dict[type, Callable[[str], BaseModel]] | None = None) -> None:
        self.builders = dict(builders or {})
        self.usage = Usage()
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str, schema: type[T]) -> T:
        self.calls.append((schema.__name__, user))
        if schema in self.builders:
            return self.builders[schema](user)
        return build_default(schema, user)
