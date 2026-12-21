# AGENTS.md

Instructions for coding agents working in this repository. Project documentation is written in English.

## Project snapshot

LinDive is a Linux-native, open-source alternative to OpenAI Skydive for Xorg and Wayland: a text and voice screen agent that sees the screen, clicks, types, and navigates desktop apps.

Status as of 2026-12-21: working first iteration on the long-running `mvp` branch (not yet merged to `main`). A Tkinter desktop window (`src/app.py`) accepts typed or dictated tasks, the agent plans strict JSON actions through a safety gate, and a separate X11 platform subprocess executes them. Wayland is planned, not implemented. There is no CLI: the `lindive` command and `src/cli.py` were removed at the user's request. The only installed script is the internal `lindive-x11-client` platform server entry point used by the subprocess client.

## Stack decisions (do not relitigate without measurements)

- Python core, managed exclusively with `uv`. No `pip`/`venv` workflows outside `uv`. Python is pinned to 3.12 (`.python-version`, `requires-python = ">=3.12,<3.13"`) because the Tk build in uv-managed CPython 3.13.5 crashes with an XCB assertion on the tested X server; revisit only with a fixed interpreter or toolkit.
- Runtime dependencies stay minimal: `httpx` for providers, `faster-whisper` for local speech-to-text (`av` is pinned to 12.3.0 because faster-whisper 1.2.1 breaks with newer PyAV). The GUI is stdlib Tkinter, no GUI dependency.
- The brain and the platform layer are separate processes behind a versioned protocol (`v1`, defined in `docs/protocol.md`). Methods `launch`, `click`, `type`, `focus`, `windows`, `screenshot` cross that boundary as data, never as direct OS calls from the core. The desktop app creates one subprocess client per task run, spawned lazily over stdio JSON lines, with a 30 second timeout per request; a crashed or timed-out client ends that run. Replace a client with native Rust only when trace logs show a measured bottleneck, behind the same protocol.
- Platform clients are thin per environment. X11 is implemented over `wmctrl`, `xdotool`, and ImageMagick `import` (fallback `xwd` + `convert`). wlroots and GNOME/KDE portals are future work. The core must not import OS-specific APIs. All OS interaction lives in platform clients.
- Providers are adapters over plain HTTP with one `plan()` method: fake (offline tests), Ollama local (the window default, model from `LINDIVE_MODEL` or `gemma4:e2b`), and an OpenAI-compatible cloud provider that is currently library-only. The window does not select the cloud provider and the app does not read `OPENCODE_GO_*` environment variables; construct `OpenAICompatibleProvider` with explicit `model`, `base_url`, `api_key` in code.
- Voice input is local speech-to-text, never audio sent to the planner model: Mic records with `arecord`, faster-whisper transcribes, and the editable transcript goes into the same Task field as typed text. It never auto-executes.
- Layout is flat: package files live directly in `src/` (Hatch `packages = ["src"]`, imports are `src.*`). There is no `src/lindive/` folder.

## Layout

- `src/app.py` Tkinter window, worker thread and event queue, confirmation dialog, mic recording and transcription
- `src/core/` agent loop, safety gate, trace logger (`TimingLog`, `summarize_trace`), protocol types, executable collection
- `src/providers/` fake, Ollama and cloud model adapters over plain HTTP. No vendor SDKs
- `src/platform/` Executor protocol, fake in-process platform for tests, stdio subprocess client, protocol server, X11 executor
- `src/evaluation.py` dry-run scoring library for `eval/prompts.jsonl` (no command-line runner; scoring runs through tests and library calls)
- `clients/` future native (Rust) platform clients
- `tests/` offline tests with fake providers/platforms and synthetic frames

## Commands

- `uv sync` installs the environment (runtime plus dev group) using the pinned Python.
- `make ci` is the merge gate: ruff check, ruff format check, offline tests. It runs locally only; there is no GitHub Actions workflow and no required status check on `main` yet.
- `uv run pytest -q` runs the offline test suite only.
- Desktop app: `uv run python -m src.app` (X11 session required; dry-run starts checked).
- Local model: `ollama pull gemma4:e2b` before first real-model run.

## Python style

PEP 8 (PEP 257 for docstrings where present). Full type annotations in every signature: all parameters except `self`/`cls`, plus the return type. Modern syntax for Python 3.12+: `list[str]`, `X | None`. Never `List`/`Optional` from `typing` in new code.

## Safety invariants

Implemented today:

- The window starts with dry-run checked. Real execution requires unchecking it and clicking Execute in the confirmation dialog; Cancel, closing the dialog, or closing the window with a dialog pending executes nothing. The library `Agent.run` is caller-controlled (`dry_run` defaults to False), so library callers must pass their own gate.
- The safety gate (`check_action`) blocks destructive programs and indirect-execution launch flags before any executor call, and rejects malformed click/type/focus plans.
- The planned action and safety decision are shown before execution. Unsafe, payment or credential requests are refused by the model prompt, not by deterministic code; treat that layer as advisory and keep the confirmation step.
- No telemetry. The trace (`.lindive/timing.jsonl`) and platform log (`~/.lindive/platform-server.log`) stay local. Typed action text is excluded from trace plan events.
- Audio is transcribed locally and never leaves the machine. The post-action screenshot shown in the window stays local; library vision (`use_vision=True`) would send a screenshot to the chosen provider, so enable it only with an accepted destination.
- Never commit secrets. Cloud keys are constructor parameters today; `.env` stays ignored and is not read by the app.

Not implemented yet (design goals, do not claim otherwise):

- Global Esc Esc stop and user-input preemption over agent input.
- Deterministic detection of sending, deleting, paying or credential entry beyond the model prompt and the program/flag blocklist.
- Password or secure-field detection in screenshots or typed text.

## Testing

- Offline first: fake provider, fake platform, synthetic frames. No network and no real input injection in the automated suite. `make ci` passed with 40 tests on 2026-12-21.
- One real-subprocess test reads windows and screenshot only and skips without `DISPLAY`. There is no Xvfb on the dev machine and no headless CI job yet; click/type/focus are covered at the argv level in unit tests, and real-desktop launch/focus were validated manually by the user. Real click and Romanian human dictation are still pending manual validation.
- Every platform change must state in the PR where it was tested: X11, GNOME Wayland, KDE Plasma, Hyprland/wlroots, as applicable. State honestly what was not tested.

## Workflow

- Current integration branch is `mvp`. Work lands there in separate coherent Conventional Commits; do not commit directly to `main`.
- `main` is protected by a ruleset: pull request required, linear history required, force pushes and deletions blocked, zero approvals and no required status checks while solo. Merge `mvp` into `main` with Squash and merge and keep the `mvp` branch, per the user's decision.
- Use platform scopes where relevant: `feat(x11):`, `fix(ui):`, `feat(voice):`.
- One PR is one coherent, verifiable unit. Link the issue it closes.
