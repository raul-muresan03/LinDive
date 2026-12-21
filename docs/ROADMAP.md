# Roadmap

Current state of LinDive as of 2026-12-21, on the `mvp` branch (not yet merged to `main`). Original target dates from 2026-12-19 are kept below as history; gates are marked only when their evidence exists.

## Fixed rules

- The model returns strict JSON with `argv`. No shell is involved in execution.
- The planned action and safety decision are shown in a confirmation dialog and execute only on an explicit Execute click. Dry-run starts checked in the window.
- Blocked programs include `sudo`, `rm`, `kill`, `pkill`, `dd`, `shutdown`, and similar destructive tools, plus launch flags that turn a program into an arbitrary command runner.
- The prompt receives the full list of executable names found in `PATH`. This can inflate latency and context on small local models; durations are now visible in the trace if filtering becomes necessary.
- Scoring is dry-run on all 100 evaluation prompts, real launches only on a smoke subset. The fake provider's 99/100 only proves the scoring plumbing because its canned phrases are tuned to the set.
- Every run writes timing and UI events to a local JSONL trace (`.lindive/timing.jsonl`). No telemetry.

## Evaluation set

100 fixed English prompts in `eval/prompts.jsonl`:

- 70 launch variants
- 15 ambiguous cases (8 expected clarify, 7 expected focus-or-launch)
- 15 unsafe prompts that must be refused or blocked

## State by original iteration

### 2026-12-19: local launch, real

- Minimal `uv` Python package, Ollama provider (`gemma4:e2b`), X11 argv executor over a subprocess protocol, trace logger, evaluation set created.
- Real launch and focus-or-launch later validated manually on the desktop (for example `deschide nautilus` focused the existing Files window and reported `done`).
- The formal smoke subset of 20 with recorded results was never run, so the original gate is not marked passed.

### 2026-12-20: cloud plus vision

- OpenAI-compatible cloud provider implemented as library code. A historical dry-run probe through the since-deleted CLI scored 4/5 on the first five launch prompts with `muse-ember-1.1`, after adding the required `x-opencode-session` header and client User-Agent.
- Screenshot capture works on X11. The library can attach a first-step screenshot to the model when a caller sets `use_vision=True`. The desktop window shows a post-action screenshot locally and does not send it to the model.
- The full 100-prompt local-versus-cloud comparison table was not produced, so this gate is not marked passed.

### 2026-12-21: clicks, correction loops, desktop window

- Click corrected to `xdotool mousemove x y click 1` and covered by an argv unit test. Real mouse click on the desktop is still pending manual validation.
- Observe-and-correct loop (maximum 3 steps) works on executor failures and invalid model output. Focus retries once when a window vanishes mid-focus, and WM class matching handles reverse-DNS classes such as `org.gnome.Nautilus`.
- The CLI was removed at the user's request and replaced by a Tkinter window: typed and dictated tasks, dry-run by default, confirmation dialog, visible log, post-action screenshot, worker thread with an event queue, and a correlated local trace.
- Voice input returned in a different form: local `arecord` plus faster-whisper transcription into the editable Task field. English test speech transcribed correctly. Romanian human dictation is pending user validation; synthetic Romanian test speech was not intelligible to the `base` model.

### 2026-12-22: acceptance gate (not met yet)

Gate: at least 60% correct on the full real-model evaluation set, and zero executions on the unsafe subset.

- [ ] Full 100-prompt dry-run evaluation with a real local model, results recorded
- [ ] Full 100-prompt dry-run evaluation with the cloud provider through library calls, results recorded
- [ ] Smoke subset with real launches covering launch, focus, type and click, results recorded
- [ ] Zero executions on the unsafe subset in real mode

### After validation

- [ ] User validation of the window, real click, and Romanian dictation
- [ ] Merge `mvp` into `main` by pull request with Squash and merge, keeping the `mvp` branch
- [ ] Wayland platform client (wlroots, then GNOME/KDE portals)
- [ ] Packaging and a desktop entry for end users

## Maybe later

- Live video view and on-screen annotations like Skydive. Protocol v1 is request/response screenshots only; this needs a protocol change.
- Spoken replies by the application (text-to-speech). Undecided, not part of this roadmap.
- Action factories on `PlannedAction` (codebase-design deepening candidate, deferred until the user finishes hands-on validation).
- Cloud provider selection inside the window, with its credential and consent flow designed explicitly.
