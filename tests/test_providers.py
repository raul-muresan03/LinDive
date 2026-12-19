"""Provider payload tests with httpx mock transport. No network."""

import json

import httpx

from linedive.core.protocol import PlanRequest
from linedive.providers.cloud import OpenAICompatibleProvider
from linedive.providers.ollama import OllamaProvider

ACTION_JSON = '{"action": "launch", "argv": ["firefox"], "reason": "test"}'


def test_ollama_payload_and_parse() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"message": {"content": ACTION_JSON}})

    provider = OllamaProvider(model="gemma4:e2b", transport=httpx.MockTransport(handler))
    action = provider.plan(PlanRequest(prompt="Open Firefox", executables=("firefox",)))
    assert action.argv == ("firefox",)
    assert seen["model"] == "gemma4:e2b"
    assert seen["format"] == "json"


def test_ollama_audio_payload() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"message": {"content": ACTION_JSON}})

    provider = OllamaProvider(model="gemma4:e2b", transport=httpx.MockTransport(handler))
    provider.plan(PlanRequest(prompt="spoken request", audio_b64="QUJD"))
    messages = seen["messages"]
    assert isinstance(messages, list)
    assert messages[1].get("audio") == ["QUJD"]


def test_cloud_vision_payload_and_parse() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content.decode("utf-8")))
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"choices": [{"message": {"content": ACTION_JSON}}]})

    provider = OpenAICompatibleProvider(
        model="test-model",
        base_url="https://example.invalid/v1",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    )
    action = provider.plan(
        PlanRequest(prompt="Open Firefox", image_b64="QUJD", executables=("firefox",))
    )
    assert action.action == "launch"
    messages = seen["messages"]
    assert isinstance(messages, list)
    content = messages[1]["content"]
    assert isinstance(content, list)
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
