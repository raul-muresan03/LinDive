"""Ollama (local) provider over plain HTTP. No vendor SDK."""

from typing import Any

import httpx

from linedive.core.protocol import PlannedAction, PlanRequest, parse_model_output
from linedive.providers.prompt import SYSTEM_PROMPT, build_user_prompt


class OllamaProvider:
    """Plans actions with a local Ollama model such as gemma4:e2b."""

    def __init__(
        self,
        model: str,
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 180.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url
        self._timeout = timeout
        self._transport = transport

    def plan(self, request: PlanRequest) -> PlannedAction:
        """Ask the local model for the next action as strict JSON."""
        user_message: dict[str, Any] = {"role": "user", "content": build_user_prompt(request)}
        if request.image_b64:
            user_message["images"] = [request.image_b64]
        if request.audio_b64:
            user_message["audio"] = [request.audio_b64]

        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, user_message],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
        }
        with httpx.Client(
            base_url=self._base_url, timeout=self._timeout, transport=self._transport
        ) as client:
            response = client.post("/api/chat", json=payload)
            response.raise_for_status()
            data = response.json()

        content = data["message"]["content"]
        if not isinstance(content, str):
            raise TypeError("Ollama response content is not a string")
        return parse_model_output(content)
