"""AI thinking 关闭开关：配置透传与各协议请求参数。"""
import asyncio
import os
import sys
from types import SimpleNamespace

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.ai.providers.anthropic_provider import AnthropicProvider  # noqa: E402
from app.ai.providers.ollama_provider import OllamaProvider  # noqa: E402
from app.ai.providers.openai_provider import OpenAIProvider  # noqa: E402
from app.ai.service import AIService  # noqa: E402
from app.core.test_case import AIConfig  # noqa: E402


def test_ai_config_thinking_defaults_to_on():
    config = AIConfig()
    assert config.ai_disable_thinking is False
    assert AIConfig(ai_disable_thinking=True).ai_disable_thinking is True


def test_ai_service_passes_disable_thinking_to_provider(monkeypatch):
    captured = {}

    class FakeProvider:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr("app.ai.service.OpenAIProvider", FakeProvider)
    svc = AIService({
        "ai_enabled": True,
        "ai_protocol": "openai",
        "ai_api_key": "k",
        "ai_base_url": "http://localhost:8081/v1",
        "ai_model": "m",
        "ai_disable_thinking": True,
    })
    provider = svc.provider
    assert isinstance(provider, FakeProvider)
    assert captured["disable_thinking"] is True


def test_anthropic_complete_sends_thinking_disabled():
    captured = {}

    class FakeMessages:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="ok")],
                stop_reason="end_turn",
                usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            )

    provider = AnthropicProvider("k", disable_thinking=True)
    provider._client = SimpleNamespace(messages=FakeMessages())
    result = asyncio.run(provider.complete("sys", "user"))
    assert result.content == "ok"
    assert captured["thinking"] == {"type": "disabled"}


def test_anthropic_complete_omits_thinking_when_enabled():
    captured = {}

    class FakeMessages:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="ok")],
                stop_reason="end_turn",
                usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            )

    provider = AnthropicProvider("k", disable_thinking=False)
    provider._client = SimpleNamespace(messages=FakeMessages())
    asyncio.run(provider.complete("sys", "user"))
    assert "thinking" not in captured


def test_openai_complete_sends_disable_thinking_body():
    captured = {}

    class FakeCompletions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(
                    message=SimpleNamespace(content="ok"),
                    finish_reason="stop",
                )],
                usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
            )

    provider = OpenAIProvider("k", disable_thinking=True)
    provider._client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )
    result = asyncio.run(provider.complete("sys", "user"))
    assert result.content == "ok"
    assert captured["extra_body"] == {
        "enable_thinking": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }


def test_openai_complete_omits_thinking_body_when_enabled():
    captured = {}

    class FakeCompletions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(
                    message=SimpleNamespace(content="ok"),
                    finish_reason="stop",
                )],
                usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
            )

    provider = OpenAIProvider("k", disable_thinking=False)
    provider._client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )
    asyncio.run(provider.complete("sys", "user"))
    assert captured["extra_body"] is None


def test_ollama_complete_sends_think_false():
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "message": {"content": "ok"},
                "eval_count": 1,
                "prompt_eval_count": 1,
            }

    class FakeClient:
        async def post(self, url, json):
            captured["payload"] = json
            return FakeResponse()

    provider = OllamaProvider(disable_thinking=True)
    provider._httpx = FakeClient()
    result = asyncio.run(provider.complete("sys", "user"))
    assert result.content == "ok"
    assert captured["payload"]["think"] is False


def test_ollama_complete_omits_think_when_enabled():
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "ok"}}

    class FakeClient:
        async def post(self, url, json):
            captured["payload"] = json
            return FakeResponse()

    provider = OllamaProvider(disable_thinking=False)
    provider._httpx = FakeClient()
    asyncio.run(provider.complete("sys", "user"))
    assert "think" not in captured["payload"]


def _run_stream(disable_thinking: bool) -> list[dict]:
    from app.ai.providers.base import LLMStreamEvent

    class FakeProvider:
        async def stream_complete(self, **kwargs):
            yield LLMStreamEvent(type="thinking", text="推理中")
            yield LLMStreamEvent(
                type="delta",
                text='{"root_cause_category": "defect", "summary": "ok"}',
            )
            yield LLMStreamEvent(type="done", model="fake-model")

    svc = AIService({
        "ai_enabled": True,
        "ai_protocol": "openai",
        "ai_api_key": "k",
        "ai_disable_thinking": disable_thinking,
    })
    svc._provider = FakeProvider()

    async def collect():
        events = []
        async for event in svc.stream_analyze_failure(
            case_id="C1",
            description="d",
            test_steps="s",
            expected_result="e",
            actual_output="a",
        ):
            events.append(event)
        return events

    return asyncio.run(collect())


def test_stream_analysis_drops_thinking_when_disabled():
    events = _run_stream(True)
    assert all(event["type"] != "thinking" for event in events)
    assert events[-1]["type"] == "done"


def test_stream_analysis_keeps_thinking_by_default():
    events = _run_stream(False)
    assert any(event["type"] == "thinking" for event in events)
    assert events[-1]["type"] == "done"
