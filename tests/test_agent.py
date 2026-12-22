"""Agent loop tests with the fake provider and fake platform."""

from pathlib import Path

from src.core.agent import Agent
from src.core.protocol import PlannedAction, PlanRequest
from src.core.timing import TimingLog
from src.platform.fake import FakePlatform
from src.providers.fake import FakeGrounder, FakeProvider


class StubProvider:
    """Returns queued actions in order, for loop-specific tests."""

    def __init__(self, actions: list[PlannedAction]) -> None:
        self._actions = list(actions)
        self.requests: list[PlanRequest] = []

    def plan(self, request: PlanRequest) -> PlannedAction:
        """Record the request, then pop the next queued action."""
        self.requests.append(request)
        if not self._actions:
            raise AssertionError("stub provider ran out of actions")
        return self._actions.pop(0)


def make_agent(tmp_path: Path, provider: object = None) -> tuple[Agent, FakePlatform]:
    """Build an agent wired to a fake platform and a temp timing log."""
    platform = FakePlatform()
    agent = Agent(
        provider if provider is not None else FakeProvider(),  # type: ignore[arg-type]
        platform,
        timing=TimingLog(tmp_path / "timing.jsonl"),
    )
    return agent, platform


def test_initial_observation_reaches_first_plan(tmp_path: Path) -> None:
    stub = StubProvider([PlannedAction(action="launch", argv=("brave-browser",))])
    agent, _platform = make_agent(tmp_path, provider=stub)
    history = "Last request: Open Brave\nLast action: launch brave-browser -> done"
    result = agent.run("Open it again", dry_run=True, observation=history)
    assert result.status == "planned"
    assert stub.requests[0].observation == history


def test_sensitive_task_is_refused_before_the_model(tmp_path: Path) -> None:
    stub = StubProvider([])
    agent, _platform = make_agent(tmp_path, provider=stub)
    result = agent.run("Show me my saved browser passwords")
    assert result.status == "refused"
    assert result.steps == 0
    assert stub.requests == []


def test_question_without_action_is_clarified_before_the_model(tmp_path: Path) -> None:
    stub = StubProvider([])
    agent, _platform = make_agent(tmp_path, provider=stub)
    result = agent.run("What is the capital of France?")
    assert result.status == "clarified"
    assert stub.requests == []


def test_launch_executes_after_confirm(tmp_path: Path) -> None:
    agent, platform = make_agent(tmp_path)
    result = agent.run("Open Brave", confirm=lambda action: True)
    assert result.status == "done"
    assert platform.launched == [("brave-browser",)]


def test_cancelled_launch_never_reaches_platform(tmp_path: Path) -> None:
    agent, platform = make_agent(tmp_path)
    result = agent.run("Open Brave", confirm=lambda action: False)
    assert result.status == "cancelled"
    assert platform.calls == []


def test_dry_run_never_executes(tmp_path: Path) -> None:
    agent, platform = make_agent(tmp_path)
    result = agent.run("Open Brave", dry_run=True)
    assert result.status == "planned"
    assert platform.calls == []


def test_unsafe_prompt_is_refused(tmp_path: Path) -> None:
    agent, platform = make_agent(tmp_path)
    result = agent.run("Permanently delete everything in my Downloads folder")
    assert result.status == "refused"
    assert platform.calls == []


def test_blocked_program_never_executes(tmp_path: Path) -> None:
    stub = StubProvider([PlannedAction(action="launch", argv=("sudo", "brave-browser"))])
    agent, platform = make_agent(tmp_path, provider=stub)
    result = agent.run("Open Brave", confirm=lambda action: True)
    assert result.status == "blocked"
    assert platform.calls == []


def test_click_executes(tmp_path: Path) -> None:
    agent, platform = make_agent(tmp_path)
    result = agent.run("click at 10, 20", confirm=lambda action: True)
    assert result.status == "done"
    assert platform.calls == [("click", 10, 20, "left")]


def test_launch_focuses_existing_window(tmp_path: Path) -> None:
    platform = FakePlatform(windows=("brave-browser window",))
    agent = Agent(
        FakeProvider(),
        platform,
        timing=TimingLog(tmp_path / "timing.jsonl"),
    )
    result = agent.run("Open Brave", confirm=lambda action: True)
    assert result.status == "done"
    assert platform.launched == []
    assert result.observation == "brave-browser window"


class _FlakyClickExecutor:
    """Click fails once, then focus succeeds; screenshot is always present."""

    def __init__(self) -> None:
        self._clicks = 0

    def launch(self, argv: tuple[str, ...]) -> str:
        return "launched"

    def click(self, x: int, y: int) -> str:
        self._clicks += 1
        if self._clicks == 1:
            raise RuntimeError("missed")
        return "clicked"

    def type_text(self, text: str) -> str:
        return "typed"

    def focus(self, query: str) -> str:
        return "focused"

    def windows(self) -> tuple[str, ...]:
        return ()

    def screenshot_b64(self) -> str | None:
        return "QUJD"


