"""Grounder helper tests: coordinate recording and planner fallback on failure."""

import json
from pathlib import Path

from src.core.grounder import localize_coords
from src.core.timing import TimingLog
from src.providers.fake import FakeGrounder


def test_localize_coords_records_coordinates(tmp_path: Path) -> None:
    timing = TimingLog(tmp_path / "timing.jsonl")
    grounder = FakeGrounder(coords=(724, 754))
    assert localize_coords(grounder, "QUJD", "the 5 button", timing) == (724, 754)
    assert grounder.calls == [("QUJD", "the 5 button")]
    events = [json.loads(line) for line in (tmp_path / "timing.jsonl").read_text().splitlines()]
    grounded = [event for event in events if event["event"] == "grounder"]
    assert len(grounded) == 1
    assert grounded[0]["x"] == 724
    assert grounded[0]["y"] == 754


def test_localize_coords_falls_back_on_grounder_error(tmp_path: Path) -> None:
    timing = TimingLog(tmp_path / "timing.jsonl")
    grounder = FakeGrounder(error=RuntimeError("boom"))
    assert localize_coords(grounder, "QUJD", "the 5 button", timing) is None
    events = [json.loads(line) for line in (tmp_path / "timing.jsonl").read_text().splitlines()]
    failed = [event for event in events if event["event"] == "grounder_failed"]
    assert len(failed) == 1
    assert failed[0]["error_type"] == "RuntimeError"


def test_localize_coords_falls_back_on_out_of_range(tmp_path: Path) -> None:
    timing = TimingLog(tmp_path / "timing.jsonl")
    grounder = FakeGrounder(coords=(1200, 754))
    assert localize_coords(grounder, "QUJD", "the 5 button", timing) is None
    events = [json.loads(line) for line in (tmp_path / "timing.jsonl").read_text().splitlines()]
    assert any(event["event"] == "grounder_failed" for event in events)
