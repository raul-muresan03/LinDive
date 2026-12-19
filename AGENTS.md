# AGENTS.md

Instructions for coding agents working in this repository. Project documentation is written in English.

## Project snapshot

LinDive is a Linux-native, open-source alternative to OpenAI Skydive for Xorg and Wayland: a voice and text screen agent that sees the screen, clicks, types, and navigates desktop apps.

Status: scaffold only. No application code exists yet (README and LICENSE only).

## Stack decisions (do not relitigate without measurements)

- Python core, managed exclusively with `uv`. No `pip`/`venv` workflows outside `uv`.
- The brain and the platform layer are separate processes behind a versioned protocol (`v1`, defined in `docs/protocol.md`). Commands such as `screenshot`, `click`, `type`, `hotkey`, and `window_list` cross that boundary as data, never as direct OS calls from the core. The X11 client is spawned per CLI session over stdio JSON lines, with a 30 second timeout per request.
- Platform clients are thin per environment: X11, wlroots (Wayland), and portal-based GNOME/KDE. Start with operating-system tools via subprocess (`grim`, `wtype`, `ydotool`, D-Bus portals); replace a client with native Rust only when timing logs show a measured bottleneck, behind the same protocol.
- The core must not import OS-specific APIs. All OS interaction lives in platform clients.

## Planned layout

- `src/linedive/core/` agent loop, safety gate, timing logger (pure Python, offline-testable)
- `src/linedive/providers/` model adapters over plain HTTP. No vendor SDKs
- `src/linedive/platform/` protocol types plus the fake client and per-environment clients
- `clients/` future native (Rust) platform clients
- `tests/` offline tests with fake providers/platforms and synthetic frames

## Commands

- `uv sync` installs the environment (runtime plus dev group).
- `make ci` is the single merge gate: ruff check, ruff format check, offline tests.
- `uv run pytest -q` runs the offline test suite only.
- Interactive text session: `uv run linedive --provider ollama --model gemma4:e2b` (add `--dry-run` to plan only).
- Evaluation: `uv run linedive --provider fake --platform fake --eval eval/prompts.jsonl --dry-run` for offline scoring in dry-run mode.

## Python style

PEP 8 (PEP 257 for docstrings where present). Full type annotations in every signature: all parameters except `self`/`cls`, plus the return type. Modern syntax for Python 3.10+: `list[str]`, `X | None`. Never `List`/`Optional` from `typing` in new code.

## Safety invariants (non-negotiable)

- Dry-run by default. Live input injection is opt-in per run.
- Esc Esc stops everything immediately and releases held input. User mouse/keyboard input always wins over agent input.
- Ask before sending, deleting, paying, or entering credentials. No answer means no.
- Password and secure-field values are never read or sent.
- No telemetry. Timing logs stay local.
- Screen and audio leave the machine only to the provider the user picked, after naming that destination and getting consent. Local servers bind to loopback only.
- Never commit secrets. Keys come from the environment or OS keyring; `.env` stays ignored.

## Testing

- Offline first: fake provider, fake platform, synthetic frames. No network, no real input injection in CI.
- A desktop smoke test (headless Xvfb or headless compositor) is part of the planned gate once a platform client exists.
- Every platform change must state in the PR where it was tested: X11, GNOME Wayland, KDE Plasma, Hyprland/wlroots, as applicable. State honestly what was not tested.

## Workflow

- Short-lived branches: `feat/`, `fix/`, `docs/`, `test/`, `chore/`, followed by a short description. Never commit directly to `main` after the initial scaffold.
- Conventional Commits. Use platform scopes where relevant: `feat(x11):`, `feat(wayland):`, `fix(gnome-portal):`.
- One PR is one coherent, verifiable unit. Link the issue it closes.
