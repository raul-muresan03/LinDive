"""Command line entry point: text loop, voice loop, and dry-run evaluation."""

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from linedive.core.agent import Agent, AgentResult
from linedive.core.executables import collect_executables
from linedive.core.protocol import PlannedAction
from linedive.core.timing import TimingLog
from linedive.evaluation import evaluate, load_prompts
from linedive.platform.fake import FakePlatform
from linedive.platform.x11 import X11Platform
from linedive.providers.base import Provider
from linedive.providers.cloud import OpenAICompatibleProvider
from linedive.providers.fake import FakeProvider
from linedive.providers.ollama import OllamaProvider

DEFAULT_OPENCODE_GO_BASE_URL = "https://opencode.ai/zen/go/v1"


def describe_action(action: PlannedAction) -> str:
    """One-line human summary of a planned action."""
    if action.action == "launch":
        summary = "launch " + " ".join(action.argv)
    elif action.action == "click":
        summary = f"click at {action.x},{action.y}"
    elif action.action == "type":
        summary = f"type {action.text[:80]!r}"
    elif action.action == "focus":
        summary = f"focus window matching {action.query!r}"
    else:
        summary = action.action
    return f"{summary} ({action.reason})" if action.reason else summary


def confirm_interactive(action: PlannedAction) -> bool:
    """Ask on stdin. Only a bare Enter executes."""
    print(f"Planned: {describe_action(action)}")
    typed = input("Press Enter to execute, anything else to cancel: ")
    return typed == ""


def print_result(result: AgentResult) -> None:
    """Print one agent result for the interactive loops."""
    if result.action is not None:
        print(f"[{result.status}] {describe_action(result.action)}")
    else:
        print(f"[{result.status}]")
    if result.error:
        print(f"error: {result.error}")
    if result.observation:
        print(f"observation: {result.observation[:500]}")


def make_provider(args: argparse.Namespace) -> Provider:
    """Build the provider selected on the command line."""
    if args.provider == "fake":
        return FakeProvider()
    if args.provider == "opencode-go":
        api_key = os.environ.get("OPENCODE_GO_API_KEY") or os.environ.get("OPENCODE_API_KEY", "")
        if not api_key:
            raise SystemExit("OPENCODE_GO_API_KEY is not set in the environment")
        model = args.model or os.environ.get("OPENCODE_GO_MODEL", "")
        if not model:
            raise SystemExit("pass --model or set OPENCODE_GO_MODEL for the cloud provider")
        base_url = (
            args.base_url
            or os.environ.get("OPENCODE_GO_BASE_URL", "")
            or DEFAULT_OPENCODE_GO_BASE_URL
        )
        return OpenAICompatibleProvider(model=model, base_url=base_url, api_key=api_key)
    model = args.model or os.environ.get("LINEDIVE_MODEL", "gemma4:e2b")
    base_url = args.ollama_url or os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    return OllamaProvider(model=model, base_url=base_url)


def record_push_to_talk() -> bytes:
    """Record one push-to-talk WAV clip with a system recorder tool."""
    commands: list[list[str]] = []
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
        wav_path = Path(handle.name)
    if shutil.which("parecord"):
        commands = [
            ["parecord", "--quiet", "--format=s16", "--channels=1", "--rate=16000", str(wav_path)]
        ]
    elif shutil.which("pw-record"):
        commands = [["pw-record", str(wav_path)]]
    elif shutil.which("arecord"):
        commands = [["arecord", "-q", "-f", "CD", "-t", "wav", str(wav_path)]]
    if not commands:
        raise RuntimeError("no recorder found; install pulseaudio-utils (parecord) with nala")

    process = subprocess.Popen(commands[0], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        input("Recording... press Enter to stop: ")
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
    try:
        return wav_path.read_bytes()
    finally:
        wav_path.unlink(missing_ok=True)


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(prog="linedive", description=__doc__)
    parser.add_argument("--provider", choices=["ollama", "fake", "opencode-go"], default="ollama")
    parser.add_argument("--platform", choices=["x11", "fake"], default="x11")
    parser.add_argument("--model", default=None, help="model name (see --provider)")
    parser.add_argument("--ollama-url", default=None)
    parser.add_argument("--base-url", default=None, help="OpenAI-compatible base URL (cloud)")
    parser.add_argument("--dry-run", action="store_true", help="plan only, never execute")
    parser.add_argument("--yes", action="store_true", help="skip the Enter confirmation")
    parser.add_argument(
        "--vision", action="store_true", help="attach an X11 screenshot to the prompt"
    )
    parser.add_argument(
        "--voice", action="store_true", help="push-to-talk loop (local audio model)"
    )
    parser.add_argument(
        "--eval", dest="eval_path", default=None, help="prompts.jsonl to score dry-run"
    )
    parser.add_argument("--limit", type=int, default=None, help="limit evaluation rows")
    parser.add_argument("--max-steps", type=int, default=3)
    parser.add_argument("--log", type=Path, default=Path(".linedive/timing.jsonl"))
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the interactive loop, the voice loop, or the evaluation mode."""
    args = build_parser().parse_args(argv)
    provider = make_provider(args)
    platform: FakePlatform | X11Platform
    if args.platform == "fake":
        platform = FakePlatform()
    else:
        platform = X11Platform(log_path=args.log.parent / "launched.log")

    timing = TimingLog(args.log)
    agent = Agent(provider, platform, timing=timing, max_steps=args.max_steps)
    executables = collect_executables()
    confirm = None if (args.yes or args.dry_run) else confirm_interactive

    if args.eval_path:
        rows = load_prompts(Path(args.eval_path))
        summary = evaluate(rows, agent, executables, limit=args.limit)
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0

    if args.voice:
        try:
            while True:
                typed = input("Press Enter to record, type q and Enter to quit: ")
                if typed.strip().lower() == "q":
                    break
                audio = record_push_to_talk()
                result = agent.run_audio(
                    base64.b64encode(audio).decode("ascii"),
                    executables,
                    dry_run=args.dry_run,
                    confirm=confirm,
                )
                print_result(result)
        except (EOFError, KeyboardInterrupt):
            pass
        return 0

    try:
        while True:
            task = input("linedive> ")
            if task.strip() == "/quit":
                break
            if not task.strip():
                continue
            result = agent.run(
                task,
                executables,
                dry_run=args.dry_run,
                confirm=confirm,
                use_vision=args.vision,
            )
            print_result(result)
    except (EOFError, KeyboardInterrupt):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
