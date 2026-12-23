import json

import httpx
import pytest
import respx
from pydantic import BaseModel

from reachpilot.llm import LLMError, make_llm
from reachpilot.llm.anthropic import AnthropicLLM
from reachpilot.llm.base import BaseJSONProvider
from reachpilot.llm.fake import FakeLLM
from reachpilot.llm.ollama import OllamaLLM
from reachpilot.llm.openai import OpenAILLM
from reachpilot.settings import Settings


class Greeting(BaseModel):
    text: str
    count: int


class Scripted(BaseJSONProvider):
    def __init__(self, outputs):
        super().__init__()
        self.outputs = list(outputs)
        self.calls = []

    def _raw(self, system, user, json_schema):
        self.calls.append(user)
        return self.outputs.pop(0)


def test_fake_returns_schema_instance():
    llm = FakeLLM({Greeting: lambda user: Greeting(text=user.upper(), count=2)})
    out = llm.complete("sys", "hallo", Greeting)
    assert out == Greeting(text="HALLO", count=2)


def test_fake_default_builds_valid_instance():
    out = FakeLLM().complete("sys", "hallo welt", Greeting)
    assert isinstance(out, Greeting)


def test_repair_retry_succeeds():
    llm = Scripted(["{bad", json.dumps({"text": "ok", "count": 1})])
    assert llm.complete("s", "u", Greeting).count == 1
    assert len(llm.calls) == 2
    assert "invalid" in llm.calls[1].lower()


def test_repair_retry_fails_raises():
    llm = Scripted(["{bad", '{"text": 3}'])
    with pytest.raises(LLMError):
        llm.complete("s", "u", Greeting)


def test_json_inside_code_fence_accepted():
    llm = Scripted(['```json\n{"text": "a", "count": 5}\n```'])
    assert llm.complete("s", "u", Greeting).count == 5


@respx.mock
def test_anthropic_request_shape():
    route = respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "content": [{"type": "tool_use", "name": "answer", "input": {"text": "hi", "count": 1}}],
                "usage": {"input_tokens": 100, "output_tokens": 20},
            },
        )
    )
    llm = AnthropicLLM(api_key="k", model="claude-sonnet-4-5")
    out = llm.complete("sys", "user", Greeting)
    assert out.text == "hi"
    body = json.loads(route.calls[0].request.content)
    assert body["model"] == "claude-sonnet-4-5"
    assert body["tools"][0]["input_schema"]["properties"]["count"]["type"] == "integer"
    assert route.calls[0].request.headers["x-api-key"] == "k"
    assert llm.usage.input_tokens == 100 and llm.usage.output_tokens == 20
    assert llm.usage.cost_eur > 0


@respx.mock
def test_openai_request_shape():
    route = respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"text": "x", "count": 3}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )
    )
    out = OpenAILLM(api_key="k", model="gpt-4o-mini").complete("s", "u", Greeting)
    assert out.count == 3
    body = json.loads(route.calls[0].request.content)
    assert body["response_format"]["type"] == "json_schema"


@respx.mock
def test_ollama_request_shape():
    route = respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={
                "message": {"content": '{"text": "o", "count": 4}'},
                "prompt_eval_count": 7,
                "eval_count": 3,
            },
        )
    )
    llm = OllamaLLM(url="http://localhost:11434", model="llama3.1")
    assert llm.complete("s", "u", Greeting).count == 4
    body = json.loads(route.calls[0].request.content)
    assert body["format"]["type"] == "object" and body["stream"] is False
    assert llm.usage.cost_eur == 0


def test_make_llm_selects_provider():
    assert isinstance(make_llm(Settings(llm="fake")), FakeLLM)
    assert isinstance(make_llm(Settings(llm="ollama")), OllamaLLM)
    with pytest.raises(ValueError):
        make_llm(Settings(llm="nope"))
