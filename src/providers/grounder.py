"""Ollama grounder adapter: screenshot plus description to coordinates.

The prompt carries no task history and no application catalog: the
grounder sees one screenshot and one target description and replies
with only the center coordinates as JSON. Output is validated strictly;
anything else is a ValueError and the caller falls back to the
planner's own coordinates.
"""

import json

import httpx

_SYSTEM_PROMPT = (
    "You are a UI grounder. Given a screenshot and a target description, "
    'reply with only a JSON object {"x": <int>, "y": <int>} giving the '
    "center of the target element, integers from 0 to 1000 relative to "
    "the screenshot width and height. x and y must be single numbers, "
    "not lists. Nothing else."
)


def _axis_center(value: object) -> int:
    """Center coordinate from a scalar, numeric string, or bbox edge list."""
    if type(value) is int:
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    if isinstance(value, (list, tuple)) and value:
        numbers: list[int] = []
        for item in value:
            if type(item) is int:
                numbers.append(item)
            elif isinstance(item, str) and item.strip().lstrip("-").isdigit():
                numbers.append(int(item))
            else:
                raise ValueError(f"invalid grounder axis value: {value!r}")
        if len(numbers) == 2:
            return (numbers[0] + numbers[1]) // 2
        if len(numbers) == 1:
            return numbers[0]
    raise ValueError(f"invalid grounder axis value: {value!r}")


class OllamaGrounder:
    """Locates UI elements with a local vision model over plain HTTP."""

    def __init__(
        self,
        model: str = "qwen3-vl:2b-instruct",
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url
        self._timeout = timeout
        self._transport = transport

    def localize(self, image_b64: str, description: str) -> tuple[int, int]:
        """Return relative 0-1000 center coordinates for the description."""
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"Target: {description}",
                    "images": [image_b64],
                },
            ],
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 32},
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
            raise TypeError("Ollama grounder response content is not a string")
        try:
            parsed = json.loads(content)
            x = _axis_center(parsed["x"])
            y = _axis_center(parsed["y"])
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"invalid grounder output: {content!r}") from exc
        if not 0 <= x <= 1000 or not 0 <= y <= 1000:
            raise ValueError(f"grounder coordinates out of range: {content!r}")
        return (x, y)
