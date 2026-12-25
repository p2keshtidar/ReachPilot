import httpx

from reachpilot.llm.base import BaseJSONProvider


def all_required(schema: dict) -> dict:
    """Small models skip every optional field, and with it half of the answer. Defaults still apply after parsing."""
    out = {k: ({n: all_required(d) for n, d in v.items()} if k in ("properties", "$defs") else v) for k, v in schema.items()}
    if "properties" in out:
        out["required"] = list(out["properties"])
    return out


# Models whose free German texts were worse than the user's own sentences put in order: "Lust, einem anderen Hunden helfen zu gehen?"
# They still choose, read and check. Compared with scripts/evaluate_models.py.
WEAK_WRITERS = ("llama3.1", "llama3.2", "qwen2.5-coder")


class OllamaLLM(BaseJSONProvider):
    """Local open-source models via Ollama. Free; structured output via the `format` field."""

    free = True

    def __init__(self, url: str, model: str, client: httpx.Client | None = None) -> None:
        super().__init__()
        self.url, self.model = url.rstrip("/"), model
        self.client = client or httpx.Client(timeout=300)
        self.weak_writer = model.lower().split(":")[0] in WEAK_WRITERS

    def _raw(self, system: str, user: str, json_schema: dict) -> str:
        r = self.client.post(
            f"{self.url}/api/chat",
            json={
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "format": all_required(json_schema),
                "stream": False,
                "think": False,  # an answer in a fixed form needs no essay before it, and somebody is waiting
                "options": {"temperature": 0.1, "num_ctx": 8192, "num_predict": 1500},  # a small default context would cut off long pages
            },
        )
        r.raise_for_status()
        data = r.json()
        self.usage.add(self.model, data.get("prompt_eval_count", 0), data.get("eval_count", 0), free=True)
        return data["message"]["content"]
