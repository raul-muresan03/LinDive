"""Desktop shell worker tests: queue events, confirmation gate, screenshot flow."""

import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.app import (
    ACCENT,
    BG,
    LOG_BG,
    HotkeyParser,
    LinDiveApp,
    _InstantProvider,
    _marker_box,
    _needs_vision,
    cursor_overlay_command,
    cursor_trail_points,
    describe_action,
    doctor_lines,
    effective_model,
    instant_action,
    make_confirm,
    run_task,
    transcribe,
    voice_worker,
    warmup_model,
)
from src.core.protocol import PlannedAction
from src.platform.cursor_overlay import parse_points
from src.platform.fake import FakePlatform
from src.platform.subprocess_client import SubprocessPlatformClient
from src.providers.fake import FakeDecider, FakeProvider


def _drain(events: queue.Queue[tuple[str, object]]) -> list[tuple[str, object]]:
    items: list[tuple[str, object]] = []
    while True:
        try:
            items.append(events.get_nowait())
        except queue.Empty:
            return items


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_second_run_is_ignored_while_first_runs() -> None:
    root = tk.Tk()
    app = LinDiveApp(root)
    try:
        app._entry.insert(0, "Open Brave")
        app._fake.set(True)
        app._start_run()
        assert app._running is True
        app._start_run()
        assert app._running is True
        app._handle(
            "result",
            {"task": "Open Brave", "status": "done", "action": "launch brave-browser"},
        )
        assert "Last request: Open Brave" in app._last_context
        assert "launch brave-browser -> done" in app._last_context
    finally:
        try:
            app._close()
        except tk.TclError:
            pass


def test_doctor_lines_report_tools_and_ollama(monkeypatch: object) -> None:
    import io
    import json

    class FakeResponse:
        def __enter__(self) -> io.BytesIO:
            return io.BytesIO(json.dumps({"models": [{}, {}]}).encode())

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(  # type: ignore[attr-defined]
        "src.app.shutil.which",
        lambda tool: "/usr/bin/wmctrl" if tool == "wmctrl" else None,
    )
    monkeypatch.setattr(  # type: ignore[attr-defined]
        "src.app.urllib.request.urlopen", lambda *args, **kwargs: FakeResponse()
    )
    lines = doctor_lines()
    joined = "\n".join(lines)
    assert "wmctrl: /usr/bin/wmctrl" in joined
    assert "xdotool: MISSING" in joined
    assert "xwininfo: MISSING" in joined
    assert "Ollama: reachable (2 models)" in joined


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_result_history_omits_click_coordinates() -> None:
    root = tk.Tk()
    app = LinDiveApp(root)
    try:
        app._handle(
            "result",
            {
                "task": "Click the 5 button",
                "status": "done",
                "action": "click at 690,754",
                "action_kind": "click",
            },
        )
        assert app._last_context == "Last request: Click the 5 button\nLast action: click -> done"
    finally:
        root.destroy()


