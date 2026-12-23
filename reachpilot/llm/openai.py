import httpx

from reachpilot.llm.base import BaseJSONProvider


class OpenAILLM(BaseJSONProvider):
    URL = "https://api.openai.com/v1/chat/completions"

    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None) -> None:
        super().__init__()
        self.api_key, self.model = api_key, model
        self.client = client or httpx.Client(timeout=120)

    def _raw(self, system: str, user: str, json_schema: dict) -> str:
        r = self.client.post(
            self.URL,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "answer", "schema": json_schema},
                },
            },
        )
        r.raise_for_status()
        data = r.json()
        u = data.get("usage", {})
        self.usage.add(self.model, u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
        return data["choices"][0]["message"]["content"]
