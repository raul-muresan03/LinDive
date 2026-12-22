"""Tkinter desktop shell for LinDive. Run with: uv run python -m src.app"""

import base64
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import tkinter as tk
import unicodedata
import urllib.request
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk
from typing import Any

from src.core.agent import Agent, Executor
from src.core.decider import Decider, decide_label
from src.core.executables import collect_desktop_apps, collect_executables
from src.core.grounder import Grounder
from src.core.protocol import PlannedAction, PlanRequest
from src.core.safety import check_action
from src.core.timing import TimingLog
from src.platform.fake import FakePlatform
from src.platform.subprocess_client import SubprocessPlatformClient
from src.platform.x11 import X11Platform
from src.providers.base import Provider
from src.providers.decider import OllamaDecider
from src.providers.fake import FakeProvider
from src.providers.grounder import OllamaGrounder
from src.providers.ollama import OllamaProvider

Event = tuple[str, Any]

BG = "#101216"
SURFACE = "#171a20"
RAISED = "#1d2129"
BORDER = "#2a2f3a"
TEXT = "#e8eaed"
MUTED = "#9aa3b2"
ACCENT = "#2563eb"
ACCENT_ACTIVE = "#1d4ed8"
LOG_BG = "#0b0d10"
LOG_TEXT = "#d7e0ea"
OK_TEXT = "#7ee08a"
ERR_TEXT = "#ff8a80"
TITLE_FONT = ("Sans", 15, "bold")
BODY_FONT = ("Sans", 10)
SMALL_FONT = ("Sans", 9)
LOG_FONT = ("DejaVu Sans Mono", 10)


def describe_action(action: PlannedAction) -> str:
    """One-line human summary of a planned action."""
    if action.action == "launch":
        summary = "launch " + " ".join(action.argv)
    elif action.action == "click":
        summary = f"click at {action.x},{action.y}"
        if action.button != "left":
            summary = f"{action.button} click at {action.x},{action.y}"
    elif action.action == "click_by_name":
        summary = f"click element {action.query!r}"
    elif action.action == "type":
        summary = f"type {action.text[:80]!r}"
    elif action.action == "focus":
        summary = f"focus window matching {action.query!r}"
    elif action.action == "scroll":
        summary = f"scroll {action.x},{action.y}"
    elif action.action == "hotkey":
        summary = f"hotkey {action.text}"
    elif action.action == "key":
        summary = f"press key {action.text}"
    elif action.action == "double_click":
        summary = f"double click at {action.x},{action.y}"
        if action.button != "left":
            summary = f"{action.button} double click at {action.x},{action.y}"
    elif action.action == "mouse_move":
        summary = f"move mouse to {action.x},{action.y}"
    elif action.action == "hold_key":
        summary = f"hold key {action.text} for {action.duration_ms}ms"
    elif action.action == "mouse_hold":
        summary = f"{action.button} hold at {action.x},{action.y} for {action.duration_ms}ms"
    elif action.action == "drag":
        summary = (
            f"drag {action.button} from {action.x},{action.y} "
            f"to {action.x2},{action.y2} over {action.duration_ms}ms"
        )
    else:
        summary = action.action
    return f"{summary} ({action.reason})" if action.reason else summary


def _marker_box(
    x: int, y: int, image_w: int, image_h: int, canvas_w: int, canvas_h: int
) -> tuple[int, int, int, int]:
    """Rectangle (in canvas pixels) marking a relative 0-1000 click point."""
    center_x = round(x / 1000 * canvas_w)
    center_y = round(y / 1000 * canvas_h)
    radius = 14
    return (
        max(0, center_x - radius),
        max(0, center_y - radius),
        center_x + radius,
        center_y + radius,
    )


CURSOR_SIZE = 64
CURSOR_TIP = (24, 24)
LIVE_VIEW_INTERVAL_S = 0.25


def cursor_trail_points(
    start: tuple[int, int], target: tuple[int, int], steps: int = 18
) -> list[tuple[int, int]]:
    """Straight-line points from start to target, both ends included."""
    steps = max(1, steps)
    return [
        (
            round(start[0] + (target[0] - start[0]) * index / steps),
            round(start[1] + (target[1] - start[1]) * index / steps),
        )
        for index in range(steps + 1)
    ]


_CURSOR_HELPER_PATH = Path(__file__).parent / "platform" / "cursor_overlay.py"


def cursor_overlay_command(
    start: tuple[int, int], target: tuple[int, int]
) -> tuple[list[str], str]:
    """System-python Qt helper argv plus JSON payload for one cursor glide."""
    payload = json.dumps(
        {
            "points": [list(point) for point in cursor_trail_points(start, target)],
            "tip": list(CURSOR_TIP),
            "size": CURSOR_SIZE,
        }
    )
    return ["/usr/bin/python3", str(_CURSOR_HELPER_PATH)], payload


