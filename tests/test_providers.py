"""Provider payload tests with httpx mock transport. No network."""

import json

import httpx

from src.core.protocol import PlanRequest
from src.providers.cloud import OpenAICompatibleProvider
from src.providers.ollama import OllamaProvider
from src.providers.prompt import SYSTEM_PROMPT

ACTION_JSON = '{"action": "launch", "argv": ["brave-browser"], "reason": "test"}'


def test_system_prompt_tells_clicks_to_aim_at_element_center() -> None:
    assert "center of the target" in SYSTEM_PROMPT


def test_ollama_payload_and_parse() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "message": {"content": ACTION_JSON},
                "eval_count": 42,
                "eval_duration": 1_500_000_000,
                "prompt_eval_count": 200,
                "prompt_eval_duration": 500_000_000,
                "load_duration": 250_000_000,
            },
        )

    provider = OllamaProvider(model="gemma4:e2b", transport=httpx.MockTransport(handler))
    action = provider.plan(PlanRequest(prompt="Open Brave", executables=("brave-browser",)))
    assert action.argv == ("brave-browser",)
    assert seen["model"] == "gemma4:e2b"
    assert seen["format"] == "json"
    assert seen["think"] is False
    assert seen["options"]["num_ctx"] == 8192
    assert seen["options"]["num_predict"] == 256
    assert "num_gpu" not in seen["options"]
    assert provider.last_metrics["eval_count"] == 42
    assert provider.last_metrics["eval_duration"] == 1_500_000_000
    assert provider.last_metrics["load_duration"] == 250_000_000


def test_ollama_falls_back_to_thinking_field_when_content_empty() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"message": {"content": "", "thinking": ACTION_JSON}},
        )

    provider = OllamaProvider(model="qwen3-vl:2b", transport=httpx.MockTransport(handler))
    action = provider.plan(PlanRequest(prompt="Open Brave", executables=("brave-browser",)))
    assert action.action == "launch"
    assert action.argv == ("brave-browser",)


def test_cloud_vision_payload_and_parse() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content.decode("utf-8")))
        assert request.headers["authorization"] == "Bearer test-key"
        assert request.headers["x-opencode-session"]
        assert request.headers["user-agent"] == "lindive/0.1.0"
        return httpx.Response(200, json={"choices": [{"message": {"content": ACTION_JSON}}]})

    provider = OpenAICompatibleProvider(
        model="test-model",
        base_url="https://example.invalid/v1",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    )
    action = provider.plan(
        PlanRequest(prompt="Open Brave", image_b64="QUJD", executables=("brave-browser",))
    )
    assert action.action == "launch"
    messages = seen["messages"]
    assert isinstance(messages, list)
    content = messages[1]["content"]
    assert isinstance(content, list)
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
