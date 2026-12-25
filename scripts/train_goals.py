"""Learns goals.npz from phrases.txt and catalog.txt: python scripts/train_goals.py

Needs Ollama with embeddinggemma, takes about a minute. To be run again whenever a goal was added; until then the word model finds it alone."""

from pathlib import Path

import numpy as np
from sklearn.svm import LinearSVC

from reachpilot.embed import OllamaEmbedder
from reachpilot.intent import examples
from reachpilot.meaning import PROMPT, WEIGHTS
from reachpilot.settings import get_settings


def main() -> None:
    settings = get_settings()
    embedder = OllamaEmbedder(settings.ollama_url, settings.ollama_match_model)
    pairs = examples(words=False)
    texts = [text for text, _ in pairs]
    vectors = np.vstack([embedder.embed([PROMPT + t for t in texts[i : i + 64]]) for i in range(0, len(texts), 64)])
    svm = LinearSVC(C=1.0).fit(vectors, [goal for _, goal in pairs])
    name = settings.ollama_match_model.split(":")[0]
    np.savez_compressed(WEIGHTS, model=name, goals=svm.classes_, lines=svm.coef_.astype(np.float16), bias=svm.intercept_.astype(np.float32))
    print(f"{len(texts)} sentences, {len(svm.classes_)} goals, {Path(WEIGHTS).stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