def _run_cursor_overlay(start: tuple[int, int], target: tuple[int, int]) -> None:
    """Play one cursor glide via the Qt helper; silent no-op on any failure."""
    try:
        argv, payload = cursor_overlay_command(start, target)
        subprocess.run(
            argv,
            input=payload,
            text=True,
            timeout=10,
            check=False,
            capture_output=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        return


def _pointer_position() -> tuple[int, int] | None:
    """Current real pointer position via xdotool, or None when unavailable."""
    try:
        output = subprocess.run(
            ["xdotool", "getmouselocation", "--shell"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    x_match = re.search(r"^X=(-?\d+)$", output, re.MULTILINE)
    y_match = re.search(r"^Y=(-?\d+)$", output, re.MULTILINE)
    if x_match and y_match:
        return (int(x_match.group(1)), int(y_match.group(1)))
    return None


def animate_agent_cursor(root: tk.Misc, start: tuple[int, int], target: tuple[int, int]) -> None:
    """Glide a software agent cursor from start to target, pulse, remove it.

    Rendering lives in a small Qt helper under system python: Tk alpha is
    ignored on this X11 build, and both XShape and a copied-background
    Tk patch left a visible square live. The helper draws the arrow from
    code (no image asset), is click-through, and never moves the user's
    real pointer. Any helper failure skips the glide silently. ``root``
    is kept for call-site compatibility; the helper owns its own window.
    """
    _run_cursor_overlay(start, target)


def make_confirm(events: queue.Queue[Event]) -> Callable[[PlannedAction], bool]:
    """Confirmation callback for the agent worker thread.

    Posts a confirm event to the UI thread and blocks until the user
    answers it. Only an explicit Execute click returns True.
    """

    def confirm(action: PlannedAction) -> bool:
        done = threading.Event()
        holder: dict[str, bool] = {"ok": False}
        events.put(("confirm", (action, done, holder)))
        done.wait()
        return holder["ok"]

    return confirm


def _normalize_text(text: str) -> str:
    """Lowercase ASCII form, accents stripped, for keyword matching."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()


def doctor_lines() -> list[str]:
    """Report prerequisite presence with the exact fix for each absence."""
    lines: list[str] = []
    display = os.environ.get("DISPLAY")
    lines.append(
        f"DISPLAY: {display}" if display else "DISPLAY: MISSING (an X11 session is required)"
    )
    for tool, package in (
        ("wmctrl", "wmctrl"),
        ("xdotool", "xdotool"),
        ("arecord", "alsa-utils"),
        ("convert", "imagemagick"),
        ("xwininfo", "x11-utils"),
    ):
        found = shutil.which(tool)
        lines.append(f"{tool}: {found or f'MISSING (sudo nala install {package})'}")
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as response:
            models = json.load(response).get("models", [])
        lines.append(f"Ollama: reachable ({len(models)} models)")
    except Exception:  # noqa: BLE001 - doctor reports, never raises
        lines.append("Ollama: unreachable (start Ollama, or tick Fake provider for offline tests)")
    return lines


def _needs_vision(task: str) -> bool:
    """Click-like tasks get a screenshot; plain launches do not need one."""
    normalized = _normalize_text(task)
    return any(word in normalized for word in ("click", "tap", "button", "apasa", "buton"))


def effective_model(task: str, model: str | None, use_vision: bool | None) -> tuple[str, bool]:
    """Selected model, switching the default text model for vision clicks.

    gemma4:e2b is the measured default for text planning but scored 0/3
    on the synthetic grounding probe; qwen3-vl:2b-instruct scored 3/3.
    Only the default switches: an explicitly chosen other model stands.
    Returns (model, switched).
    """
    selected = model or os.environ.get("LINDIVE_MODEL", "gemma4:e2b")
    needs_vision = _needs_vision(task) if use_vision is None else use_vision
    if needs_vision and selected == "gemma4:e2b":
        return "qwen3-vl:2b-instruct", True
    return selected, False


class _InstantProvider:
    """Provider that returns one pre-matched action without a model call."""

    def __init__(self, action: PlannedAction) -> None:
        self._action = action
        self._used = False

    def plan(self, request: PlanRequest) -> PlannedAction:
        """Return the instant action once; clarify instead of repeating it."""
        if self._used:
            return PlannedAction(action="clarify", reason="instant action already tried and failed")
        self._used = True
        return self._action


class _DeciderProvider:
    """Provider that returns the decider's terminal label, no planner call."""

    def __init__(self, label: str) -> None:
        self._label = label

    def plan(self, request: PlanRequest) -> PlannedAction:
        """Return clarify or refuse for the decider's terminal label."""
        action = "clarify" if self._label == "clarify" else "refuse"
        return PlannedAction(
            action=action, reason=f"decider classified this request as {self._label}"
        )


_OPEN_VERBS: frozenset[str] = frozenset(
    {
        "open",
        "launch",
        "start",
        "show",
        "bring",
        "deschide",
        "deschid",
        "lanseaza",
        "porneste",
        "pornesc",
        "arata",
    }
)


def instant_action(
    task: str,
    catalog: tuple[str, ...],
    history: str = "",
) -> PlannedAction | None:
    """Match obvious commands against the app catalog without a model.

    Covers scroll directions, open/launch of a catalogued app (by
    executable or display name), and "again" resolved from the last
    launched executable in the session history. Anything else returns
    None and the caller falls through to the model planner.
    """
    normalized = _normalize_text(task).strip()
    tokens = re.findall(r"[a-z0-9]+", normalized)
    if "scroll down" in normalized or "deruleaza in jos" in normalized:
        return PlannedAction(action="scroll", x=0, y=3, reason="instant scroll")
    if "scroll up" in normalized or "deruleaza in sus" in normalized:
        return PlannedAction(action="scroll", x=0, y=-3, reason="instant scroll")
    if "scroll right" in normalized:
        return PlannedAction(action="scroll", x=3, y=0, reason="instant scroll")
    if "scroll left" in normalized:
        return PlannedAction(action="scroll", x=-3, y=0, reason="instant scroll")
    if "again" in tokens or "din nou" in normalized:
        match = re.search(r"Last action: launch (\S+)", history)
        if match:
            return PlannedAction(action="launch", argv=(match.group(1),), reason="instant again")
        return None
    if not any(token in _OPEN_VERBS for token in tokens):
        return None
    best: tuple[int, str] | None = None
    for entry in catalog:
        if " (" in entry:
            executable, display = entry.split(" (", 1)
            display = display.rstrip(")")
        else:
            executable = display = entry
        exec_lower = executable.lower()
        name_lower = display.lower()
        if exec_lower in normalized:
            score = 3
        elif name_lower in normalized:
            score = 2
        elif any(
            len(token) >= 5
            and token not in _OPEN_VERBS
            and (token in name_lower or name_lower in token)
            for token in tokens
        ):
            score = 1
        else:
            continue
        if best is None or score > best[0]:
            best = (score, executable)
    if best is None:
        return None
    return PlannedAction(action="launch", argv=(best[1],), reason="instant open")


def run_task(
    task: str,
    *,
    dry_run: bool,
    use_fake: bool,
    events: queue.Queue[Event],
    executables: tuple[str, ...] | None = None,
    fake_image_b64: str | None = None,
    timing: TimingLog | None = None,
    history: str = "",
    use_vision: bool | None = None,
    model: str | None = None,
    cancel_holder: dict[str, Any] | None = None,
    executor: Executor | None = None,
    decider: Decider | None = None,
    use_decider: bool = False,
    grounder: Grounder | None = None,
    use_grounder: bool = False,
) -> None:
    """Run one task on a worker thread. All UI updates go through the queue.

    A caller-passed executor is reused across runs and never closed here
    (the GUI passes one persistent client so the platform session keeps
    its target-window binding between prompts); a locally created one is
    closed at the end of the run.
    """
    entries = (
        executables
        if executables is not None
        else (collect_desktop_apps() or collect_executables())
    )
    instant = None if use_fake else instant_action(task, entries, history)
    provider: Provider
    owns_executor = executor is None
    vision = _needs_vision(task) if use_vision is None else use_vision
    selected_model, switched_model = effective_model(task, model, vision)
    effective_timing = timing or TimingLog(Path(".lindive") / "timing.jsonl")
    label: str | None = None
    if use_decider and not use_fake and instant is None:
        label = decide_label(
            decider if decider is not None else OllamaDecider(), task, effective_timing
        )
    if label in ("clarify", "refuse"):
        provider = _DeciderProvider(label)
        if executor is None:
            executor = SubprocessPlatformClient()
    elif executor is not None:
        if instant is not None:
            provider = _InstantProvider(instant)
        else:
            provider = OllamaProvider(model=selected_model)
    elif use_fake:
        provider = FakeProvider()
        executor = FakePlatform(image_b64=fake_image_b64)
    elif instant is not None:
        provider = _InstantProvider(instant)
        executor = SubprocessPlatformClient()
    else:
        provider = OllamaProvider(model=selected_model)
        executor = SubprocessPlatformClient()
    if cancel_holder is not None:
        cancel_holder["executor"] = executor
    active_grounder = grounder
    if active_grounder is None and use_grounder:
        active_grounder = OllamaGrounder()
    agent = Agent(
        provider,
        executor,
        timing=effective_timing,
        grounder=active_grounder,
    )
    try:
        events.put(("log", f"You: {task}"))
        if label is not None:
            events.put(("log", f"Decider: {label}"))
        if (
            switched_model
            and instant is None
            and not use_fake
            and label not in ("clarify", "refuse")
        ):
            events.put(
                (
                    "log",
                    (
                        f"Model: {selected_model} for vision click "
                        "(default gemma4:e2b grounding measured 0/3)"
                    ),
                )
            )
        observation = history
        if label is not None and label not in ("clarify", "refuse", "plan"):
            observation = f"Decider classified this request as {label}. {history}".strip()
        result = agent.run(
            task,
            entries,
            dry_run=dry_run,
            confirm=make_confirm(events),
            observation=observation,
            use_vision=vision,
        )
        if result.action is not None:
            events.put(("log", f"Plan [{result.status}]: {describe_action(result.action)}"))
            decision = check_action(result.action)
            verdict = "allowed" if decision.allowed else "blocked"
            events.put(("log", f"Safety: {verdict} - {decision.reason}"))
        else:
            events.put(("log", f"Result [{result.status}]"))
        if result.error:
            events.put(("log", f"Error: {result.error}"))
        if result.observation:
            events.put(("log", f"Observation: {result.observation}"))
        events.put(
            (
                "result",
                {
                    "task": task,
                    "status": result.status,
                    "action": describe_action(result.action)
                    if result.action is not None
                    else result.status,
                    "action_kind": result.action.action if result.action is not None else None,
                },
            )
        )
        if result.status == "done":
            shot = executor.screenshot_b64()
            if shot:
                events.put(("screenshot", shot))
    except Exception as exc:  # noqa: BLE001 - worker boundary: failures become log events
        events.put(("log", f"Error: {exc}"))
    finally:
        if owns_executor and isinstance(executor, SubprocessPlatformClient):
            executor.close()
        events.put(("done", None))


_WHISPER_CACHE: dict[str, Any] = {}

Transcriber = Callable[[Path], str]


def transcribe(path: Path, model_name: str = "base") -> str:
    """Transcribe one wav file locally with faster-whisper."""
    from faster_whisper import WhisperModel

    if model_name not in _WHISPER_CACHE:
        _WHISPER_CACHE[model_name] = WhisperModel(model_name, device="cpu", compute_type="int8")
    model = _WHISPER_CACHE[model_name]
    segments, _info = model.transcribe(str(path))
    return "".join(segment.text for segment in segments).strip()


def start_recording(path: Path) -> subprocess.Popen[bytes]:
    """Start arecord writing a 16 kHz mono wav file."""
    return subprocess.Popen(
        ["arecord", "-q", "-t", "wav", "-f", "S16_LE", "-r", "16000", "-c", "1", str(path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def stop_recording(proc: subprocess.Popen[bytes]) -> None:
    """Stop arecord and wait for it to finish the wav file."""
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def voice_worker(
    proc: Any,
    path: Path,
    events: queue.Queue[Event],
    transcribe_fn: Transcriber = transcribe,
) -> None:
    """Stop recording, transcribe, post the text. Never starts a run."""
    try:
        stop_recording(proc)
        text = transcribe_fn(path)
        if text:
            events.put(("log", f"Voice: {text!r} (edit in Task, then press Run)"))
            events.put(("transcript", text))
        else:
            events.put(("log", "Voice: no speech recognized."))
    except Exception as exc:  # noqa: BLE001 - worker boundary: failures become log events
        events.put(("log", f"Voice error: {exc}"))
    finally:
        events.put(("mic_done", None))


MODEL_OPTIONS: tuple[str, ...] = (
    "gemma4:e2b",
    "qwen3-vl:2b",
    "qwen3-vl:2b-instruct",
    "qwen3.5:2b",
    "qwen3.5:4b",
    "qwen3-vl:4b",
)


def warmup_model(
    model: str,
    events: queue.Queue[Event],
    provider_factory: Callable[..., Provider] = OllamaProvider,
) -> None:
    """Load the selected model in the background so the first task is fast."""
    for line in doctor_lines():
        events.put(("log", f"Doctor: {line}"))
    start = time.perf_counter()
    try:
        provider = provider_factory(model=model)
        action = provider.plan(PlanRequest(prompt="Open Brave", executables=collect_desktop_apps()))
        elapsed = time.perf_counter() - start
        events.put(("log", f"Model ready: {model} ({elapsed:.1f}s, planned {action.action})"))
    except Exception as exc:  # noqa: BLE001 - warmup failure is reported, never fatal
        events.put(("log", f"Model warmup failed ({model}): {exc}"))


class HotkeyParser:
    """Parse `xinput test-xi2 --root` key events into app hotkey kinds."""

    def __init__(self) -> None:
        self._detail: int | None = None

    def feed(self, line: str) -> str | None:
        """Consume one xinput output line; return a hotkey kind or None."""
        detail_match = re.search(r"detail:\s*(\d+)", line)
        if detail_match:
            self._detail = int(detail_match.group(1))
            return None
        if self._detail is None or "modifiers:" not in line:
            return None
        modifier_match = re.search(r"(?:effective|base) 0x([0-9a-fA-F]+)", line)
        modifiers = int(modifier_match.group(1), 16) if modifier_match else 0
        detail = self._detail
        self._detail = None
        if detail == 9:
            return "hotkey_esc"
        if detail == 65 and modifiers & 0x4:
            return "hotkey_mic"
        return None


def hotkey_listener(proc: subprocess.Popen[str], events: queue.Queue[Event]) -> None:
    """Forward parsed global X11 hotkeys from an xinput process to the UI."""
    if proc.stdout is None:
        return
    parser = HotkeyParser()
    for line in proc.stdout:
        kind = parser.feed(line)
        if kind is not None:
            events.put((kind, None))


def _style_button(
    widget: tk.Button, primary: bool = False, padx: int = 14, pady: int = 5
) -> tk.Button:
    """Apply the flat theme to a button; primary is the one accent action."""
    widget.configure(
        bg=ACCENT if primary else RAISED,
        fg="white" if primary else TEXT,
        activebackground=ACCENT_ACTIVE if primary else BORDER,
        activeforeground="white" if primary else TEXT,
        relief="flat",
        borderwidth=0,
        padx=padx,
        pady=pady,
        font=("Sans", 10, "bold") if primary else BODY_FONT,
        cursor="hand2",
    )
    return widget


class LinDiveApp:
    """One window: task entry, dry-run toggle, confirm dialog, log, screenshot."""

    def __init__(self, root: tk.Tk) -> None:
        self._root = root
        root.title("LinDive")
        root.geometry("920x680")
        root.configure(bg=BG)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(
            "TCombobox",
            fieldbackground=RAISED,
            background=RAISED,
            foreground=TEXT,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=4,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", RAISED)],
            foreground=[("readonly", TEXT)],
        )

        self._events: queue.Queue[Event] = queue.Queue()
        self._timing = TimingLog(Path(".lindive") / "timing.jsonl")
        self._cancel_holder: dict[str, Any] = {}
        # One platform session for the window lifetime: its target-window
        # binding survives between prompts (open Calculator, then click).
        self._session_executor: SubprocessPlatformClient | None = None
        self._confirm_dialog: tk.Toplevel | None = None
        self._last_context = ""
        self._running = False
        self._pending: tuple[threading.Event, dict[str, bool]] | None = None
        self._pending_action: PlannedAction | None = None
        self._photo: tk.PhotoImage | None = None
        self._marker_photo: tk.PhotoImage | None = None
        self._recording_proc: subprocess.Popen[bytes] | None = None
        self._recording_path: Path | None = None
        self._hotkey_proc: subprocess.Popen[str] | None = None

        self._dry_run = tk.BooleanVar(value=True)
        self._fake = tk.BooleanVar(value=False)
        self._decider_var = tk.BooleanVar(value=True)
        self._grounder_var = tk.BooleanVar(value=True)
        self._live_var = tk.BooleanVar(value=False)
        self._live_view_on = threading.Event()
        self._tray_var = tk.BooleanVar(value=False)
        self._tray_window: tk.Toplevel | None = None
        default_model = os.environ.get("LINDIVE_MODEL", "gemma4:e2b")
        self._model_var = tk.StringVar(value=default_model)
        model_values = (default_model, *(m for m in MODEL_OPTIONS if m != default_model))

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=12, pady=(10, 2))
        tk.Label(header, text="LinDive", font=TITLE_FONT, bg=BG, fg=TEXT).pack(side="left")
        tk.Label(header, text="Local desktop agent", font=SMALL_FONT, bg=BG, fg=MUTED).pack(
            side="left", padx=(10, 0)
        )
        self._status_label = tk.Label(
            header, text="Loading model...", font=SMALL_FONT, bg=BG, fg=MUTED
        )
        self._status_label.pack(side="right")

        tk.Label(root, text="Task", font=SMALL_FONT, bg=BG, fg=MUTED).pack(
            anchor="w", padx=12, pady=(8, 0)
        )
        self._entry = tk.Entry(
            root,
            bg=SURFACE,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=("Sans", 11),
        )
        self._entry.pack(fill="x", padx=12, pady=(4, 6), ipady=6)
        self._entry.bind("<Return>", lambda _event: self._start_run())
        self._entry.focus_set()
        root.bind("<Escape>", lambda _event: self._cancel_current())
        root.bind("<Control-space>", lambda _event: self._toggle_mic())

        controls = tk.Frame(root, bg=BG)
        controls.pack(fill="x", padx=12, pady=6)
        check_style: dict[str, Any] = {
            "bg": BG,
            "fg": TEXT,
            "activebackground": BG,
            "activeforeground": TEXT,
            "selectcolor": RAISED,
            "font": BODY_FONT,
        }
        tk.Checkbutton(controls, text="Dry-run", variable=self._dry_run, **check_style).pack(
            side="left"
        )
        tk.Checkbutton(controls, text="Fake provider", variable=self._fake, **check_style).pack(
            side="left", padx=6
        )
        tk.Label(controls, text="Model", font=SMALL_FONT, bg=BG, fg=MUTED).pack(
            side="left", padx=(12, 4)
        )
        ttk.Combobox(
            controls,
            textvariable=self._model_var,
            values=model_values,
            state="readonly",
            width=12,
        ).pack(side="left")
        self._mic_button = _style_button(tk.Button(controls, text="Mic", command=self._toggle_mic))
        self._mic_button.pack(side="left", padx=8)
        tk.Checkbutton(controls, text="Decider", variable=self._decider_var, **check_style).pack(
            side="left", padx=6
        )
        tk.Checkbutton(controls, text="Grounder", variable=self._grounder_var, **check_style).pack(
            side="left", padx=6
        )
        tk.Checkbutton(
            controls,
            text="Live view",
            variable=self._live_var,
            command=self._toggle_live_view,
            **check_style,
        ).pack(side="left", padx=6)
        tk.Checkbutton(
            controls,
            text="Tray",
            variable=self._tray_var,
            command=self._toggle_tray_strip,
            **check_style,
        ).pack(side="left", padx=8)
        self._run_button = _style_button(
            tk.Button(controls, text="Run", command=self._start_run), primary=True
        )
        self._run_button.pack(side="right")

        tk.Label(root, text="Log", font=SMALL_FONT, bg=BG, fg=MUTED).pack(anchor="w", padx=12)
        self._log = tk.Text(
            root,
            height=13,
            wrap="word",
            state="disabled",
            bg=LOG_BG,
            fg=LOG_TEXT,
            insertbackground=LOG_TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BORDER,
            font=LOG_FONT,
            padx=8,
            pady=6,
        )
        self._log.pack(fill="x", padx=12, pady=(2, 6))

        shot_frame = tk.Frame(root, bg=BORDER)
        shot_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._shot_label = tk.Label(
            shot_frame,
            text="Screenshot after a real execution appears here",
            font=BODY_FONT,
            bg=SURFACE,
            fg=MUTED,
        )
        self._shot_label.pack(fill="both", expand=True, padx=1, pady=1)

        root.protocol("WM_DELETE_WINDOW", self._close)
        self._timing.record("app_start", {"platform": "x11", "dry_run_default": True})
        self._append_log("Ready. Dry-run is on: Run only plans, executes nothing.")
        threading.Thread(
            target=warmup_model,
            args=(self._model_var.get(), self._events),
            daemon=True,
        ).start()
        self._start_hotkey_listener()
        self._poll()

    def _start_hotkey_listener(self) -> None:
        """Listen for global Esc / Ctrl+Space on X11 via xinput, if available."""
        if not os.environ.get("DISPLAY") or shutil.which("xinput") is None:
            return
        try:
            self._hotkey_proc = subprocess.Popen(
                ["xinput", "test-xi2", "--root"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except OSError:
            self._hotkey_proc = None
            return
        threading.Thread(
            target=hotkey_listener,
            args=(self._hotkey_proc, self._events),
            daemon=True,
        ).start()

    def _toggle_mic(self) -> None:
        if self._recording_proc is not None and self._recording_path is not None:
            proc = self._recording_proc
            path = self._recording_path
            self._recording_proc = None
            self._recording_path = None
            self._timing.record("voice_recording_stopped", {"path": path.name})
            self._mic_button.configure(text="Transcribing...", state="disabled")
            threading.Thread(
                target=voice_worker,
                args=(proc, path, self._events),
                daemon=True,
            ).start()
            return
        fd, name = tempfile.mkstemp(prefix="lindive-voice-", suffix=".wav")
        os.close(fd)
        path = Path(name)
        try:
            self._recording_proc = start_recording(path)
        except OSError as exc:
            self._append_log(f"Microphone error: {exc}")
            return
        self._recording_path = path
        self._timing.record("voice_recording_started", {"path": path.name})
        self._mic_button.configure(text="Stop")
        self._append_log("Recording... press Stop when done. Nothing runs automatically.")

    def _ensure_session_executor(self) -> SubprocessPlatformClient:
        """Return the persistent client, creating or reopening it if needed."""
        if self._session_executor is None:
            self._session_executor = SubprocessPlatformClient()
        if getattr(self._session_executor, "broken", False):
            self._session_executor.reopen()
        return self._session_executor

    def _start_run(self) -> None:
        if self._running:
            self._append_log("Already running. Wait for the current result.")
            return
        task = self._entry.get().strip()
        if not task:
            self._append_log("Type a task first.")
            return
        self._running = True
        self._cancel_holder = {}
        self._run_button.configure(state="disabled")
        session_executor: SubprocessPlatformClient | None = None
        if not self._fake.get():
            session_executor = self._ensure_session_executor()
        threading.Thread(
            target=run_task,
            kwargs={
                "task": task,
                "dry_run": self._dry_run.get(),
                "use_fake": self._fake.get(),
                "events": self._events,
                "timing": self._timing,
                "history": self._last_context,
                "model": self._model_var.get(),
                "cancel_holder": self._cancel_holder,
                "executor": session_executor,
                "use_decider": self._decider_var.get(),
                "use_grounder": self._grounder_var.get(),
            },
            daemon=True,
        ).start()

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self._events.get_nowait()
                try:
                    self._handle(kind, payload)
                except Exception as exc:  # noqa: BLE001 - UI boundary: log and keep polling
                    self._timing.record(
                        "ui_error",
                        {
                            "event_kind": kind,
                            "error_type": type(exc).__name__,
                            "error": str(exc)[:300],
                        },
                        level="error",
                    )
                    try:
                        self._append_log(f"UI error on {kind}: {exc}")
                    except tk.TclError:
                        pass
        except queue.Empty:
            pass
        try:
            self._root.after(100, self._poll)
        except tk.TclError:
            pass

    def _handle(self, kind: str, payload: Any) -> None:
        if kind == "log":
            text = str(payload)
            if text.startswith("Model ready:"):
                model_name = text.removeprefix("Model ready: ").split()[0]
                self._status_label.configure(text=f"Ready · {model_name}", fg=OK_TEXT)
            elif text.startswith("Model warmup failed"):
                self._status_label.configure(text="Model unavailable", fg=ERR_TEXT)
            self._append_log(text)
        elif kind == "screenshot":
            self._timing.record("ui_screenshot", {"chars": len(str(payload))})
            self._show_screenshot(str(payload))
        elif kind == "result":
            # Previous click coordinates must not anchor the next grounding
            # decision; session memory keeps the task reference, not points.
            history_action = "click" if payload.get("action_kind") == "click" else payload["action"]
            self._last_context = (
                f"Last request: {payload['task']}\n"
                f"Last action: {history_action} -> {payload['status']}"
            )
            self._timing.record("session_memory_set", {"chars": len(self._last_context)})
        elif kind == "live_frame":
            self._timing.record("live_frame", {"chars": len(str(payload))})
            self._show_screenshot(str(payload))
        elif kind == "live_done":
            frames, errors = payload  # type: ignore[misc]
            self._timing.record("live_view_stopped", {"frames": frames, "errors": errors})
            self._append_log(f"Live view: stopped ({frames} frames, {errors} errors)")
        elif kind == "confirm":
            self._ask_confirm(payload)
        elif kind == "transcript":
            self._timing.record("voice_transcript", {"chars": len(str(payload))})
            self._entry.delete(0, "end")
            self._entry.insert(0, str(payload))
            self._entry.focus_set()
        elif kind == "hotkey_esc":
            self._cancel_current()
        elif kind == "hotkey_mic":
            self._toggle_mic()
        elif kind == "mic_done":
            self._mic_button.configure(text="Mic", state="normal")
        elif kind == "done":
            self._running = False
            self._run_button.configure(state="normal")

    def _append_log(self, text: str) -> None:
        self._log.configure(state="normal")
        self._log.insert("end", text + "\n")
        self._log.see("end")
        self._log.configure(state="disabled")

    def _show_screenshot(self, image_b64: str) -> None:
        try:
            photo = tk.PhotoImage(data=base64.b64decode(image_b64))
        except tk.TclError:
            return
        factor = 1
        while photo.width() // factor > 900:
            factor *= 2
        if factor > 1:
            photo = photo.subsample(factor, factor)
        self._photo = photo
        self._shot_label.configure(image=photo, text="")

    def _dialog_executor(self) -> Executor | None:
        """Executor bound to the target window for dialog-time captures.

        The session executor (via the worker's cancel holder) already
        knows the target window; a fresh platform here would capture
        whichever window happens to be active under the dialog.
        """
        executor = self._cancel_holder.get("executor")
        if executor is not None:
            return executor
        return self._session_executor

    def _show_marker(self, dialog: tk.Toplevel, action: PlannedAction) -> None:
        """Draw the planned click point on a fresh screenshot in the dialog."""
        try:
            dialog_executor = self._dialog_executor()
            shot = (
                dialog_executor.screenshot_b64()
                if dialog_executor is not None
                else X11Platform().screenshot_b64()
            )
        except Exception:  # noqa: BLE001 - marker is a nicety, never block confirmation
            return
        if not shot:
            return
        photo = tk.PhotoImage(data=base64.b64decode(shot))
        original_w, original_h = photo.width(), photo.height()
        factor = 1
        while photo.width() // factor > 640:
            factor += 1
        if factor > 1:
            photo = photo.subsample(factor, factor)
        self._marker_photo = photo
        canvas = tk.Canvas(dialog, width=photo.width(), height=photo.height(), highlightthickness=0)
        canvas.pack(padx=12, pady=(0, 6))
        canvas.create_image(0, 0, anchor="nw", image=photo)
        box = _marker_box(
            action.x or 0,
            action.y or 0,
            original_w,
            original_h,
            photo.width(),
            photo.height(),
        )
        canvas.create_rectangle(*box, outline="red", width=3)

    def _ask_confirm(self, payload: Any) -> None:
        action, done, holder = payload
        self._pending = (done, holder)
        self._pending_action = action
        self._timing.record(
            "confirm_shown", {"action": action.action, "executable": action.executable}
        )
        decision = check_action(action)
        self._append_log(f"Plan: {describe_action(action)}")
        self._append_log(f"Safety: allowed - {decision.reason}")

        dialog = tk.Toplevel(self._root)
        self._confirm_dialog = dialog
        dialog.configure(bg=BG)
        dialog.title("Confirm execution")
        dialog.transient(self._root)
        tk.Label(
            dialog,
            text=f"{describe_action(action)}\nSafety: allowed - {decision.reason}\nExecute?",
            wraplength=420,
            justify="left",
            bg=BG,
            fg=TEXT,
            font=BODY_FONT,
        ).pack(padx=12, pady=12)
        if (
            action.action in ("click", "double_click", "mouse_hold", "drag", "mouse_move")
            and action.x is not None
            and action.y is not None
        ):
            self._show_marker(dialog, action)
        buttons = tk.Frame(dialog, bg=BG)
        buttons.pack(pady=(0, 12))
        _style_button(
            tk.Button(buttons, text="Cancel", command=lambda: self._answer(False, dialog))
        ).pack(side="left", padx=6)
        _style_button(
            tk.Button(buttons, text="Execute", command=lambda: self._answer(True, dialog)),
            primary=True,
        ).pack(side="left", padx=6)
        dialog.protocol("WM_DELETE_WINDOW", lambda: self._answer(False, dialog))
        dialog.focus_set()

    def _animate_to_click(self, action: PlannedAction) -> None:
        """Glide the software agent cursor to the approved click target.

        Runs on the UI thread while the worker is still blocked in
        confirm(), so the real click lands only after the glide. Best
        effort: any failure here never blocks execution.
        """
        try:
            dialog_executor = self._dialog_executor()
            geometry_source = dialog_executor if dialog_executor is not None else X11Platform()
            win_x, win_y, win_w, win_h = geometry_source.window_geometry()
            pixel_x = min(
                win_x + win_w - 1, max(win_x, round(win_x + (action.x or 0) / 1000 * win_w))
            )
            pixel_y = min(
                win_y + win_h - 1, max(win_y, round(win_y + (action.y or 0) / 1000 * win_h))
            )
            start = _pointer_position() or (win_x, win_y)
            animate_agent_cursor(self._root, start, (pixel_x, pixel_y))
            self._timing.record("cursor_animation", {"x": pixel_x, "y": pixel_y})
        except Exception as exc:  # noqa: BLE001 - the glide is a nicety, never block the click
            self._timing.record(
                "cursor_animation_failed",
                {"error_type": type(exc).__name__, "error": str(exc)[:300]},
            )
            return

    def _answer(self, ok: bool, dialog: tk.Toplevel) -> None:
        action = self._pending_action
        self._pending_action = None
        dialog.destroy()
        self._confirm_dialog = None
        self._timing.record("confirm_answer", {"ok": ok})
        self._append_log(f"Confirm: {'execute' if ok else 'cancelled'}")
        if (
            ok
            and action is not None
            and action.action in ("click", "double_click", "mouse_hold", "drag", "mouse_move")
            and action.x is not None
            and action.y is not None
        ):
            self._animate_to_click(action)
        if self._pending is not None:
            done, holder = self._pending
            holder["ok"] = ok
            done.set()
            self._pending = None

    def _cancel_current(self) -> None:
        """Esc: cancel a pending confirmation, else close the worker executor."""
        if self._pending is not None and self._confirm_dialog is not None:
            self._answer(False, self._confirm_dialog)
            return
        executor = self._cancel_holder.get("executor")
        close = getattr(executor, "close", None)
        if callable(close):
            close()
            self._timing.record("cancel_requested", {})
            self._append_log("Cancel requested: platform session closed.")

    def _toggle_live_view(self) -> None:
        """Start or stop the periodic target-window frame poller."""
        if self._live_var.get():
            self._ensure_session_executor()
            self._live_view_on.set()
            self._timing.record(
                "live_view_started", {"interval_ms": int(LIVE_VIEW_INTERVAL_S * 1000)}
            )
            self._append_log(f"Live view: started ({round(1 / LIVE_VIEW_INTERVAL_S)} fps)")
            threading.Thread(target=self._live_view_loop, daemon=True).start()
        else:
            self._live_view_on.clear()
            self._append_log("Live view: stopping...")

    def _live_view_loop(self) -> None:
        """Poll target-window screenshots in a worker thread until toggled off."""
        frames = 0
        errors = 0
        while self._live_view_on.is_set():
            try:
                shot = self._ensure_session_executor().screenshot_b64()
            except Exception:  # noqa: BLE001 - a failed frame is counted, never fatal
                shot = None
            if shot:
                frames += 1
                self._events.put(("live_frame", shot))
            else:
                errors += 1
            # Plain sleep, not Event.wait: the run flag is set for the whole
            # loop, so waiting on it would return instantly and flood the
            # queue faster than the UI thread can drain it.
            time.sleep(LIVE_VIEW_INTERVAL_S)
        self._events.put(("live_done", (frames, errors)))

    def _toggle_tray_strip(self) -> None:
        """Show or hide the always-on-top tray strip in the screen corner."""
        if not self._tray_var.get():
            if self._tray_window is not None:
                self._tray_window.destroy()
                self._tray_window = None
            return
        if self._tray_window is not None and self._tray_window.winfo_exists():
            return
        strip = tk.Toplevel(self._root)
        strip.configure(bg=SURFACE)
        strip.overrideredirect(True)
        try:
            strip.attributes("-topmost", True)
        except tk.TclError:
            pass
        width, height = 252, 52
        x = self._root.winfo_screenwidth() - width - 12
        y = self._root.winfo_screenheight() - height - 12
        strip.geometry(f"{width}x{height}+{x}+{y}")
        tk.Label(strip, text="LinDive", font=("Sans", 10, "bold"), bg=SURFACE, fg=TEXT).pack(
            side="left", padx=6
        )
        _style_button(tk.Button(strip, text="Show", command=self._show_main), padx=6, pady=3).pack(
            side="left", padx=2
        )
        _style_button(
            tk.Button(strip, text="Hide", command=self._root.iconify), padx=6, pady=3
        ).pack(side="left", padx=2)
        _style_button(tk.Button(strip, text="Quit", command=self._close), padx=6, pady=3).pack(
            side="left", padx=2
        )
        self._tray_window = strip

    def _show_main(self) -> None:
        """Bring the main window back from iconified state."""
        self._root.deiconify()
        self._root.lift()
        self._root.focus_force()

    def _close(self) -> None:
        self._live_view_on.clear()
        if self._tray_window is not None:
            try:
                self._tray_window.destroy()
            except tk.TclError:
                pass
            self._tray_window = None
        if self._hotkey_proc is not None:
            self._hotkey_proc.terminate()
            self._hotkey_proc = None
        if self._recording_proc is not None:
            self._recording_proc.terminate()
            self._recording_proc = None
            self._recording_path = None
        if self._pending is not None:
            done, holder = self._pending
            holder["ok"] = False
            done.set()
            self._pending = None
        if self._session_executor is not None:
            self._session_executor.close()
            self._session_executor = None
        self._timing.record("app_close", {})
        self._root.destroy()


def main() -> int:
    """Launch the LinDive window."""
    root = tk.Tk()
    LinDiveApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
