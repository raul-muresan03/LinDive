"""Command line entry point: interactive text loop and dry-run evaluation."""

import argparse
import json
import os
import sys
from pathlib import Path

from linedive.core.agent import Agent, AgentResult
from linedive.core.executables import collect_executables
from linedive.core.protocol import PlannedAction
from linedive.core.timing import TimingLog
from linedive.evaluation import evaluate, load_prompts
from linedive.platform.fake import FakePlatform
from linedive.platform.subprocess_client import SubprocessPlatformClient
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
    """Print one agent result for the interactive loop."""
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
        "--eval", dest="eval_path", default=None, help="prompts.jsonl to score dry-run"
    )
    parser.add_argument("--limit", type=int, default=None, help="limit evaluation rows")
    parser.add_argument("--max-steps", type=int, default=3)
    parser.add_argument("--log", type=Path, default=Path(".linedive/timing.jsonl"))
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the interactive text loop or the evaluation mode."""
    args = build_parser().parse_args(argv)
    provider = make_provider(args)
    platform: FakePlatform | SubprocessPlatformClient
    if args.platform == "fake":
        platform = FakePlatform()
    else:
        platform = SubprocessPlatformClient()

    timing = TimingLog(args.log)
    agent = Agent(provider, platform, timing=timing, max_steps=args.max_steps)
    executables = collect_executables()
    confirm = None if (args.yes or args.dry_run) else confirm_interactive

    try:
        if args.eval_path:
            rows = load_prompts(Path(args.eval_path))
            summary = evaluate(rows, agent, executables, limit=args.limit)
            print(json.dumps(summary, indent=2, sort_keys=True))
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
                if isinstance(platform, SubprocessPlatformClient) and platform.broken:
                    print("platform client stopped; session ended")
                    break
        except (EOFError, KeyboardInterrupt):
            pass
        return 0
    finally:
        if isinstance(platform, SubprocessPlatformClient):
            platform.close()


if __name__ == "__main__":
    sys.exit(main())