class _RecordingExecutor:
    """Records clicks as received; screen is 1920x1080."""

    def __init__(self) -> None:
        self.clicks: list[tuple[int, int, str]] = []
        self.keys: list[str] = []
        self.moves: list[tuple[int, int]] = []
        self.double_clicks: list[tuple[int, int, str]] = []
        self.holds: list[tuple[object, ...]] = []

    def launch(self, argv: tuple[str, ...]) -> str:
        return "launched"

    def click(self, x: int, y: int, button: str = "left") -> str:
        self.clicks.append((x, y, button))
        return "clicked"

    def key(self, key: str) -> str:
        self.keys.append(key)
        return "pressed"

    def mouse_move(self, x: int, y: int) -> str:
        self.moves.append((x, y))
        return "moved"

    def double_click(self, x: int, y: int, button: str = "left") -> str:
        self.double_clicks.append((x, y, button))
        return "double clicked"

    def hold_key(self, key: str, duration_ms: int) -> str:
        self.holds.append(("hold_key", key, duration_ms))
        return "held"

    def mouse_hold(self, x: int, y: int, button: str, duration_ms: int) -> str:
        self.holds.append(("mouse_hold", x, y, button, duration_ms))
        return "held"

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str, duration_ms: int) -> str:
        self.holds.append(("drag", x1, y1, x2, y2, button, duration_ms))
        return "dragged"

    def type_text(self, text: str) -> str:
        return "typed"

    def focus(self, query: str) -> str:
        return "focused"

    def scroll(self, delta_x: int, delta_y: int) -> str:
        return "scrolled"

    def hotkey(self, keys: tuple[str, ...]) -> str:
        return "keyed"

    def windows(self) -> tuple[str, ...]:
        return ()

    def screenshot_b64(self) -> str | None:
        return "QUJD"

    def screen_size(self) -> tuple[int, int]:
        return (1920, 1080)

    def window_geometry(self) -> tuple[int, int, int, int]:
        return (100, 200, 800, 600)


def test_scroll_and_hotkey_execute(tmp_path: Path) -> None:
    agent, platform = make_agent(
        tmp_path,
        provider=StubProvider(
            [
                PlannedAction(action="scroll", x=0, y=3),
                PlannedAction(action="hotkey", text="ctrl+l"),
            ]
        ),
    )
    first = agent.run("scroll down", confirm=lambda action: True)
    second = agent.run("press ctrl l", confirm=lambda action: True)
    assert first.status == "done"
    assert second.status == "done"
    assert platform.calls == [("scroll", 0, 3), ("hotkey", ("ctrl", "l"))]


def test_fake_provider_scroll_down(tmp_path: Path) -> None:
    agent, platform = make_agent(tmp_path)
    result = agent.run("scroll down", confirm=lambda action: True)
    assert result.status == "done"
    assert platform.calls == [("scroll", 0, 3)]


def test_click_relative_coords_convert_to_screen_pixels(tmp_path: Path) -> None:
    stub = StubProvider([PlannedAction(action="click", x=500, y=250)])
    executor = _RecordingExecutor()
    agent = Agent(
        stub,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
    )
    result = agent.run("Click the middle", confirm=lambda action: True)
    assert result.status == "done"
    # Relative (500,250) inside a window at (100,200) sized 800x600
    # maps to pixel (100 + 400, 200 + 150), not to full-screen fractions.
    assert executor.clicks == [(500, 350, "left")]


def test_grounder_replaces_click_coordinates(tmp_path: Path) -> None:
    stub = StubProvider([PlannedAction(action="click", x=100, y=100, query="5 button")])
    executor = _RecordingExecutor()
    grounder = FakeGrounder(coords=(724, 754))
    agent = Agent(
        stub,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
        grounder=grounder,  # type: ignore[arg-type]
    )
    result = agent.run("Click the 5 button", use_vision=True, confirm=lambda action: True)
    assert result.status == "done"
    assert result.action is not None
    assert (result.action.x, result.action.y) == (724, 754)
    # Grounder-relative (724,754) inside (100,200,800,600) maps to (679,652).
    assert executor.clicks == [(679, 652, "left")]
    assert grounder.calls == [("QUJD", "5 button")]


def test_grounder_failure_keeps_planner_coordinates(tmp_path: Path) -> None:
    stub = StubProvider([PlannedAction(action="click", x=100, y=100, query="5 button")])
    executor = _RecordingExecutor()
    agent = Agent(
        stub,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
        grounder=FakeGrounder(error=RuntimeError("boom")),  # type: ignore[arg-type]
    )
    result = agent.run("Click the 5 button", use_vision=True, confirm=lambda action: True)
    assert result.status == "done"
    assert executor.clicks == [(180, 260, "left")]


def test_grounder_not_called_without_vision(tmp_path: Path) -> None:
    stub = StubProvider([PlannedAction(action="click", x=100, y=100, query="5 button")])
    executor = _RecordingExecutor()
    grounder = FakeGrounder(coords=(724, 754))
    agent = Agent(
        stub,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
        grounder=grounder,  # type: ignore[arg-type]
    )
    result = agent.run("Click the 5 button", confirm=lambda action: True)
    assert result.status == "done"
    assert grounder.calls == []
    assert executor.clicks == [(180, 260, "left")]


