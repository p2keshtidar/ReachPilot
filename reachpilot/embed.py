"""Text embeddings behind one interface. HashEmbedder works fully offline."""

import hashlib
import math
import re
import unicodedata
from collections import Counter
from typing import Protocol

import httpx
import numpy as np

from reachpilot.settings import Settings

_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "\u00ad": "", "\u200b": "", "\u2060": "", "\ufeff": ""})  # and hyphens nobody sees
_TOKEN = re.compile(r"[a-z0-9+#]+")
_MARKS = re.compile(f"[{''.join(chr(c) for c in range(0x300, 0x10000) if unicodedata.combining(chr(c)))}]+")  # accents that stand alone


def fold(text: str) -> str:
    """For comparing: 'Café' and 'cafe', 'Müller' and 'mueller' are the same."""
    plain = text.lower().translate(_FOLD)
    return plain if plain.isascii() else _MARKS.sub("", unicodedata.normalize("NFKD", plain))


def _normalise(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return 0.0 if na == 0 or nb == 0 else float(np.dot(a, b) / (na * nb))


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> np.ndarray: ...


def _features(text: str) -> list[str]:
    """Words and groups of three letters: compounds like 'Backend-Entwicklung' share them with their halves."""
    words = _TOKEN.findall(fold(text))
    grams = [w[i : i + 3] for w in words for i in range(max(1, len(w) - 2))]
    return [f"w:{w}" for w in words] + [f"g:{g}" for g in grams]


def _weight(feature: str) -> float:
    return 1.0 if feature.startswith("g:") else 2.0


def alike(texts: list[str], wanted: list[str]) -> np.ndarray:
    """How much each short text has in common with the nearest of the wanted ones, 0 to 1. The same measure as HashEmbedder, but counted one by one:
    in a hash table 'Verkauf' met 'Informatik' by accident, and a student of computer science was offered jobs at the till."""

    def count(text: str) -> tuple[Counter, float]:
        found = Counter(_features(text))
        for f in found:
            found[f] *= _weight(f)
        return found, math.sqrt(sum(v * v for v in found.values())) or 1.0

    asked = [count(w) for w in wanted]
    return np.array([max(sum(v * mine[f] for f, v in a.items()) / (n * m) for a, m in asked) for mine, n in map(count, texts)], dtype=np.float32)


class HashEmbedder:
    """Feature hashing over words and character 3-grams, for long texts."""

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def embed(self, texts: list[str]) -> np.ndarray:
        m = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for f in _features(text):
                h = int.from_bytes(hashlib.md5(f.encode()).digest()[:4], "little")
                m[row, h % self.dim] += _weight(f)
        return _normalise(m)


class OllamaEmbedder:
    def __init__(self, url: str, model: str, client: httpx.Client | None = None) -> None:
        self.url, self.model = url.rstrip("/"), model
        self.client = client or httpx.Client(timeout=120)

    def embed(self, texts: list[str], timeout: float | None = None) -> np.ndarray:
        more = {"timeout": timeout} if timeout else {}
        r = self.client.post(f"{self.url}/api/embed", json={"model": self.model, "input": texts}, **more)
        r.raise_for_status()
        return _normalise(np.array(r.json()["embeddings"], dtype=np.float32))


class OpenAIEmbedder:
    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None) -> None:
        self.api_key, self.model = api_key, model
        self.client = client or httpx.Client(timeout=120)

    def embed(self, texts: list[str]) -> np.ndarray:
        r = self.client.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "input": texts},
        )
        r.raise_for_status()
        return _normalise(np.array([d["embedding"] for d in r.json()["data"]], dtype=np.float32))


def make_matcher(settings: Settings) -> Embedder | None:
    """The small model that compares meanings. Without Ollama the quick search compares words only."""
    if settings.llm != "ollama" or not settings.ollama_match_model:
        return None
    return OllamaEmbedder(settings.ollama_url, settings.ollama_match_model, httpx.Client(timeout=8))


def make_embedder(settings: Settings) -> Embedder:
    if settings.embed == "hash":
        return HashEmbedder()
    if settings.embed == "ollama":
        return OllamaEmbedder(settings.ollama_url, settings.ollama_embed_model)
    if settings.embed == "openai":
        return OpenAIEmbedder(settings.openai_api_key, settings.openai_embed_model)
    raise ValueError(f"Unknown embedder: {settings.embed!r} (use hash, ollama or openai)")
