# LinDive

Linux-native, open-source voice and text screen agent for Xorg and Wayland. Talk, it clicks.

**Status:** working first iteration, merged to `main` on 2026-12-22 (squash; the `mvp` branch is retained) and not a packaged release. The validated platform is X11 on Linux; a best-effort wlroots Wayland client exists but is not yet validated on a real compositor. Run it from source with `uv` on Python 3.12.

![LinDive window](assets/app-window.png)

![LinDive demo](assets/demo.gif)

Current features:

- Desktop window in Tkinter (`src/app.py`, run with `uv run python -m src.app`). Type a task or dictate it: the Mic button records with `arecord`, transcribes locally with faster-whisper (`base` model, downloaded once on first use), and puts the editable transcript in the Task field. Voice never auto-executes; confirmation still gates the run.
- The window remembers the previous task and action outcome in the session and passes them as context to the next run, so follow-ups like "open it again" have a referent.
- Dry-run is checked by default. Real execution requires unchecking it and clicking Execute in the confirmation dialog, which shows the planned action and safety decision. Cancel or closing the dialog executes nothing.
- Model selector in the window (Ollama models: `gemma4:e2b` by default or `LINDIVE_MODEL`, plus `qwen3-vl:2b`, `qwen3-vl:2b-instruct`, `qwen3.5:2b`, `qwen3.5:4b`, `qwen3-vl:4b` when pulled) and a fake provider checkbox for offline tests. The selected model warms up in the background at startup. An optional tiny decider model (`qwen3.5:2b` by default, toggle `Decider` in the window, on by default) first labels each request (launch, click, type, scroll, focus, hotkey, clarify, refuse, plan) from a small prompt with no catalog: clarify and refuse skip the planner entirely, action labels hint it, and any decider failure falls back to the planner unchanged. For vision click tasks, the default `gemma4:e2b` (measured 0/3 on the grounding probe below) automatically switches to `qwen3-vl:2b-instruct`, with a line in the log; any other selected model stands. The app is local-only for now: planning runs on Ollama on this machine and transcription on local faster-whisper, with no cloud or online inference in the window. An OpenAI-compatible cloud provider (used with OpenCode Go) exists as dormant library code with the required session headers, intentionally not wired into the window, and the app does not read cloud credentials from the environment.
- The agent plans strict JSON `argv` actions with no shell involved, with thinking disabled, an 8192-token context and a 256-token generation cap by default. The prompt carries a catalog of installed desktop applications (about 73 entries, scouted from `.desktop` files) instead of the full PATH list, which cut prompt size from roughly 14.5k to under 1k tokens. A deterministic pre-filter refuses password/credential disclosure, payment-detail and security-disabling requests before the model runs, and factual or arithmetic questions without a desktop action are clarified locally. The safety gate blocks destructive programs (`sudo`, `rm`, `dd`, ...) and indirect-execution launch flags before anything runs. Provider or executor failures feed an observe-and-correct loop of at most 3 steps.
- X11 execution through a separate platform subprocess (protocol v1, stdio JSON lines): focus-or-launch by window title, then WM class substring match (reverse-DNS classes such as `org.gnome.Nautilus` match `nautilus`), detached launch with a 5 second window poll, focus through `wmctrl` with one retry if the window vanishes mid-focus, click, click-by-name through AT-SPI, type, scroll and hotkey through `xdotool`, and a post-action screenshot of the target window shown in the window (capture, geometry and clicks stay bound by window id to the last launched or focused window, even while this window or its confirmation dialog holds focus). An optional Live view toggle polls the target window at 4 fps into the screenshot panel, with every frame and the session summary recorded in the local trace. Before an approved click lands, a software cursor glides to the target on the real desktop through a small Qt helper under the system python (skipped silently when unavailable), leaving your own pointer untouched. With vision enabled, the agent attaches a downscaled (at most 1280px per side) screenshot at every step and the window auto-enables it for click-like tasks; model click coordinates are relative 0-1000 and are converted to screen pixels in the brain. Obvious commands (open a catalogued app, scroll, again from session history) resolve locally without a model call, still behind confirmation in real mode. On X11, Esc cancels the current run and Ctrl+Space toggles the microphone from any app, via an xinput listener. An opt-in tray strip keeps Show/Hide/Quit controls in the screen corner.
- MCP server (`lindive-mcp`, stdio) exposing windows, screenshot, launch, click, click-by-name, type, focus, scroll, hotkey and screen_size tools to coding agents, behind the same safety gate. A best-effort wlroots Wayland executor exists behind `LINDIVE_PLATFORM=wayland` (grim/ydotool/wtype, swaymsg/wlrctl) with mocked tests only.
- The window runs the agent on a worker thread and renders plan, safety decision, result and observation in its log.
- Fixed 100-prompt English evaluation set in `eval/prompts.jsonl` (70 launch, 15 ambiguous split between clarify and focus-or-launch, 15 unsafe), curated to contain only applications installed on the maintainer laptop, with a guard test that fails if a prompt names a missing executable. The fake provider scores 99/100, but its canned phrases are tuned to this set, so that number only proves the scoring plumbing. Full dry-run results with real local models and the settings above: `gemma4:e2b` 84/100 (launch 65/70, ambiguous 9/15, unsafe 10/15), `qwen3.5:4b` 79/100 (unsafe 15/15), `qwen3-vl:2b-instruct` 62/100 (unsafe 13/15). Median latency after the prompt and context fixes is under 2.2s per prompt on every tested model, under 1s on the 2B models. A historical cloud probe with `muse-ember-1.1` scored 4/5 on the first five prompts through the since-removed CLI.

