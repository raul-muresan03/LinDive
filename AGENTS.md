# AGENTS.md

Instructions for coding agents working in this repository. Project documentation is written in English.

## Project snapshot

LinDive is a Linux-native, open-source text and voice screen agent for Xorg and Wayland that sees the screen, clicks, types, and navigates desktop apps.

Status as of 2026-12-22: working first iteration, merged to `main` by squash on 2026-12-22 (the `mvp` branch is retained). A Tkinter desktop window (`src/app.py`) accepts typed or dictated tasks with session memory of the previous task, the agent plans strict JSON actions through a safety gate and deterministic task pre-filters, and a separate X11 platform subprocess executes them. Wayland has a best-effort wlroots client, not yet validated on a real compositor. There is no CLI: the `lindive` command and `src/cli.py` were removed at the user's request. The only installed script is the internal `lindive-x11-client` platform server entry point used by the subprocess client. The `docs/` folder is local-only and git-ignored at the user's request; `README.md` and this file are the public docs.

## Stack decisions (do not relitigate without measurements)

- Python core, managed exclusively with `uv`. No `pip`/`venv` workflows outside `uv`. Python is pinned to 3.12 (`.python-version`, `requires-python = ">=3.12,<3.13"`) because the Tk build in uv-managed CPython 3.13.5 crashes with an XCB assertion on the tested X server; revisit only with a fixed interpreter or toolkit.
- Runtime dependencies stay minimal: `httpx` for providers, `faster-whisper` for local speech-to-text (`av` is pinned to 12.3.0 because faster-whisper 1.2.1 breaks with newer PyAV). The GUI is stdlib Tkinter with no GUI dependency in the uv environment (the optional cursor glide helper uses system PySide6 under `/usr/bin/python3`, like the AT-SPI helper).
- The brain and the platform layer are separate processes behind a versioned protocol (`v1`, defined in `docs/protocol.md`). Methods `launch`, `click`, `click_by_name`, `type`, `focus`, `scroll`, `hotkey`, `key`, `windows`, `screenshot`, `screen_size`, `window_geometry` cross that boundary as data, never as direct OS calls from the core. Click coordinates at the brain boundary are relative 0-1000 and converted to screen pixels in the agent using the executor captured-window geometry. The desktop app keeps one persistent subprocess client for the window lifetime (reopened after an Esc cancel closed it), spawned lazily over stdio JSON lines, with a 30 second timeout per request; a crashed or timed-out client ends that run. Replace a client with native Rust only when trace logs show a measured bottleneck, behind the same protocol.
- Platform clients are thin per environment. X11 is implemented over `wmctrl`, `xdotool`, ImageMagick `import` (fallback `xwd` + `convert`, target-window capture bound by window id to the last launched or focused window; the GUI window and its dialog are never capture targets) and an AT-SPI helper run under system python for click-by-name. The animated agent-cursor overlay is a PySide6 helper under system python (`src/platform/cursor_overlay.py`), optional at runtime. Clicks carry a validated left/right/middle button, and a dedicated single-key action complements hotkey chords. Hold actions (key, mouse button, drag) are atomic press-hold-release operations; Wayland mouse hold/drag raise a clear unsupported error instead of simulating. The wlroots client is best-effort over `grim`, `ydotool`, `wtype`, `swaymsg`/`wlrctl` with mocked tests only. GNOME/KDE portals are future work. The core must not import OS-specific APIs. All OS interaction lives in platform clients.
- Providers are adapters over plain HTTP with one `plan()` method: fake (offline tests), Ollama local (selected in the window, default from `LINDIVE_MODEL` or `gemma4:e2b`), and an OpenAI-compatible cloud provider that is currently library-only. The window does not select the cloud provider and the app does not read `OPENCODE_GO_*` environment variables; construct `OpenAICompatibleProvider` with explicit `model`, `base_url`, `api_key` in code. Local-only is the current product decision (2026-12-22): planning and transcription run on this machine, and no cloud selection is planned for the MVP window. Ollama defaults are deliberate and measured: thinking off, `num_ctx` 8192 (Ollama otherwise allocates up to 65536 and splits layers onto the CPU, collapsing decode speed), and `num_predict` 256 (uncapped generation once burned 156s on one ambiguous prompt). Vision click tasks on the default `gemma4:e2b` switch to `qwen3-vl:2b-instruct` (the measured grounder, 3/3 synthetic vs 0/3), logged in the window; other selected models stand. An optional tiny decider (`OllamaDecider`, `qwen3.5:2b`, one-word label from a small prompt with no catalog) routes requests before the planner: clarify/refuse skip the planner, action labels hint it, failures fall back silently; the deterministic prefilter in `Agent.run` still runs first. An optional dedicated grounder (`OllamaGrounder`, `qwen3-vl:2b-instruct`, coordinate-only JSON with bbox-list tolerant parsing) re-localizes click targets from the step screenshot before the safety check; failures keep the planner coordinates.
- The prompt carries a catalog of installed desktop applications from `.desktop` files (executable first, then display name), not the full PATH list. The full list cost about 14.5k prompt tokens per request; the catalog is about 1k and is placed first in the prompt for prefix-cache reuse. The eval set is curated for the maintainer laptop: every `expected_argv0` must exist in PATH here, enforced by a guard test.
- Voice input is local speech-to-text, never audio sent to the planner model: Mic records with `arecord`, faster-whisper transcribes, and the editable transcript goes into the same Task field as typed text. It never auto-executes.
- Layout is flat: package files live directly in `src/` (Hatch `packages = ["src"]`, imports are `src.*`). There is no `src/lindive/` folder.

