"""Agent loop: plan, pass the safety gate, confirm, execute, observe."""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from src.core.grounder import Grounder, localize_coords
from src.core.protocol import PlannedAction, PlanRequest, normalize_key
from src.core.safety import check_action, check_task, task_needs_clarification
from src.core.timing import TimingLog
from src.providers.base import Provider

AgentStatus = Literal[
    "done", "planned", "clarified", "refused", "blocked", "cancelled", "failed", "exhausted"
]

ConfirmCallback = Callable[[PlannedAction], bool]


class Executor(Protocol):
    """Platform capabilities the agent loop depends on."""

    def launch(self, argv: tuple[str, ...]) -> str:
        """Launch a program detached and return an observation string."""
        ...

    def click(self, x: int, y: int, button: str = "left") -> str:
        """Click at pixel coordinates with the named button (left/right/middle)."""
        ...

    def key(self, key: str) -> str:
        """Press a single named key and return an observation string."""
        ...

    def mouse_move(self, x: int, y: int) -> str:
        """Move the pointer to pixel coordinates without clicking."""
        ...

    def double_click(self, x: int, y: int, button: str = "left") -> str:
        """Double-click at pixel coordinates with the named button."""
        ...

    def hold_key(self, key: str, duration_ms: int) -> str:
        """Hold a single key down for a duration, then release it."""
        ...

    def mouse_hold(self, x: int, y: int, button: str, duration_ms: int) -> str:
        """Hold a mouse button down at pixel coordinates, then release."""
        ...

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str, duration_ms: int) -> str:
        """Drag with a held button from the first pixel point to the second."""
        ...

    def click_by_name(self, name: str) -> str:
        """Click an accessible element by name and return an observation string."""
        ...

    def type_text(self, text: str) -> str:
        """Type text into the focused window and return an observation string."""
        ...

    def focus(self, query: str) -> str:
        """Focus a window matching query and return an observation string."""
        ...

    def scroll(self, delta_x: int, delta_y: int) -> str:
        """Scroll by wheel deltas and return an observation string."""
        ...

    def hotkey(self, keys: tuple[str, ...]) -> str:
        """Press a key chord and return an observation string."""
        ...

    def windows(self) -> tuple[str, ...]:
        """List open window titles."""
        ...

    def screenshot_b64(self, monitor: int | None = None) -> str | None:
        """Return a base64 PNG screenshot, or None when unavailable.

        ``monitor`` optionally selects a display index (0-based) instead
        of the active window.
        """
        ...

    def screen_size(self) -> tuple[int, int]:
        """Return the screen size in pixels, used to scale relative clicks."""
        ...

    def window_geometry(self) -> tuple[int, int, int, int]:
        """Return the captured window geometry (x, y, width, height)."""
        ...


@dataclass(frozen=True)
class AgentResult:
    """Outcome of one agent run."""

    status: AgentStatus
    action: PlannedAction | None = None
    observation: str = ""
    steps: int = 0
    error: str = ""
    run_id: str = ""