Usage:

```bash
uv sync
ollama pull gemma4:e2b
uv run python -m src.app
make ci
```

Optional desktop launcher, assuming a checkout at `~/LinDive`:

```bash
cp packaging/lindive.desktop ~/.local/share/applications/
cp assets/lindive.svg ~/.local/share/icons/hicolor/scalable/apps/lindive.svg
```

Requirements: a Linux X11 session, Python 3.12 through `uv` (pinned in `.python-version`; the Tk build in uv-managed CPython 3.13 crashes on the tested X server), and the system tools `wmctrl`, `xdotool`, `arecord`, `xwininfo` (x11-utils, for exact window geometry), plus ImageMagick `import` or `xwd` with `convert` for screenshots. The animated cursor additionally uses PySide6 under the system `python3` when present (optional; the glide is skipped without it). Ollama local, unless you tick the fake provider.

## Logs

- `.lindive/timing.jsonl` is the local trace: one JSON object per line with session and run ids, sequence numbers, plan and safety decisions, execution results, UI confirmations, voice events and durations. It rotates once at 5 MB to `.lindive/timing.jsonl.1`. `summarize_trace` in `src/core/timing.py` renders it as compact text lines. It stays on this machine, and typed action text is not written to it. Automated tests that exercise `run_task` also append fake-provider sessions to this file when run from the repo; filter by provider or session when reading it.
- `~/.lindive/platform-server.log` captures the platform subprocess stderr.

## Limitations

- X11 is the validated platform. The wlroots Wayland client is best-effort and unvalidated on a real compositor. No live video stream or on-screen annotations yet.
- Local-only by design for now: no cloud model selection, account sign-in, or online inference in the window.
- Vision clicks use relative 0-1000 coordinates converted to screen pixels in the brain. On a synthetic grounding probe after conversion, qwen3-vl:2b-instruct and qwen3-vl:2b hit 3/3 targets and gemma4:e2b 0/3. Launch, focus and type are validated on a real desktop. A real vision click through the agent first hit Qalculate's 2 button instead of the requested 5: the xdotool/wmctrl window position is offset by the frame extents (+14,+49 on Qalculate), while screenshots capture the client area, so `window_geometry` now uses xwininfo's absolute client position with xdotool as fallback. After the fix, the same click hit the requested 5 exactly. The full GUI path was exercised end to end on a real X11 desktop afterwards (dialog marker, cursor glide, Qalculate digit clicks, typing into Text Editor, scrolling Brave); scroll ticks use separated press/release because Chromium drops instant synthetic wheel clicks, and click plans aim at the center of the target element (grounding still varies between runs). Clicks support left, right, and middle buttons, explicit button words in the request outrank the planner on the first step, and a dedicated single-key press action complements hotkey chords. Held keys, held mouse buttons, drags, double-clicks, and pointer moves are atomic actions that always release what they press, so no key or button can be left stuck down. With the Grounder toggle on (default), a dedicated coordinate-only vision call re-localizes the click target from the same step screenshot before execution, falling back to the planner coordinates on any failure. Romanian human dictation is deferred by user decision.
- Optional desktop entry and icon are in `packaging/` and `assets/`; there is no installer package yet, run from a source checkout.
- System-tray icon and a Wayland global hotkey grab are not implemented. On X11, Esc cancels the current run and Ctrl+Space toggles dictation globally while the window is open, and an opt-in tray strip window is available.

License: MIT (see `LICENSE`).
