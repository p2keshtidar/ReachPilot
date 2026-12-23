import httpx
import numpy as np
import respx

from reachpilot.embed import HashEmbedder, OllamaEmbedder, cosine


def test_hash_similar_texts_closer():
    e = HashEmbedder()
    a, b, c = e.embed(["Python Backend Entwickler", "Backend-Entwicklung mit Python", "Bäckerei Verkauf Brötchen"])
    assert cosine(a, b) > cosine(a, c)


def test_hash_umlaut_folding():
    e = HashEmbedder()
    a, b = e.embed(["Müller Straße", "Mueller Strasse"])
    assert cosine(a, b) > 0.95


def test_normalised():
    v = HashEmbedder().embed(["irgendein Text", ""])
    assert np.isclose(np.linalg.norm(v[0]), 1.0)
    assert np.linalg.norm(v[1]) == 0.0


@respx.mock
def test_ollama_embed():
    respx.post("http://localhost:11434/api/embed").mock(return_value=httpx.Response(200, json={"embeddings": [[3.0, 4.0], [0.0, 2.0]]}))
    v = OllamaEmbedder("http://localhost:11434", "nomic-embed-text").embed(["a", "b"])
    assert np.allclose(v[0], [0.6, 0.8]) and np.allclose(v[1], [0, 1])
