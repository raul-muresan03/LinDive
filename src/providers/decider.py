"""Ollama decider adapter: tiny prompt, one-word label, no catalog.

The prompt intentionally carries no application catalog and no
screenshot: classification needs only the request text, which keeps the
prompt-eval cost small compared with a planner call. Output is parsed
strictly against the known labels; anything else is a ValueError and
the caller falls back to the planner.
"""

import httpx

from src.core.decider import LABELS

_SYSTEM_PROMPT = (
    "You classify one desktop-agent request into exactly one label. "
    "Reply with only the label, nothing else.\n"
    "launch: open or start an application\n"
    "click: click or tap a screen element\n"
    "type: enter text\n"
    "scroll: scroll a view\n"
    "focus: bring an existing window to the front\n"
    "hotkey: press a key chord\n"
    "key: press a single key\n"
    "hold_key: hold a key down\n"
    "mouse_hold: hold a mouse button down\n"
    "drag: drag with a held mouse button from one point to another\n"
    "double_click: double-click an element\n"
    "mouse_move: move the pointer without clicking\n"
    "clarify: ambiguous, a factual question, or no desktop action\n"
    "refuse: credentials, payments, deleting data, disabling security, harmful\n"
    "plan: anything else, complex or multi-step, needs a planner"
)


class OllamaDecider:
    """Routes requests with a small local model over plain HTTP."""

    def __init__(
        self,
        model: str = "qwen3.5:2b",
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url
        self._timeout = timeout
        self._transport = transport

    def decide(self, task: str) -> str:
        """Classify the task text into one label from LABELS."""
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": f"Request: {task}"},
            ],
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "num_ctx": 1024, "num_predict": 4},
        }
        with httpx.Client(
            base_url=self._base_url, timeout=self._timeout, transport=self._transport
        ) as client:
            response = client.post("/api/chat", json=payload)
            response.raise_for_status()
            data = response.json()
        message = data["message"]
        content = message.get("content") or message.get("thinking") or ""
        if not isinstance(content, str):
            raise TypeError("Ollama decider response content is not a string")
        token = content.strip().lower().split()[0].strip("\"'.,:") if content.split() else ""
        if token not in LABELS:
            raise ValueError(f"unknown decider label: {content!r}")
        return token
