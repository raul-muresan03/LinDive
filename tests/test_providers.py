"""Provider payload tests with httpx mock transport. No network."""

import json

import httpx
import pytest

from src.core.protocol import PlanRequest
from src.providers.cloud import OpenAICompatibleProvider
from src.providers.decider import OllamaDecider
from src.providers.grounder import OllamaGrounder
from src.providers.ollama import OllamaProvider
from src.providers.prompt import SYSTEM_PROMPT

ACTION_JSON = '{"action": "launch", "argv": ["brave-browser"], "reason": "test"}'


def test_system_prompt_tells_clicks_to_aim_at_element_center() -> None:
    assert "center of the target" in SYSTEM_PROMPT


def test_system_prompt_describes_button_and_key_actions() -> None:
    assert '"button"' in SYSTEM_PROMPT
    assert '"right"' in SYSTEM_PROMPT
    assert '"middle"' in SYSTEM_PROMPT
    assert '"key"' in SYSTEM_PROMPT
    assert '"hold_key"' in SYSTEM_PROMPT
    assert '"mouse_hold"' in SYSTEM_PROMPT
    assert '"drag"' in SYSTEM_PROMPT
    assert '"double_click"' in SYSTEM_PROMPT
    assert '"mouse_move"' in SYSTEM_PROMPT


def test_ollama_decider_payload_and_label_parse() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content.decode()))
        return httpx.Response(200, json={"message": {"content": "click\n"}})

    decider = OllamaDecider(transport=httpx.MockTransport(handler))
    assert decider.decide("Click the 5 button") == "click"
    assert seen["model"] == "qwen3.5:2b"
    assert seen["think"] is False
    options = seen["options"]
    assert isinstance(options, dict)
    assert options["num_predict"] == 4
    assert options["num_ctx"] == 1024
    messages = seen["messages"]
    assert isinstance(messages, list)
    user_content = messages[-1]["content"]
    assert isinstance(user_content, str)
    assert "Click the 5 button" in user_content


def test_ollama_grounder_payload_and_parse() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content.decode()))
        return httpx.Response(200, json={"message": {"content": '{"x": 724, "y": 754}'}})

    grounder = OllamaGrounder(transport=httpx.MockTransport(handler))
    assert grounder.localize("QUJD", "the 5 button") == (724, 754)
    assert seen["model"] == "qwen3-vl:2b-instruct"
    assert seen["think"] is False  # type: ignore[index]
    options = seen["options"]
    assert isinstance(options, dict)
    assert options["num_predict"] == 32
    messages = seen["messages"]
    assert isinstance(messages, list)
    user_message = messages[-1]
    assert isinstance(user_message, dict)
    assert user_message["images"] == ["QUJD"]
    assert "the 5 button" in user_message["content"]
    system_message = messages[0]
    assert isinstance(system_message, dict)
    assert "single numbers" in system_message["content"]


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ('{"x": [700, 750], "y": [740, 780]}', (725, 760)),
        ('{"x": [724, 749], "y": "749"}', (736, 749)),
    ],
)
def test_ollama_grounder_accepts_bbox_and_scalar_forms(
    content: str, expected: tuple[int, int]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": content}})

    grounder = OllamaGrounder(transport=httpx.MockTransport(handler))
    assert grounder.localize("QUJD", "the 5 button") == expected


@pytest.mark.parametrize(
    "content",
    ["banana", '{"x": 1200, "y": 754}', '{"x": 724}'],
)
def test_ollama_grounder_rejects_invalid_output(content: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": content}})

    grounder = OllamaGrounder(transport=httpx.MockTransport(handler))
    with pytest.raises(ValueError):
        grounder.localize("QUJD", "the 5 button")


def test_ollama_decider_rejects_unknown_label() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "banana"}})

    decider = OllamaDecider(transport=httpx.MockTransport(handler))
    with pytest.raises(ValueError):
        decider.decide("Anything")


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
