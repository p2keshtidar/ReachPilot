import json

import httpx

from reachpilot.llm.base import BaseJSONProvider


class AnthropicLLM(BaseJSONProvider):
    """Claude via the Messages API. Structured output through a forced tool call."""

    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None) -> None:
        super().__init__()
        self.api_key, self.model = api_key, model
        self.client = client or httpx.Client(timeout=120)

    def _raw(self, system: str, user: str, json_schema: dict) -> str:
        r = self.client.post(
            self.URL,
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
            json={
                "model": self.model,
                "max_tokens": 4096,
                "system": system,
                "messages": [{"role": "user", "content": user}],
                "tools": [{"name": "answer", "description": "Return the answer.", "input_schema": json_schema}],
                "tool_choice": {"type": "tool", "name": "answer"},
            },
        )
        r.raise_for_status()
        data = r.json()
        u = data.get("usage", {})
        self.usage.add(self.model, u.get("input_tokens", 0), u.get("output_tokens", 0))
        for block in data.get("content", []):
            if block.get("type") == "tool_use":
                return json.dumps(block["input"])
        return "".join(b.get("text", "") for b in data.get("content", []))
