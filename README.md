# LinDive

Linux-native, open-source alternative to OpenAI Skydive for Xorg and Wayland. Talk, it clicks.

**Status:** working first iteration on the `mvp` branch, not yet merged to `main` and not a packaged release. The real platform is X11 on Linux. Wayland support is planned, not implemented. Run it from source with `uv`.

Current features:

- Desktop window in Tkinter (`src/app.py`, run with `uv run python -m src.app`). Type a task or dictate it: the Mic button records with `arecord`, transcribes locally with faster-whisper (`base` model, downloaded once on first use), and puts the editable transcript in the Task field. Voice never auto-executes; confirmation still gates the run.
- Dry-run is checked by default. Real execution requires unchecking it and clicking Execute in the confirmation dialog, which also shows the safety decision. Cancel or closing the dialog executes nothing.
- Local Ollama provider (default model `gemma4:e2b`, override with `LINDIVE_MODEL`) and a fake provider checkbox for offline tests. An OpenAI-compatible cloud provider (used with OpenCode Go) exists as library code with the required session headers, but it is not wired into the window and the app does not read cloud credentials from the environment today.
- The agent plans strict JSON `argv` actions with no shell involved. A safety gate blocks destructive programs (`sudo`, `rm`, `dd`, ...) and indirect-execution launch flags before anything runs. Provider or executor failures feed an observe-and-correct loop of at most 3 steps.
- X11 execution through a separate platform subprocess (protocol v1, stdio JSON lines): focus-or-launch by window title, then WM class substring match (reverse-DNS classes such as `org.gnome.Nautilus` match `nautilus`), detached launch with a 5 second window poll, focus through `wmctrl` with one retry if the window vanishes mid-focus, click and type through `xdotool`, and a post-action screenshot shown in the window.
- The window runs the agent on a worker thread and renders plan, safety decision, result and observation in its log. The screenshot shown after a real run stays local; the library can optionally attach a first-step screenshot to the model when a caller passes `use_vision=True`, but the window does not do that.
- Fixed 100-prompt English evaluation set in `eval/prompts.jsonl` (70 launch, 15 ambiguous split between clarify and focus-or-launch, 15 unsafe), scored dry-run through the library, never executed during scoring. The fake provider scores 99/100, but its canned phrases are tuned to this set, so that number only proves the scoring plumbing. The full set has not yet been run end to end with a real model. Small historical probes: local `gemma4:e2b` was variable on 3-prompt smokes, and cloud `muse-ember-1.1` scored 4/5 on the first five prompts in dry-run.

Usage:

```bash
uv sync
ollama pull gemma4:e2b
uv run python -m src.app
make ci
```

Requirements: a Linux X11 session, Python 3.12 through `uv` (pinned in `.python-version`; the Tk build in uv-managed CPython 3.13 crashes on the tested X server), and the system tools `wmctrl`, `xdotool`, `arecord`, plus ImageMagick `import` or `xwd` with `convert` for screenshots. Ollama local, unless you tick the fake provider.

## Logs

- `.lindive/timing.jsonl` is the local trace: one JSON object per line with session and run ids, sequence numbers, plan and safety decisions, execution results, UI confirmations, voice events and durations. It rotates once at 5 MB to `.lindive/timing.jsonl.1`. `summarize_trace` in `src/core/timing.py` renders it as compact text lines. It stays on this machine, and typed action text is not written to it.
- `~/.lindive/platform-server.log` captures the platform subprocess stderr.

## Limitations

- X11 only. No Wayland client yet, no live video stream or on-screen annotations like Skydive, no spoken replies from the app.
- No installer or desktop entry yet; run from a source checkout.
- The global Esc stop and user-input preemption described as design goals are not implemented yet.
- Real-model accuracy on the full evaluation set is not yet measured. Click, type and focus commands are unit-tested at the argv level; launch and focus have been validated manually on a real desktop, real click and Romanian human dictation are still pending user validation.

License: MIT (see `LICENSE`).