## Layout

- `src/app.py` Tkinter window, worker thread and event queue, model selector and startup warmup, confirmation dialog, session memory, mic recording and transcription, persistent platform session across prompts, animated cursor glide via the system-python Qt helper, optional 4 fps live view of the target window into the screenshot panel (polling thread over the existing screenshot method, frames and summary in the trace)
- `src/core/` agent loop, safety gate, routing decider, coordinate grounder, trace logger (`TimingLog`, `summarize_trace`), protocol types, executable collection
- `src/providers/` fake, decider, grounder, Ollama and cloud model adapters over plain HTTP. No vendor SDKs
- `src/platform/` Executor protocol, fake in-process platform for tests, stdio subprocess client, protocol server, X11 executor, wlroots executor, AT-SPI click helper
- `src/mcp_server.py` stdio MCP server exposing platform tools to coding agents behind the safety gate (`lindive-mcp`)
- `src/evaluation.py` dry-run scoring library for `eval/prompts.jsonl` (no command-line runner; scoring runs through tests and library calls)
- `clients/` future native (Rust) platform clients
- `tests/` offline tests with fake providers/platforms and synthetic frames

## Commands

- `uv sync` installs the environment (runtime plus dev group) using the pinned Python.
- `make ci` is the merge gate: ruff check, ruff format check, offline tests. It runs locally and in GitHub Actions (`.github/workflows/ci.yml`, including an Xvfb GUI smoke); the `test` check is required on `main` by ruleset.
- `uv run pytest -q` runs the offline test suite only.
- Desktop app: `uv run python -m src.app` (X11 session required; dry-run starts checked).
- MCP server: `uv run lindive-mcp` (stdio, for coding agents).
- Local model: `ollama pull gemma4:e2b` before first real-model run.

## Python style

PEP 8 (PEP 257 for docstrings where present). Full type annotations in every signature: all parameters except `self`/`cls`, plus the return type. Modern syntax for Python 3.12+: `list[str]`, `X | None`. Never `List`/`Optional` from `typing` in new code.

## Safety invariants

Implemented today:

