"""Text embeddings behind one interface. HashEmbedder works fully offline."""

import hashlib
import re
import unicodedata
from typing import Protocol

import httpx
import numpy as np

from reachpilot.settings import Settings

_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_TOKEN = re.compile(r"[a-z0-9+#]+")


def fold(text: str) -> str:
    """For comparing: 'Café' and 'cafe', 'Müller' and 'mueller' are the same."""
    plain = text.lower().translate(_FOLD)
    return plain if plain.isascii() else "".join(c for c in unicodedata.normalize("NFKD", plain) if not unicodedata.combining(c))


def _normalise(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return 0.0 if na == 0 or nb == 0 else float(np.dot(a, b) / (na * nb))


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> np.ndarray: ...


class HashEmbedder:
    """Feature hashing over words and character 3-grams (robust to compounds like 'Backend-Entwicklung')."""

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def _features(self, text: str) -> list[str]:
        words = _TOKEN.findall(fold(text))
        grams = [w[i : i + 3] for w in words for i in range(max(1, len(w) - 2))]
        return [f"w:{w}" for w in words] + [f"g:{g}" for g in grams]

    def embed(self, texts: list[str]) -> np.ndarray:
        m = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for f in self._features(text):
                h = int.from_bytes(hashlib.md5(f.encode()).digest()[:4], "little")
                m[row, h % self.dim] += 1.0 if f.startswith("g:") else 2.0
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
