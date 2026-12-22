"""Ollama (local) provider over plain HTTP. No vendor SDK."""

from typing import Any

import httpx

from src.core.protocol import PlannedAction, PlanRequest, parse_model_output
from src.providers.prompt import SYSTEM_PROMPT, build_user_prompt


class OllamaProvider:
    """Plans actions with a local Ollama model such as gemma4:e2b."""

    def __init__(
        self,
        model: str,
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 180.0,
        transport: httpx.BaseTransport | None = None,
        think: bool = False,
        num_ctx: int = 8192,
        num_gpu: int | None = None,
        num_predict: int = 256,
    ) -> None:
        self._model = model
        self._base_url = base_url
        self._timeout = timeout
        self._transport = transport
        # Thinking is off by default: this provider plans one JSON action,
        # and reasoning traces only add latency on small local models.
        self._think = think
        self._num_ctx = num_ctx
        self._num_gpu = num_gpu
        # Cap generation length: one JSON action needs far fewer tokens,
        # and an uncapped rambling generation can burn minutes per prompt.
        self._num_predict = num_predict
        # Raw timing/count fields from the last Ollama response, when present:
        # eval_count, prompt_eval_count, and *_duration values in nanoseconds.
        self.last_metrics: dict[str, Any] = {}

    def plan(self, request: PlanRequest) -> PlannedAction:
        """Ask the local model for the next action as strict JSON."""
        user_message: dict[str, Any] = {"role": "user", "content": build_user_prompt(request)}
        if request.image_b64:
            user_message["images"] = [request.image_b64]

        options: dict[str, Any] = {
            "temperature": 0,
            "num_ctx": self._num_ctx,
            "num_predict": self._num_predict,
        }
        if self._num_gpu is not None:
            options["num_gpu"] = self._num_gpu
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, user_message],
            "stream": False,
            "format": "json",
            "think": self._think,
            "options": options,
        }
        with httpx.Client(
            base_url=self._base_url, timeout=self._timeout, transport=self._transport
        ) as client:
            response = client.post("/api/chat", json=payload)
            response.raise_for_status()
            data = response.json()

        metric_keys = (
            "total_duration",
            "load_duration",
            "prompt_eval_count",
            "prompt_eval_duration",
            "eval_count",
            "eval_duration",
        )
        self.last_metrics = {
            key: data[key]
            for key in metric_keys
            if isinstance(data.get(key), (int, float)) and not isinstance(data.get(key), bool)
        }
        message = data["message"]
        # Some Ollama templates (qwen3-vl) put the final JSON in `thinking`
        # and leave `content` empty when think=false. Fall back to it.
        content = message.get("content") or message.get("thinking") or ""
        if not isinstance(content, str):
            raise TypeError("Ollama response content is not a string")
        return parse_model_output(content)