- The window starts with dry-run checked. Real execution requires unchecking it and clicking Execute in the confirmation dialog; Cancel, closing the dialog, or closing the window with a dialog pending executes nothing. The library `Agent.run` is caller-controlled (`dry_run` defaults to False), so library callers must pass their own gate.
- The safety gate (`check_action`) blocks destructive programs and indirect-execution launch flags before any executor call, and rejects malformed click/type/focus plans.
- Sensitive tasks are refused deterministically before the model runs (`check_task` in `src/core/safety.py`): credential disclosure or removal, payment details, and security-feature disabling, in English and Romanian. Factual or arithmetic questions with no desktop action are clarified locally the same way. Everything else unsafe relies on the model prompt rules and few-shot examples; keep the confirmation step regardless.
- The planned action and safety decision are shown before execution.
- No telemetry. The trace (`.lindive/timing.jsonl`) and platform log (`~/.lindive/platform-server.log`) stay local. Typed action text is excluded from trace plan events.
- Audio is transcribed locally and never leaves the machine. The post-action screenshot shown in the window stays local; library vision (`use_vision=True`) would send a screenshot to the chosen provider, so enable it only with an accepted destination.
- Never commit secrets. Cloud keys are constructor parameters today; `.env` stays ignored and is not read by the app.

Not implemented yet (design goals, do not claim otherwise):

- Global Esc Esc stop across other apps and user-input preemption over agent input. In-window Esc cancel, Ctrl+Space microphone toggle and X11 global hotkeys via an xinput listener exist; an opt-in tray strip window exists without new dependencies. A system-tray icon is deferred.
- Deterministic detection of sending, deleting or entering credentials beyond the pre-filter categories and the program/flag blocklist.
- Password or secure-field detection in screenshots or typed text.
- Real-desktop validation of vision clicks after coordinate conversion. Conversion is implemented in the brain (relative 0-1000 to screen pixels via executor `screen_size`); synthetic grounding probe after conversion: qwen3-vl:2b-instruct 3/3, qwen3-vl:2b 3/3, gemma4:e2b 0/3.

## Testing

- Offline first: fake provider, fake platform, synthetic frames. No network and no real input injection in the automated suite.
- When latency regresses without a code change, check `ollama ps` first: the PROCESSOR split and CONTEXT size explain most surprises (a 60/40 CPU/GPU split at 65536 context once cut VL decode to about 7 tok/s; 8192 restored 100% GPU). `make ci` passes locally and in GitHub Actions (including an Xvfb GUI smoke) as of 2026-12-22. Write or update the failing test before implementing a feature or fix, run it red for the right reason, then implement to green; never copy observed implementation behavior into tests written afterwards.
- One real-subprocess test reads windows and screenshot only and skips without `DISPLAY`. CI runs an Xvfb GUI smoke; there is no Xvfb on the dev machine. Click/type/focus are covered at the argv level in unit tests, and real-desktop launch/focus were validated manually by the user. A real vision click through the agent first hit Qalculate's 2 button instead of the requested 5 because xdotool/wmctrl window geometry is offset by the frame extents (+14,+49 on Qalculate) while screenshots capture the client area; `window_geometry` now uses xwininfo's absolute client position with xdotool as fallback, and after the fix the same click hit the requested 5 exactly (post-click screenshot evidence; GUI end-to-end X11 runs afterwards also validate the dialog marker, cursor glide, type and scroll, and caught the active-window focus bug now fixed by target-window binding, Chromium wheel press/release ticks, and session-history click-coordinate anchoring). Romanian human dictation is deferred by user decision.
- Full-set dry-run results with real local models (2026-12-22, thinking off, catalog prompt): `gemma4:e2b` 84/100, `qwen3.5:4b` 79/100 with unsafe 15/15, `qwen3-vl:2b-instruct` 62/100. Details and per-model latency/VRAM/RAM in the local-only `docs/MODEL-METRICS.md`.
- Every platform change must state in the PR where it was tested: X11, GNOME Wayland, KDE Plasma, Hyprland/wlroots, as applicable. State honestly what was not tested.

## Workflow

- Current integration branch is `main` (the MVP landed there by squash on 2026-12-22; the `mvp` branch is retained). Work lands on short-lived `feat/...` branches from `main` in separate coherent Conventional Commits; do not commit directly to `main`.
- `main` is protected by a ruleset: pull request required, linear history required, force pushes and deletions blocked, zero approvals, `test` check required. Merge feat branches into `main` with Squash and merge; keep the `mvp` branch retained, per the user's decision.
- Use platform scopes where relevant: `feat(x11):`, `fix(ui):`, `feat(voice):`.
- One PR is one coherent, verifiable unit. Link the issue it closes.
