"""Coordinate grounder: locate one described element in a screenshot.

The planner decides what to do; the grounder only answers where the
described target is, as relative 0-1000 coordinates. Any grounder
failure falls back to the planner's own coordinates unchanged.
"""

import time
from typing import Protocol

from src.core.timing import TimingLog


class Grounder(Protocol):
    """Locates a described UI element in a screenshot."""

    def localize(self, image_b64: str, description: str) -> tuple[int, int]:
        """Return relative 0-1000 coordinates of the described element."""
        ...


def localize_coords(
    grounder: Grounder, image_b64: str, description: str, timing: TimingLog | None = None
) -> tuple[int, int] | None:
    """Localize with validation; None (keep planner coordinates) on failure."""
    started = time.perf_counter()
    try:
        coords = grounder.localize(image_b64, description)
        x, y = coords
        if type(x) is not int or type(y) is not int or not 0 <= x <= 1000 or not 0 <= y <= 1000:
            raise ValueError(f"grounder coordinates out of range: {coords!r}")
    except Exception as exc:  # noqa: BLE001 - grounder is optional, planner coordinates are the fallback
        if timing is not None:
            timing.record("grounder_failed", {"error_type": type(exc).__name__})
        return None
    if timing is not None:
        timing.record(
            "grounder",
            {
                "x": x,
                "y": y,
                "duration_ms": round((time.perf_counter() - started) * 1000.0, 2),
            },
        )
    return (x, y)
