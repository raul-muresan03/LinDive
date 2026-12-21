# LinDive

Linux-native, open-source alternative to OpenAI Skydive for Xorg and Wayland. Talk, it clicks.

**Status:** first working iteration on the `mvp` branch. Text commands launch applications on X11 through a local model, with cloud, vision, and clicks behind the same JSON contract. Not yet a packaged release. Wayland portal support comes after X11.

Current features:

- English text prompts plan strict JSON `argv` actions. No shell is involved in execution, and Enter confirms before anything runs
- Local Ollama models (default `gemma4:e2b`), a fake provider for offline dry-run scoring, and an OpenAI-compatible cloud provider (OpenCode Go) configured by environment
- X11 click and type with `xdotool`, window focus with `wmctrl`, and an observe-and-correct loop of at most 3 steps
- Screenshot vision input with `--vision`
- Fixed 100-prompt English evaluation set in `eval/prompts.jsonl` (70 launch, 15 ambiguous, 15 unsafe), scored dry-run, never executed during scoring

Usage:

```bash
uv sync
make ci
```

## Logs

- `.lindive/timing.jsonl` is the local trace: one JSON object per line with session and run ids, sequence numbers, plan and safety decisions, execution results and UI events. It rotates once at 5 MB. It stays on this machine.
- `~/.lindive/platform-server.log` captures the platform subprocess stderr.

License: MIT (see `LICENSE`).