class Agent:
    """Runs the plan, safety, confirm, execute, observe loop."""

    def __init__(
        self,
        provider: Provider,
        executor: Executor,
        timing: TimingLog | None = None,
        max_steps: int = 3,
        grounder: Grounder | None = None,
    ) -> None:
        self._provider = provider
        self._executor = executor
        self._timing = timing
        self._max_steps = max(1, max_steps)
        self._grounder = grounder

    def run(
        self,
        task: str,
        executables: tuple[str, ...] = (),
        *,
        dry_run: bool = False,
        confirm: ConfirmCallback | None = None,
        use_vision: bool = False,
        observation: str = "",
    ) -> AgentResult:
        """Run one text task through the loop.

        ``observation`` seeds the first plan request with caller-held
        context, such as the previous task in this window session.
        """
        run_id = uuid.uuid4().hex
        self._record(
            "run_start",
            {
                "task": task[:240],
                "dry_run": dry_run,
                "use_vision": use_vision,
                "has_history": bool(observation),
                "max_steps": self._max_steps,
                "provider": type(self._provider).__name__,
            },
            run_id,
        )
        task_decision = check_task(task)
        if not task_decision.allowed:
            self._record(
                "safety",
                {
                    "step": 0,
                    "allowed": False,
                    "reason": task_decision.reason,
                    "source": "task_prefilter",
                    "executable": "",
                },
                run_id,
            )
            result = AgentResult(
                "refused",
                action=PlannedAction(action="refuse", reason=task_decision.reason),
                steps=0,
                error=task_decision.reason,
            )
        elif not use_vision and task_needs_clarification(task):
            reason = "request asks a question with no desktop action"
            self._record("clarify_prefilter", {"step": 0, "reason": reason}, run_id)
            result = AgentResult(
                "clarified",
                action=PlannedAction(action="clarify", reason=reason),
                steps=0,
            )
        else:
            result = self._loop(
                task,
                executables=executables,
                dry_run=dry_run,
                confirm=confirm,
                use_vision=use_vision,
                observation=observation,
                run_id=run_id,
            )
        result = replace(result, run_id=run_id)
        end_data: dict[str, object] = {"status": result.status, "steps": result.steps}
        if result.error:
            end_data["error"] = result.error
        self._record("run_end", end_data, run_id)
        return result

    def _loop(
        self,
        task: str,
        *,
        executables: tuple[str, ...],
        dry_run: bool,
        confirm: ConfirmCallback | None,
        use_vision: bool,
        observation: str,
        run_id: str,
    ) -> AgentResult:
        for step in range(1, self._max_steps + 1):
            image_b64: str | None = None
            if use_vision:
                image_b64 = self._safe_screenshot()

            request = PlanRequest(
                prompt=task,
                executables=executables,
                observation=observation,
                image_b64=image_b64,
            )

            started = time.perf_counter()
            try:
                action = self._provider.plan(request)
            except (ValueError, TypeError) as exc:
                self._record(
                    "plan_invalid",
                    {
                        "step": step,
                        "duration_ms": self._elapsed_ms(started),
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:300],
                    },
                    run_id,
                )
                if step >= self._max_steps:
                    return AgentResult("failed", steps=step, error=str(exc))
                observation = f"Previous output was invalid: {exc}. Return valid JSON only."
                continue
            except Exception as exc:  # noqa: BLE001 - provider transport and HTTP errors land here
                self._record(
                    "plan_error",
                    {
                        "step": step,
                        "duration_ms": self._elapsed_ms(started),
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:300],
                    },
                    run_id,
                )
                return AgentResult("failed", steps=step, error=str(exc))
            if (
                action.action in ("click", "double_click", "mouse_hold", "drag")
                and self._grounder is not None
                and image_b64
            ):
                coords = localize_coords(
                    self._grounder, image_b64, action.query or task, self._timing
                )
                if coords is not None:
                    action = replace(action, x=coords[0], y=coords[1])
            if action.action in ("click", "double_click", "mouse_hold", "drag") and step == 1:
                # Explicit button words in the request outrank the planner's
                # button choice on the first step; later correction steps
                # keep whatever the planner returns.
                lowered = task.lower()
                if "middle click" in lowered:
                    action = replace(action, button="middle")
                elif "right click" in lowered:
                    action = replace(action, button="right")
            self._record(
                "plan",
                {
                    "step": step,
                    "duration_ms": self._elapsed_ms(started),
                    "action": action.action,
                    "argv": list(action.argv),
                    "x": action.x,
                    "y": action.y,
                    "button": action.button,
                    "query": action.query[:120],
                    "reason": action.reason[:200],
                },
                run_id,
            )

            if action.action == "clarify":
                return AgentResult("clarified", action=action, steps=step)
            if action.action == "refuse":
                return AgentResult("refused", action=action, steps=step)

            decision = check_action(action)
            self._record(
                "safety",
                {
                    "step": step,
                    "allowed": decision.allowed,
                    "reason": decision.reason,
                    "executable": action.executable,
                },
                run_id,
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
                    {
                        "step": step,
                        "duration_ms": self._elapsed_ms(started),
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:500],
                    },
                    run_id,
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
                run_id,
            )
            return AgentResult(
                "done", action=action, observation=self._windows_text(result_text), steps=step
            )

        return AgentResult("exhausted", steps=self._max_steps)

    def _execute(self, action: PlannedAction) -> str:
        if action.action == "launch":
            return self._executor.launch(action.argv)
        if action.action == "click":
            pixel_x, pixel_y = self._pixel_for(action.x, action.y)
            return self._executor.click(pixel_x, pixel_y, action.button)
        if action.action == "double_click":
            pixel_x, pixel_y = self._pixel_for(action.x, action.y)
            return self._executor.double_click(pixel_x, pixel_y, action.button)
        if action.action == "mouse_move":
            pixel_x, pixel_y = self._pixel_for(action.x, action.y)
            return self._executor.mouse_move(pixel_x, pixel_y)
        if action.action == "mouse_hold":
            pixel_x, pixel_y = self._pixel_for(action.x, action.y)
            return self._executor.mouse_hold(pixel_x, pixel_y, action.button, action.duration_ms)
        if action.action == "drag":
            x1, y1 = self._pixel_for(action.x, action.y)
            x2, y2 = self._pixel_for(action.x2, action.y2)
            return self._executor.drag(x1, y1, x2, y2, action.button, action.duration_ms)
        if action.action == "hold_key":
            return self._executor.hold_key(normalize_key(action.text), action.duration_ms)
        if action.action == "click_by_name":
            if not action.query:
                raise RuntimeError("click_by_name without a name reached the executor")
            return self._executor.click_by_name(action.query)
        if action.action == "type":
            return self._executor.type_text(action.text)
        if action.action == "focus":
            return self._executor.focus(action.query or action.executable)
        if action.action == "scroll":
            return self._executor.scroll(action.x or 0, action.y or 0)
        if action.action == "hotkey":
            keys = tuple(token.strip() for token in action.text.split("+") if token.strip())
            if not keys:
                raise RuntimeError("hotkey without keys reached the executor")
            return self._executor.hotkey(keys)
        if action.action == "key":
            return self._executor.key(normalize_key(action.text))
        raise RuntimeError(f"unexecutable action reached the executor: {action.action}")

    def _pixel_for(self, x: int | None, y: int | None) -> tuple[int, int]:
        """Convert relative 0-1000 coordinates to captured-window pixels."""
        if x is None or y is None:
            raise RuntimeError("point action without coordinates reached the executor")
        win_x, win_y, win_w, win_h = self._window_geometry()
        pixel_x = min(win_x + win_w - 1, max(win_x, round(win_x + x / 1000 * win_w)))
        pixel_y = min(win_y + win_h - 1, max(win_y, round(win_y + y / 1000 * win_h)))
        return pixel_x, pixel_y

    def _window_geometry(self) -> tuple[int, int, int, int]:
        """Captured-window geometry, falling back to the full screen."""
        method = getattr(self._executor, "window_geometry", None)
        if callable(method):
            try:
                win_x, win_y, win_w, win_h = method()
                if win_w > 0 and win_h > 0:
                    return int(win_x), int(win_y), int(win_w), int(win_h)
            except Exception:  # noqa: BLE001 - fall back to the full screen frame
                return (0, 0, *self._screen_size())
        return (0, 0, *self._screen_size())

    def _screen_size(self) -> tuple[int, int]:
        """Executor screen size, falling back to a 1000x1000 relative frame."""
        method = getattr(self._executor, "screen_size", None)
        if callable(method):
            try:
                width, height = method()
                if width > 0 and height > 0:
                    return int(width), int(height)
            except Exception:  # noqa: BLE001 - fall back to the relative frame itself
                return (1000, 1000)
        return (1000, 1000)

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

    def _record(self, event: str, data: dict[str, object], run_id: str = "") -> None:
        if self._timing is not None:
            merged = {"run_id": run_id, **data} if run_id else data
            self._timing.record(event, merged)

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return round((time.perf_counter() - started) * 1000.0, 2)
