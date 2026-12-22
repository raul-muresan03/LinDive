"""Tiny routing decider: one label per task before the planner runs.

The planner stays responsible for producing the actual action. The
decider only classifies the request so terminal cases (clarify, refuse)
can skip the planner entirely and simple cases can hint the planner
with the classified action kind. Any decider failure falls back to the
planner unchanged; deterministic safety refusal in the agent still runs
before anything the decider returns.
"""

import time
from typing import Protocol

from src.core.timing import TimingLog

LABELS = (
    "launch",
    "click",
    "double_click",
    "mouse_move",
    "mouse_hold",
    "drag",
    "type",
    "scroll",
    "focus",
    "hotkey",
    "key",
    "hold_key",
    "clarify",
    "refuse",
    "plan",
)


class Decider(Protocol):
    """Classifies one request text into a single routing label."""

    def decide(self, task: str) -> str:
        """Return one label from LABELS for the task text."""
        ...


def decide_label(decider: Decider, task: str, timing: TimingLog | None = None) -> str | None:
    """Classify a task, recording the outcome; None means use the planner.

    Failures, timeouts and unknown labels all degrade to None so a broken
    decider can never block or misroute a run.
    """
    started = time.perf_counter()
    try:
        label = decider.decide(task)
    except Exception as exc:  # noqa: BLE001 - decider is optional, planner is the fallback
        if timing is not None:
            timing.record("decider_failed", {"error_type": type(exc).__name__})
        return None
    if label not in LABELS:
        if timing is not None:
            timing.record("decider_failed", {"error_type": "ValueError", "label": label})
        return None
    if timing is not None:
        timing.record(
            "decider",
            {"label": label, "duration_ms": round((time.perf_counter() - started) * 1000.0, 2)},
        )
    return label
