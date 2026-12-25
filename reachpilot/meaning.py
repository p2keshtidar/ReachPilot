"""The goal of a sentence by its meaning, not by its letters. "Mein Vater kommt nicht mehr über den Wannenrand" shares no word with
"barrierefrei", but the small embedding model that runs on every laptop (EmbeddingGemma) puts both close together.

goals.npz holds one line of weights per goal, learned by scripts/train_goals.py from the same sentences as the word model. Asking takes
about 60 ms. Without Ollama, or when it is slow, the word model of intent.py answers alone."""

import threading
from functools import lru_cache
from pathlib import Path

import httpx
import numpy as np

from reachpilot.embed import Embedder, OllamaEmbedder

WEIGHTS = Path(__file__).parent / "goals.npz"
PROMPT = "task: classification | query: "  # as the makers of the model recommend
PATIENCE = 0.6  # seconds; people are typing


@lru_cache(maxsize=1)
def weights() -> tuple[str, list[str], np.ndarray, np.ndarray]:
    with np.load(WEIGHTS) as z:
        return str(z["model"]), [str(x) for x in z["goals"]], z["lines"].astype(np.float32), z["bias"].astype(np.float32)


class Meaning:
    """Values per goal. Asked again after a failure only when the model has had time to load."""

    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder
        self.loading: threading.Thread | None = None

    def wake(self) -> None:
        """Ollama needs some seconds to wake the model. Nobody waits for that, the next sentence profits."""
        if self.loading and self.loading.is_alive():
            return

        def call() -> None:
            try:
                self.embedder.embed([PROMPT])
            except (httpx.HTTPError, ValueError, KeyError):
                pass

        self.loading = threading.Thread(target=call, daemon=True)
        self.loading.start()

    @lru_cache(maxsize=500)  # noqa: B019  lives as long as the app
    def _known(self, text: str) -> tuple[float, ...]:
        _, _, lines, bias = weights()
        vector = self.embedder.embed([PROMPT + text], timeout=PATIENCE)[0]
        return tuple(float(x) for x in lines @ vector + bias)

    def values(self, text: str) -> dict[str, float]:
        """Empty if the model does not answer in time."""
        if self.loading and self.loading.is_alive():
            return {}
        try:
            return dict(zip(weights()[1], self._known(text), strict=True))
        except (httpx.HTTPError, ValueError, KeyError, IndexError):
            self.wake()
            return {}


def make_meaning(embedder: Embedder | None) -> Meaning | None:
    """The weights fit one embedding model only."""
    if not isinstance(embedder, OllamaEmbedder) or not WEIGHTS.exists():
        return None
    return Meaning(embedder) if embedder.model.split(":")[0] == weights()[0] else None
