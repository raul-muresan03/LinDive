"""Desktop shell worker tests: queue events, confirmation gate, screenshot flow."""

import queue
import threading

from src.app import describe_action, make_confirm, run_task
from src.core.protocol import PlannedAction


def _drain(events: queue.Queue[tuple[str, object]]) -> list[tuple[str, object]]:
    items: list[tuple[str, object]] = []
    while True:
        try:
            items.append(events.get_nowait())
        except queue.Empty:
            return items


def test_describe_launch() -> None:
    action = PlannedAction(action="launch", argv=("firefox",), reason="open it")
    assert describe_action(action) == "launch firefox (open it)"


def test_confirm_gate_blocks_until_answered() -> None:
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    confirm = make_confirm(events)  # type: ignore[arg-type]
    action = PlannedAction(action="launch", argv=("firefox",))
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
        "Open Firefox",
        dry_run=True,
        use_fake=True,
        events=events,  # type: ignore[arg-type]
        executables=("firefox",),
        fake_image_b64="QUJD",
    )
    items = _drain(events)
    logs = [str(payload) for kind, payload in items if kind == "log"]
    assert any("launch firefox" in line for line in logs)
    assert any("Safety: allowed" in line for line in logs)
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
        "Open Firefox",
        dry_run=False,
        use_fake=True,
        events=events,  # type: ignore[arg-type]
        executables=("firefox",),
        fake_image_b64="QUJD",
    )
    consumer.join(timeout=10)

    kinds = [kind for kind, _payload in collected]
    assert "confirm" in kinds
    assert ("screenshot", "QUJD") in collected
    logs = [str(payload) for kind, payload in collected if kind == "log"]
    assert any("Confirm" not in line and "done" in line for line in logs)
