"""Trace log tests: session ids, run correlation, rotation, summarize."""

import json
from pathlib import Path

from src.core.agent import Agent
from src.core.timing import TimingLog, summarize_trace
from src.platform.fake import FakePlatform
from src.providers.fake import FakeProvider


def _entries(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_timing_log_session_seq_and_level(tmp_path: Path) -> None:
    path = tmp_path / "trace.jsonl"
    log = TimingLog(path)
    log.record("one", {"run_id": "abc"})
    log.record("two", {"error": "boom"}, level="error")

    entries = _entries(path)
    assert entries[0]["session_id"] == log.session_id
    assert entries[1]["session_id"] == log.session_id
    assert [entry["seq"] for entry in entries] == [1, 2]
    assert entries[0]["level"] == "info"
    assert entries[1]["level"] == "error"
    assert "run=abc" in summarize_trace(path)


def test_timing_log_rotates_once(tmp_path: Path) -> None:
    path = tmp_path / "trace.jsonl"
    log = TimingLog(path, max_bytes=300)
    for index in range(12):
        log.record("tick", {"payload": "x" * 60, "n": index})

    rotated = Path(str(path) + ".1")
    assert rotated.exists()
    for candidate in (rotated, path):
        for entry in _entries(candidate):
            assert entry["event"] == "tick"


def test_timing_log_write_failure_is_swallowed(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    log = TimingLog(blocker / "trace.jsonl")
    log.record("never_seen", {})  # must not raise


def test_agent_run_id_correlates_all_events(tmp_path: Path) -> None:
    path = tmp_path / "trace.jsonl"
    timing = TimingLog(path)
    agent = Agent(FakeProvider(), FakePlatform(), timing=timing)

    first = agent.run("Open Brave", ("brave-browser",), dry_run=True)
    second = agent.run("type hello", ("brave-browser",), dry_run=True)

    assert first.run_id and second.run_id != first.run_id
    entries = _entries(path)
    assert entries[0]["event"] == "run_start"
    assert entries[-1]["event"] == "run_end"
    assert {entry["session_id"] for entry in entries} == {timing.session_id}
    assert {entry.get("run_id") for entry in entries} <= {first.run_id, second.run_id}
    assert [entry["seq"] for entry in entries] == list(range(1, len(entries) + 1))

    plan_entries = [entry for entry in entries if entry["event"] == "plan"]
    assert plan_entries[0]["argv"] == ["brave-browser"]
    assert "text" not in plan_entries[1]
