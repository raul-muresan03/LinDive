"""Decider routing tests: label recording and planner fallback on failure."""

import json
from pathlib import Path

from src.core.decider import LABELS, decide_label
from src.core.timing import TimingLog
from src.providers.fake import FakeDecider


def test_decide_label_records_label(tmp_path: Path) -> None:
    timing = TimingLog(tmp_path / "timing.jsonl")
    assert decide_label(FakeDecider(label="scroll"), "scroll down", timing) == "scroll"
    events = [json.loads(line) for line in (tmp_path / "timing.jsonl").read_text().splitlines()]
    decider_events = [event for event in events if event["event"] == "decider"]
    assert len(decider_events) == 1
    assert decider_events[0]["label"] == "scroll"


def test_decide_label_falls_back_on_decider_error(tmp_path: Path) -> None:
    timing = TimingLog(tmp_path / "timing.jsonl")
    decider = FakeDecider(error=RuntimeError("boom"))
    assert decide_label(decider, "Click the 5 button", timing) is None
    events = [json.loads(line) for line in (tmp_path / "timing.jsonl").read_text().splitlines()]
    failed = [event for event in events if event["event"] == "decider_failed"]
    assert len(failed) == 1
    assert failed[0]["error_type"] == "RuntimeError"


def test_decide_label_falls_back_on_unknown_label() -> None:
    assert decide_label(FakeDecider(label="banana"), "Anything", None) is None


def test_decider_labels_cover_routing_outcomes() -> None:
    for label in (
        "launch",
        "click",
        "type",
        "scroll",
        "focus",
        "hotkey",
        "key",
        "hold_key",
        "mouse_hold",
        "drag",
        "double_click",
        "mouse_move",
        "clarify",
        "refuse",
        "plan",
    ):
        assert label in LABELS
