"""Agent loop: plan, pass the safety gate, confirm, execute, observe."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from linedive.core.protocol import PlannedAction, PlanRequest
from linedive.core.safety import check_action
from linedive.core.timing import TimingLog
from linedive.providers.base import Provider

AgentStatus = Literal[
    "done", "planned", "clarified", "refused", "blocked", "cancelled", "failed", "exhausted"
]

ConfirmCallback = Callable[[PlannedAction], bool]


class Executor(Protocol):
    """Platform capabilities the agent loop depends on."""

    def launch(self, argv: tuple[str, ...]) -> str:
        """Launch a program detached and return an observation string."""
        ...

    def click(self, x: int, y: int) -> str:
        """Click at pixel coordinates and return an observation string."""
        ...

    def type_text(self, text: str) -> str:
        """Type text into the focused window and return an observation string."""
        ...

    def focus(self, query: str) -> str:
        """Focus a window matching query and return an observation string."""
        ...

    def windows(self) -> tuple[str, ...]:
        """List open window titles."""
        ...

    def screenshot_b64(self) -> str | None:
        """Return a base64 PNG screenshot, or None when unavailable."""
        ...


@dataclass(frozen=True)
class AgentResult:
    """Outcome of one agent run."""

    status: AgentStatus
    action: PlannedAction | None = None
    observation: str = ""
    steps: int = 0
    error: str = ""


class Agent:
    """Runs the plan, safety, confirm, execute, observe loop."""

    def __init__(
        self,
        provider: Provider,
        executor: Executor,
        timing: TimingLog | None = None,
        max_steps: int = 3,
    ) -> None:
        self._provider = provider
        self._executor = executor
        self._timing = timing
        self._max_steps = max(1, max_steps)

    def run(
        self,
        task: str,
        executables: tuple[str, ...] = (),
        *,
        dry_run: bool = False,
        confirm: ConfirmCallback | None = None,
        use_vision: bool = False,
    ) -> AgentResult:
        """Run one text task through the loop."""
        return self._loop(
            task,
            executables=executables,
            audio_b64=None,
            dry_run=dry_run,
            confirm=confirm,
            use_vision=use_vision,
        )

    def run_audio(
        self,
        audio_b64: str,
        executables: tuple[str, ...] = (),
        *,
        dry_run: bool = False,
        confirm: ConfirmCallback | None = None,
    ) -> AgentResult:
        """Run one spoken task. The provider transcribes and plans in one call."""
        return self._loop(
            "Transcribe the attached audio and act on the spoken request.",
            executables=executables,
            audio_b64=audio_b64,
            dry_run=dry_run,
            confirm=confirm,
            use_vision=False,
        )

    def _loop(
        self,
        task: str,
        *,
        executables: tuple[str, ...],
        audio_b64: str | None,
        dry_run: bool,
        confirm: ConfirmCallback | None,
        use_vision: bool,
    ) -> AgentResult:
        observation = ""
        for step in range(1, self._max_steps + 1):
            image_b64: str | None = None
            if use_vision and step == 1:
                image_b64 = self._safe_screenshot()

            request = PlanRequest(
                prompt=task,
                executables=executables,
                observation=observation,
                image_b64=image_b64,
                audio_b64=audio_b64 if step == 1 else None,
            )

            started = time.perf_counter()
            try:
                action = self._provider.plan(request)
            except (ValueError, TypeError) as exc:
                self._record(
                    "plan_invalid",
                    {"step": step, "duration_ms": self._elapsed_ms(started), "error": str(exc)},
                )
                if step >= self._max_steps:
                    return AgentResult("failed", steps=step, error=str(exc))
                observation = f"Previous output was invalid: {exc}. Return valid JSON only."
                continue
            except Exception as exc:  # noqa: BLE001 - provider transport and HTTP errors land here
                self._record(
                    "plan_error",
                    {"step": step, "duration_ms": self._elapsed_ms(started), "error": str(exc)},
                )
                return AgentResult("failed", steps=step, error=str(exc))
            self._record(
                "plan",
                {"step": step, "duration_ms": self._elapsed_ms(started), "action": action.action},
            )

            if action.action == "clarify":
                return AgentResult("clarified", action=action, steps=step)
            if action.action == "refuse":
                return AgentResult("refused", action=action, steps=step)

            decision = check_action(action)
            self._record(
                "safety", {"step": step, "allowed": decision.allowed, "reason": decision.reason}
            )
            if not decision.allowed:
                return AgentResult("blocked", action=action, steps=step, error=decision.reason)

            if dry_run:
                return AgentResult("planned", action=action, steps=step)

            if confirm is not None and not confirm(action):
                return AgentResult("cancelled", action=action, steps=step)

            started = time.perf_counter()
            try:
                result_text = self._execute(action)
            except Exception as exc:  # noqa: BLE001 - executor failures feed the correction loop
                self._record(
                    "execute_error",
                    {"step": step, "duration_ms": self._elapsed_ms(started), "error": str(exc)},
                )
                if step >= self._max_steps:
                    return AgentResult("exhausted", action=action, steps=step, error=str(exc))
                observation = f"Action {action.action} failed: {exc}. Plan a correction."
                continue
            self._record(
                "execute",
                {
                    "step": step,
                    "duration_ms": self._elapsed_ms(started),
                    "action": action.action,
                    "result": result_text[:200],
                },
            )
            return AgentResult(
                "done", action=action, observation=self._windows_text(result_text), steps=step
            )

        return AgentResult("exhausted", steps=self._max_steps)

    def _execute(self, action: PlannedAction) -> str:
        if action.action == "launch":
            return self._executor.launch(action.argv)
        if action.action == "click":
            if action.x is None or action.y is None:
                raise RuntimeError("click without coordinates reached the executor")
            return self._executor.click(action.x, action.y)
        if action.action == "type":
            return self._executor.type_text(action.text)
        if action.action == "focus":
            return self._executor.focus(action.query or action.executable)
        raise RuntimeError(f"unexecutable action reached the executor: {action.action}")

    def _safe_screenshot(self) -> str | None:
        try:
            return self._executor.screenshot_b64()
        except Exception:  # noqa: BLE001 - vision is optional, absence is not a failure
            return None

    def _windows_text(self, fallback: str) -> str:
        try:
            titles = self._executor.windows()
        except Exception:  # noqa: BLE001 - observation is best-effort context
            return fallback
        return "; ".join(titles) if titles else fallback

    def _record(self, event: str, data: dict[str, object]) -> None:
        if self._timing is not None:
            self._timing.record(event, data)

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return round((time.perf_counter() - started) * 1000.0, 2)
