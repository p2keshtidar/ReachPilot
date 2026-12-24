"""A small text classifier: linear, over words and groups of letters. It learns from a file of example sentences in half a
second when it is first needed, answers in milliseconds and needs neither a graphics card nor the internet.

File format: "[label]", then a line "+ word, word, ..." with vocabulary and one example sentence per line."""

from collections.abc import Callable
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import Pipeline, make_pipeline, make_union
from sklearn.svm import LinearSVC

from reachpilot.embed import fold


def read_examples(path: Path) -> list[tuple[str, str]]:
    """Pairs of text and label. Every word of the vocabulary counts as an example of its own."""
    out, label = [], ""
    for line in (x.strip() for x in path.read_text(encoding="utf-8").splitlines()):
        if not line or line[0] == "#":
            continue
        if line[0] == "[":
            label = line.strip("[]")
        elif line[0] == "+":
            out += [(word.strip(), label) for word in line[1:].split(",") if word.strip()]
        else:
            out.append((line, label))
    return out


class TextModel:
    def __init__(self, examples: list[tuple[str, str]], clean: Callable[[str], str] = fold, strictness: float = 0.3) -> None:
        """clean: what is done to every text first, at least lower case without umlauts. strictness: smaller means simpler rules."""
        words = TfidfVectorizer(preprocessor=clean, token_pattern=r"[a-z0-9]+", ngram_range=(1, 2), sublinear_tf=True)
        letters = TfidfVectorizer(preprocessor=clean, analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True)  # "Wasserhähne" ~ "Wasserhahn"
        self.model: Pipeline = make_pipeline(make_union(words, letters), LinearSVC(C=strictness))
        self.model.fit([text for text, _ in examples], [label for _, label in examples])

    def rank(self, text: str) -> list[tuple[str, float]]:
        """All labels, best first. Values above 0 mean "this one rather than all others"."""
        values = np.atleast_1d(self.model.decision_function([text])[0])
        labels = self.model.classes_
        return [(str(labels[i]), float(values[i])) for i in np.argsort(-values)]

    def small(self, keep: int = 290) -> dict:
        """The strongest weights per label, about 1 % of all, for browsers: the online demo has no server (demo_site/goals.js).
        Features carry a number in front: 0 for words, 1 for groups of letters, because both are scaled on their own."""
        union, svm = self.model.steps[0][1], self.model.steps[1][1]
        names, idf = [], []
        for number, (_, vectoriser) in enumerate(union.transformer_list):
            names += [f"{number}{name}" for name in vectoriser.get_feature_names_out()]
            idf += list(vectoriser.idf_)
        features: dict[str, list] = {}
        for label, columns in enumerate(np.argsort(-np.abs(svm.coef_), axis=1)[:, :keep]):
            for column in columns:
                entry = features.setdefault(names[column], [round(float(idf[column]), 2)])
                entry += [label, round(float(svm.coef_[label, column]), 2)]
        return {"goals": list(svm.classes_), "bias": [round(float(b), 3) for b in svm.intercept_], "features": features}
