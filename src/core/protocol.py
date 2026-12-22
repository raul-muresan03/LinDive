"""Wire types shared by the brain and platform clients (protocol v1)."""

import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

ActionKind = Literal[
    "launch",
    "click",
    "double_click",
    "mouse_move",
    "mouse_hold",
    "drag",
    "click_by_name",
    "type",
    "focus",
    "scroll",
    "hotkey",
    "key",
    "hold_key",
    "clarify",
    "refuse",
]

_ACTIONS: frozenset[str] = frozenset(
    {
        "launch",
        "click",
        "double_click",
        "mouse_move",
        "mouse_hold",
        "drag",
        "click_by_name",
        "type",
        "focus",
        "scroll",
        "hotkey",
        "key",
        "hold_key",
        "clarify",
        "refuse",
    }
)

CLICK_BUTTONS: frozenset[str] = frozenset({"left", "right", "middle"})

_KEY_ALIASES: dict[str, str] = {
    "enter": "Return",
    "return": "Return",
    "esc": "Escape",
    "escape": "Escape",
    "space": "space",
    "tab": "Tab",
    "backspace": "BackSpace",
    "delete": "Delete",
    "del": "Delete",
    "insert": "Insert",
    "home": "Home",
    "end": "End",
    "pageup": "Page_Up",
    "page_up": "Page_Up",
    "pagedown": "Page_Down",
    "page_down": "Page_Down",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "arrowup": "Up",
    "arrowdown": "Down",
    "arrowleft": "Left",
    "arrowright": "Right",
}


def normalize_key(key: str) -> str:
    """Canonical X keysym for a single key name, aliases resolved."""
    token = key.strip()
    return _KEY_ALIASES.get(token.lower(), token)


@dataclass(frozen=True)
class PlanRequest:
    """One planning request sent to a model provider."""

    prompt: str
    executables: tuple[str, ...] = ()
    observation: str = ""
    image_b64: str | None = None


@dataclass(frozen=True)
class PlannedAction:
    """A single action planned by a model, ready for the safety gate."""

    action: ActionKind
    argv: tuple[str, ...] = ()
    x: int | None = None
    y: int | None = None
    text: str = ""
    query: str = ""
    reason: str = ""
    button: str = "left"
    duration_ms: int = 0
    x2: int | None = None
    y2: int | None = None

    @property
    def executable(self) -> str:
        """Base name of the program to launch, or an empty string."""
        if not self.argv:
            return ""
        return PurePosixPath(self.argv[0]).name


def _extract_json_object(raw: str) -> dict[str, object]:
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("model output contains no JSON object")
    parsed = json.loads(raw[start : end + 1])
    if not isinstance(parsed, dict):
        raise TypeError("model output is not a JSON object")
    return parsed


def parse_model_output(raw: str) -> PlannedAction:
    """Parse strict JSON model output into a PlannedAction.

    Raises ValueError on any contract violation. Callers treat that as a
    failed plan, never as a partial action.
    """
    data = _extract_json_object(raw)
    action = data.get("action")
    if not isinstance(action, str) or action not in _ACTIONS:
        raise ValueError(f"unknown action in model output: {action!r}")

    argv_raw = data.get("argv", [])
    if not isinstance(argv_raw, list) or not all(
        isinstance(part, str) and part != "" for part in argv_raw
    ):
        raise ValueError("argv must be a list of non-empty strings")

    x_raw = data.get("x")
    y_raw = data.get("y")
    x2_raw = data.get("x2")
    y2_raw = data.get("y2")
    if (x_raw is not None and not isinstance(x_raw, int)) or (
        y_raw is not None and not isinstance(y_raw, int)
    ):
        raise ValueError("x and y must be integers when present")
    if (x2_raw is not None and not isinstance(x2_raw, int)) or (
        y2_raw is not None and not isinstance(y2_raw, int)
    ):
        raise ValueError("x2 and y2 must be integers when present")

    duration_raw = data.get("duration_ms", 0)
    if type(duration_raw) is not int:
        raise ValueError("duration_ms must be an integer when present")

    text = data.get("text", "")
    query = data.get("query", "")
    reason = data.get("reason", "")
    if not all(isinstance(value, str) for value in (text, query, reason)):
        raise ValueError("text, query, and reason must be strings")

    button = data.get("button", "left")
    if not isinstance(button, str) or button not in CLICK_BUTTONS:
        raise ValueError(f"unknown click button in model output: {button!r}")

    if action in ("key", "hold_key"):
        token = text.strip()
        if not re.fullmatch(r"[A-Za-z0-9_]+", token):
            raise ValueError("key action requires a single key name in text")
        text = normalize_key(token)

    return PlannedAction(
        action=action,  # type: ignore[arg-type]
        argv=tuple(argv_raw),
        x=x_raw if isinstance(x_raw, int) else None,
        y=y_raw if isinstance(y_raw, int) else None,
        text=text,
        query=query,
        reason=reason,
        button=button,
        duration_ms=duration_raw,
        x2=x2_raw if isinstance(x2_raw, int) else None,
        y2=y2_raw if isinstance(y2_raw, int) else None,
    )