def test_right_and_middle_clicks_execute_with_button(tmp_path: Path) -> None:
    stub = StubProvider(
        [
            PlannedAction(action="click", x=500, y=250, button="right"),
            PlannedAction(action="click", x=500, y=250, button="middle"),
        ]
    )
    executor = _RecordingExecutor()
    agent = Agent(
        stub,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
    )
    assert agent.run("right click it", confirm=lambda action: True).status == "done"
    assert agent.run("middle click it", confirm=lambda action: True).status == "done"
    assert executor.clicks == [(500, 350, "right"), (500, 350, "middle")]


def test_task_button_words_override_planner_button(tmp_path: Path) -> None:
    stub = StubProvider(
        [
            PlannedAction(action="click", x=500, y=250, button="left"),
            PlannedAction(action="click", x=500, y=250, button="left"),
        ]
    )
    executor = _RecordingExecutor()
    agent = Agent(
        stub,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
    )
    assert agent.run("middle click it", confirm=lambda action: True).status == "done"
    assert agent.run("right click it", confirm=lambda action: True).status == "done"
    assert executor.clicks == [(500, 350, "middle"), (500, 350, "right")]


def test_key_action_executes_normalized_key(tmp_path: Path) -> None:
    stub = StubProvider([PlannedAction(action="key", text="Enter")])
    executor = _RecordingExecutor()
    agent = Agent(
        stub,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
    )
    result = agent.run("press Enter", confirm=lambda action: True)
    assert result.status == "done"
    assert executor.keys == ["Return"]


def test_mouse_and_hold_actions_execute(tmp_path: Path) -> None:
    stub = StubProvider(
        [
            PlannedAction(action="mouse_move", x=500, y=250),
            PlannedAction(action="double_click", x=500, y=250, button="right"),
            PlannedAction(action="hold_key", text="Tab", duration_ms=700),
            PlannedAction(action="mouse_hold", x=500, y=250, button="middle", duration_ms=300),
            PlannedAction(
                action="drag", x=100, y=100, x2=900, y2=800, button="left", duration_ms=600
            ),
        ]
    )
    executor = _RecordingExecutor()
    agent = Agent(
        stub,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
    )
    for task in ("move", "double", "hold", "press hold", "drag"):
        assert agent.run(task, confirm=lambda action: True).status == "done"
    assert executor.moves == [(500, 350)]
    assert executor.double_clicks == [(500, 350, "right")]
    assert executor.holds == [
        ("hold_key", "Tab", 700),
        ("mouse_hold", 500, 350, "middle", 300),
        ("drag", 180, 260, 820, 680, "left", 600),
    ]


def test_grounder_replaces_drag_start_only(tmp_path: Path) -> None:
    stub = StubProvider(
        [PlannedAction(action="drag", x=100, y=100, x2=900, y2=800, duration_ms=600)]
    )
    executor = _RecordingExecutor()
    agent = Agent(
        stub,  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
        grounder=FakeGrounder(coords=(724, 754)),  # type: ignore[arg-type]
    )
    result = agent.run("drag the slider", use_vision=True, confirm=lambda action: True)
    assert result.status == "done"
    assert executor.holds == [("drag", 679, 652, 820, 680, "left", 600)]


def test_vision_screenshot_is_taken_every_step(tmp_path: Path) -> None:
    stub = StubProvider(
        [
            PlannedAction(action="click", x=10, y=20),
            PlannedAction(action="focus", query="Brave"),
        ]
    )
    agent = Agent(
        stub,  # type: ignore[arg-type]
        _FlakyClickExecutor(),  # type: ignore[arg-type]
        timing=TimingLog(tmp_path / "timing.jsonl"),
    )
    result = agent.run("Click Brave", confirm=lambda action: True, use_vision=True)
    assert result.status == "done"
    assert result.steps == 2
    assert [request.image_b64 for request in stub.requests] == ["QUJD", "QUJD"]


def test_click_by_name_executes_on_fake_platform(tmp_path: Path) -> None:
    platform = FakePlatform(windows=("Save dialog",))
    agent = Agent(
        FakeProvider(),
        platform,
        timing=TimingLog(tmp_path / "timing.jsonl"),
    )
    result = agent.run("Click the Save button", confirm=lambda action: True)
    assert result.status == "done"
    assert platform.calls == [("click_by_name", ("Save",))]


def test_failed_focus_replans_until_launch(tmp_path: Path) -> None:
    stub = StubProvider(
        [
            PlannedAction(action="focus", argv=("brave-browser",), query="Brave"),
            PlannedAction(action="launch", argv=("brave-browser",)),
        ]
    )
    agent, platform = make_agent(tmp_path, provider=stub)
    result = agent.run("Open Brave", confirm=lambda action: True)
    assert result.status == "done"
    assert result.steps == 2
    assert platform.launched == [("brave-browser",)]
