"""Provider interface shared by local, cloud, and fake implementations."""

from typing import Protocol

from linedive.core.protocol import PlannedAction, PlanRequest


class Provider(Protocol):
    """Plans one action per request. Implementations never execute anything."""

    def plan(self, request: PlanRequest) -> PlannedAction:
        """Return the next planned action for the request."""
        ...
