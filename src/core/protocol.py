"""Wire types shared by the brain and platform clients (protocol v1)."""

import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

ActionKind = Literal[
    "launch", "click", "click_by_name", "type", "focus", "scroll", "hotkey", "clarify", "refuse"
]

_ACTIONS: frozenset[str] = frozenset(
    {"launch", "click", "click_by_name", "type", "focus", "scroll", "hotkey", "clarify", "refuse"}
)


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
    if (x_raw is not None and not isinstance(x_raw, int)) or (
        y_raw is not None and not isinstance(y_raw, int)
    ):
        raise ValueError("x and y must be integers when present")

    text = data.get("text", "")
    query = data.get("query", "")
    reason = data.get("reason", "")
    if not all(isinstance(value, str) for value in (text, query, reason)):
        raise ValueError("text, query, and reason must be strings")

    return PlannedAction(
        action=action,  # type: ignore[arg-type]
        argv=tuple(argv_raw),
        x=x_raw if isinstance(x_raw, int) else None,
        y=y_raw if isinstance(y_raw, int) else None,
        text=text,
        query=query,
        reason=reason,
    )