def test_run_task_decider_clarify_skips_planner_and_executor() -> None:
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    fake = FakePlatform()
    decider = FakeDecider(label="clarify")
    run_task(
        "What is the capital of France?",
        dry_run=False,
        use_fake=False,
        events=events,
        executables=("brave-browser",),
        executor=fake,
        decider=decider,
        use_decider=True,
    )
    drained = _drain(events)
    result_events = [payload for kind, payload in drained if kind == "result"]
    assert result_events[0]["status"] == "clarified"  # type: ignore[index]
    assert fake.calls == []
    assert decider.calls == ["What is the capital of France?"]


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_decider_checkbox_defaults_on() -> None:
    root = tk.Tk()
    app = LinDiveApp(root)
    try:
        assert app._decider_var.get() is True
    finally:
        root.destroy()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_grounder_checkbox_defaults_on() -> None:
    root = tk.Tk()
    app = LinDiveApp(root)
    try:
        assert app._grounder_var.get() is True
    finally:
        root.destroy()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_live_view_toggle_streams_frames_and_logs() -> None:
    one_px_png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII="
    root = tk.Tk()
    app = LinDiveApp(root)
    app._session_executor = FakePlatform(image_b64=one_px_png)  # type: ignore[assignment]
    session_id = app._timing._session_id  # type: ignore[attr-defined]

    def session_events() -> list[dict[str, object]]:
        path = Path(".lindive") / "timing.jsonl"
        events: list[dict[str, object]] = []
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("session_id") == session_id:
                events.append(entry)
        return events

    def pump_until(predicate: object, timeout: float = 6.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            root.update()
            if predicate():  # type: ignore[operator]
                return True
            time.sleep(0.05)
        return bool(predicate())  # type: ignore[operator]

    try:
        app._live_var.set(True)
        app._toggle_live_view()
        assert pump_until(
            lambda: sum(1 for e in session_events() if e["event"] == "live_frame") >= 2
        )
        assert any(e["event"] == "live_view_started" for e in session_events())
        app._live_var.set(False)
        app._toggle_live_view()
        assert pump_until(lambda: any(e["event"] == "live_view_stopped" for e in session_events()))
        stopped = next(e for e in session_events() if e["event"] == "live_view_stopped")
        # At 4 fps over the couple of seconds this test runs, frames stay
        # in single digits; an unpaced loop would produce thousands.
        assert 2 <= stopped["frames"] <= 30  # type: ignore[operator]
    finally:
        app._live_view_on.clear()
        root.destroy()


def test_run_task_uses_passed_executor() -> None:
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    fake = FakePlatform()
    thread = threading.Thread(
        target=run_task,
        kwargs={
            "task": "Open Brave",
            "dry_run": False,
            "use_fake": False,
            "events": events,
            "executables": ("brave-browser",),
            "executor": fake,
        },
        daemon=True,
    )
    thread.start()
    drained: list[tuple[str, object]] = []
    while True:
        try:
            kind, payload = events.get(timeout=10)
        except queue.Empty:
            break
        drained.append((kind, payload))
        if kind == "confirm":
            _action, done, holder = payload  # type: ignore[misc]
            holder["ok"] = True
            done.set()
        if kind == "done":
            break
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert ("launch", ("brave-browser",)) in fake.calls
    assert ("done", None) in drained


def test_run_task_does_not_close_passed_client() -> None:
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    client = SubprocessPlatformClient()
    try:
        run_task(
            "Open Brave",
            dry_run=True,
            use_fake=False,
            events=events,
            executables=("brave-browser",),
            executor=client,
        )
        assert not client.broken
    finally:
        client.close()


def test_warmup_model_reports_ready() -> None:
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    warmup_model(
        "test-model",
        events,  # type: ignore[arg-type]
        provider_factory=lambda model: FakeProvider(),  # type: ignore[arg-type]
    )
    logs = [str(payload) for kind, payload in _drain(events) if kind == "log"]
    assert any("Doctor: wmctrl:" in line for line in logs)
    assert any("Model ready: test-model" in line for line in logs)
    assert any("planned launch" in line for line in logs)


_CATALOG = (
    "brave-browser-stable (Brave Web Browser)",
    "gnome-terminal (Terminal)",
    "nautilus (Files)",
)


def test_instant_action_matches_catalog_by_name_and_exec() -> None:
    brave = instant_action("Open Brave", _CATALOG)
    assert brave is not None and brave.action == "launch"
    assert brave.argv == ("brave-browser-stable",)
    terminal = instant_action("Deschide terminalul", _CATALOG)
    assert terminal is not None and terminal.argv == ("gnome-terminal",)


def test_instant_action_scroll_and_history_again() -> None:
    scroll = instant_action("scroll down", _CATALOG)
    assert scroll is not None and scroll.action == "scroll" and scroll.y == 3
    history = "Last request: Open Brave\nLast action: launch brave-browser -> done"
    again = instant_action("Open it again", _CATALOG, history=history)
    assert again is not None and again.argv == ("brave-browser",)
    assert instant_action("Open it again", _CATALOG) is None


def test_instant_provider_returns_its_action() -> None:
    from src.core.protocol import PlannedAction, PlanRequest

    action = PlannedAction(action="launch", argv=("brave-browser",))
    assert _InstantProvider(action).plan(PlanRequest(prompt="anything")) is action


def test_instant_action_open_calculator_does_not_match_opencode() -> None:
    catalog = (
        "/opt/OpenCode/@opencode-aidesktop (OpenCode)",
        "qalculate-gtk (Qalculate!)",
    )
    assert instant_action("open calculator", catalog) is None


def test_instant_provider_clarifies_on_second_plan() -> None:
    from src.core.protocol import PlannedAction, PlanRequest

    action = PlannedAction(action="launch", argv=("brave-browser",))
    provider = _InstantProvider(action)
    assert provider.plan(PlanRequest(prompt="Open Brave")) is action
    second = provider.plan(PlanRequest(prompt="Open Brave"))
    assert second.action == "clarify"


def test_needs_vision_only_for_click_like_tasks() -> None:
    assert _needs_vision("Click the Save button") is True
    assert _needs_vision("Apasa butonul OK") is True
    assert _needs_vision("Open Brave") is False
    assert _needs_vision("Deschide terminalul") is False


def test_marker_box_scales_relative_coords_to_canvas() -> None:
    # x=500/1000 across a 640px canvas -> center 320; y=250/1000 of 360 -> 90.
    assert _marker_box(500, 250, 1280, 720, 640, 360) == (306, 76, 334, 104)
    # Center clamps at the edges instead of going negative.
    assert _marker_box(0, 0, 1280, 720, 640, 360) == (0, 0, 14, 14)


def test_cursor_trail_points_interpolate_start_to_target() -> None:
    assert cursor_trail_points((0, 0), (100, 50), steps=2) == [(0, 0), (50, 25), (100, 50)]
    points = cursor_trail_points((10, 20), (110, 70), steps=4)
    assert points[0] == (10, 20)
    assert points[-1] == (110, 70)
    assert len(points) == 5


def test_cursor_trail_points_same_start_and_target() -> None:
    assert cursor_trail_points((7, 7), (7, 7), steps=3) == [(7, 7)] * 4


def test_effective_model_switches_default_for_vision_clicks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LINDIVE_MODEL", "gemma4:e2b")
    assert effective_model("Click the 5 button", "gemma4:e2b", None) == (
        "qwen3-vl:2b-instruct",
        True,
    )
    assert effective_model("Click the 5 button", None, None) == ("qwen3-vl:2b-instruct", True)
    assert effective_model("Open Brave", "gemma4:e2b", None) == ("gemma4:e2b", False)
    assert effective_model("Click the 5 button", "qwen3-vl:4b", None) == ("qwen3-vl:4b", False)
    assert effective_model("Open Brave", "gemma4:e2b", True) == ("qwen3-vl:2b-instruct", True)
    assert effective_model("Click the 5 button", "gemma4:e2b", False) == ("gemma4:e2b", False)


def test_cursor_overlay_command_shape() -> None:
    argv, payload = cursor_overlay_command((0, 0), (100, 50))
    assert argv[0] == "/usr/bin/python3"
    assert argv[1].endswith("/platform/cursor_overlay.py")
    data = json.loads(payload)
    assert data["points"] == [list(point) for point in cursor_trail_points((0, 0), (100, 50))]
    assert data["tip"] == [24, 24]
    assert data["size"] == 64


def test_cursor_overlay_parse_points() -> None:
    points, tip, size = parse_points('{"points": [[1, 2], [3, 4]], "tip": [24, 24], "size": 64}')
    assert points == [(1, 2), (3, 4)]
    assert tip == (24, 24)
    assert size == 64


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_escape_cancels_by_closing_worker_executor() -> None:
    root = tk.Tk()
    app = LinDiveApp(root)
    try:

        class FakeExecutor:
            closed = False

            def close(self) -> None:
                self.closed = True

        fake = FakeExecutor()
        app._cancel_holder = {"executor": fake}
        app._running = True
        app._cancel_current()
        assert fake.closed is True
    finally:
        try:
            app._close()
        except tk.TclError:
            pass


def test_hotkey_parser_ctrl_space_and_escape() -> None:
    parser = HotkeyParser()
    assert parser.feed("    detail: 65") is None
    assert (
        parser.feed("    modifiers: locked 0x0 latched 0x0 base 0x4 effective 0x4") == "hotkey_mic"
    )
    assert parser.feed("    detail: 9") is None
    assert (
        parser.feed("    modifiers: locked 0x0 latched 0x0 base 0x0 effective 0x0") == "hotkey_esc"
    )
    assert parser.feed("    detail: 65") is None
    assert parser.feed("    modifiers: locked 0x0 latched 0x0 base 0x0 effective 0x0") is None


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_tray_strip_toggle_lifecycle() -> None:
    root = tk.Tk()
    app = LinDiveApp(root)
    try:
        app._tray_var.set(True)
        app._toggle_tray_strip()
        assert app._tray_window is not None
        assert app._tray_window.winfo_exists()
        app._tray_var.set(False)
        app._toggle_tray_strip()
        assert app._tray_window is None
    finally:
        try:
            app._close()
        except tk.TclError:
            pass


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_window_uses_dark_theme_and_status_header() -> None:
    root = tk.Tk()
    app = LinDiveApp(root)
    try:
        assert root.cget("bg") == BG
        assert app._log.cget("bg") == LOG_BG
        assert app._run_button.cget("bg") == ACCENT
        assert "Loading model" in app._status_label.cget("text")
    finally:
        try:
            app._close()
        except tk.TclError:
            pass


def test_describe_launch() -> None:
    action = PlannedAction(action="launch", argv=("brave-browser",), reason="open it")
    assert describe_action(action) == "launch brave-browser (open it)"


def test_confirm_gate_blocks_until_answered() -> None:
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    confirm = make_confirm(events)  # type: ignore[arg-type]
    action = PlannedAction(action="launch", argv=("brave-browser",))
    answers: list[bool] = []
    worker = threading.Thread(target=lambda: answers.append(confirm(action)))
    worker.start()

    kind, payload = events.get(timeout=5)
    assert kind == "confirm"
    assert answers == []

    _action, done, holder = payload  # type: ignore[misc]
    holder["ok"] = True
    done.set()
    worker.join(timeout=5)
    assert answers == [True]


def test_run_task_dry_run_logs_plan_and_safety_without_screenshot() -> None:
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    run_task(
        "Open Brave",
        dry_run=True,
        use_fake=True,
        events=events,  # type: ignore[arg-type]
        executables=("brave-browser",),
        fake_image_b64="QUJD",
    )
    items = _drain(events)
    logs = [str(payload) for kind, payload in items if kind == "log"]
    assert any("launch brave-browser" in line for line in logs)
    assert any("Safety: allowed" in line for line in logs)
    result_events = [payload for kind, payload in items if kind == "result"]
    assert result_events == [
        {
            "task": "Open Brave",
            "status": "planned",
            "action": "launch brave-browser (fake provider mapping)",
            "action_kind": "launch",
        }
    ]
    assert items[-1][0] == "done"
    assert all(kind != "screenshot" for kind, _payload in items)


def test_run_task_real_confirm_then_screenshot_event() -> None:
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    collected: list[tuple[str, object]] = []

    def consume() -> None:
        while True:
            kind, payload = events.get(timeout=10)
            collected.append((kind, payload))
            if kind == "confirm":
                _action, done, holder = payload  # type: ignore[misc]
                holder["ok"] = True
                done.set()
            if kind == "done":
                return

    consumer = threading.Thread(target=consume)
    consumer.start()
    run_task(
        "Open Brave",
        dry_run=False,
        use_fake=True,
        events=events,  # type: ignore[arg-type]
        executables=("brave-browser",),
        fake_image_b64="QUJD",
    )
    consumer.join(timeout=10)

    kinds = [kind for kind, _payload in collected]
    assert "confirm" in kinds
    assert ("screenshot", "QUJD") in collected
    logs = [str(payload) for kind, payload in collected if kind == "log"]
    assert any("Confirm" not in line and "done" in line for line in logs)


def test_transcribe_uses_faster_whisper(monkeypatch: object) -> None:
    calls: dict[str, object] = {}

    class FakeModel:
        def __init__(self, model: str, device: str, compute_type: str) -> None:
            calls["model"] = model
            calls["device"] = device
            calls["compute_type"] = compute_type

        def transcribe(self, path: str) -> tuple[list[SimpleNamespace], None]:
            calls["path"] = path
            return [SimpleNamespace(text=" Open "), SimpleNamespace(text="Brave")], None

    fake_module = types.ModuleType("faster_whisper")
    fake_module.WhisperModel = FakeModel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)  # type: ignore[attr-defined]
    monkeypatch.setattr("src.app._WHISPER_CACHE", {})  # type: ignore[attr-defined]

    assert transcribe(Path("voice.wav")) == "Open Brave"
    assert calls == {
        "model": "base",
        "device": "cpu",
        "compute_type": "int8",
        "path": "voice.wav",
    }


def test_voice_worker_posts_transcript_and_never_runs() -> None:
    class FakeProc:
        terminated = False

        def terminate(self) -> None:
            self.terminated = True

        def wait(self, timeout: float | None = None) -> int:
            return 0

    proc = FakeProc()
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    voice_worker(
        proc,
        Path("ignored.wav"),
        events,  # type: ignore[arg-type]
        transcribe_fn=lambda path: "Open Brave",
    )
    items = _drain(events)
    assert proc.terminated is True
    assert ("transcript", "Open Brave") in items
    assert items[-1][0] == "mic_done"
    assert all(kind not in ("confirm", "done", "screenshot") for kind, _payload in items)
