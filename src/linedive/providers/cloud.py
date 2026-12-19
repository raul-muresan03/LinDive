"""OpenAI-compatible cloud provider (used for the OpenCode Go endpoint)."""

import uuid
from typing import Any

import httpx

from linedive.core.protocol import PlannedAction, PlanRequest, parse_model_output
from linedive.providers.prompt import SYSTEM_PROMPT, build_user_prompt


class OpenAICompatibleProvider:
    """Plans actions with any OpenAI-compatible chat completions endpoint."""

    def __init__(
        self,
        model: str,
        base_url: str,
        api_key: str,
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,
        session_id: str | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout
        self._transport = transport
        # OpenCode Go requires a stable session id per conversation and a
        # client User-Agent. One provider instance is one CLI session.
        self._session_id = session_id or str(uuid.uuid4())

    def plan(self, request: PlanRequest) -> PlannedAction:
        """Ask the cloud model for the next action as strict JSON."""
        user_text = build_user_prompt(request)
        if request.image_b64:
            content: Any = [
                {"type": "text", "text": user_text},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{request.image_b64}"},
                },
            ]
        else:
            content = user_text

        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": content},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "x-opencode-session": self._session_id,
            "User-Agent": "linedive/0.1.0",
        }
        with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
            response = client.post(
                f"{self._base_url}/chat/completions", json=payload, headers=headers
            )
            response.raise_for_status()
            data = response.json()

        raw_content = data["choices"][0]["message"]["content"]
        if isinstance(raw_content, list):
            raw_content = "".join(
                str(part.get("text", "")) for part in raw_content if isinstance(part, dict)
            )
        if not isinstance(raw_content, str):
            raise TypeError("cloud response content is not a string")
        return parse_model_output(raw_content)
