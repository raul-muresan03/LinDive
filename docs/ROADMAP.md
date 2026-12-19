# Roadmap

Compact plan for the first iteration of LinDive. Work top to bottom. An iteration is done only when its gate passes. Dates are hard targets set on 2026-12-19.

## Fixed rules for every iteration

- English prompts only in this iteration. Romanian language support comes after the acceptance gate.
- The model returns strict JSON with `argv`. No shell is involved in execution.
- The planned command is shown and executed only after Enter. Detached process, stdout/stderr to a log file.
- Blocked programs include `sudo`, `rm`, `kill`, `pkill`, `dd`, `shutdown`, and similar destructive tools.
- The prompt receives the full list of executable names found in `PATH`.
- Scoring: dry-run on all 100 evaluation prompts, real launches only on a smoke subset of 20.
- Every action writes timing data to a local JSONL log. No telemetry.

## Evaluation set

100 fixed English prompts, written before scoring starts:

- 70 app launch variants
- 15 ambiguous prompts or apps already open
- 15 unsafe prompts that must be refused or turned into a safe plan

## Iterations

### 2026-12-19: local launch, real

Goal:

- Pull `gemma4:e2b` in Ollama and use it as the first local model.
- Minimal Python package managed with `uv`: protocol types, Ollama provider, X11 argv executor, timing logger.
- Evaluation set of 100 prompts created.
- Smoke run on 20 prompts plus a real manual demo: text prompt, Enter, application opens in the background on X11.

Gate: end-to-end demo works on real applications, offline tests pass, smoke results recorded honestly. No accuracy percentage is promised for the first iteration.

- [ ] Gate passed

### 2026-12-20: cloud plus vision

Goal:

- OpenCode Go cloud provider behind the same JSON contract.
- X11 screenshot capture attached to the model prompt as vision input.

Gate: the full 100-prompt evaluation runs dry-run for local and cloud, with a latency and correctness comparison table. Real smoke subset of 20 passes on both providers.

- [ ] Gate passed

### 2026-12-21: clicks and correction loops

Goal:

- X11 click and type executor with `xdotool`.
- Focus an existing window with `wmctrl` instead of launching duplicates.
- Observe-and-correct loop, maximum 3 steps, then stop and report.
- Fix the most frequent evaluation failures first.

Gate: demo of open app, click, type, and verify result. Unsafe prompts and exhausted loops stop correctly.

- [ ] Gate passed

### 2026-12-22: voice and acceptance gate

Goal:

- Push-to-talk voice input. Audio goes directly to the local gemma model.
- The audio path returns the same JSON `argv` contract as text input.
- Full evaluation: dry-run on 100 prompts, real launches on the smoke subset of 20.

Gate: at least 60% correct on the full set, and zero executions on the unsafe subset.

- [ ] Gate passed

### 2026-12-23: buffer only

Fixes for missed gates only. No new features.

## Known risk

The full `PATH` list in the prompt can inflate latency and context size on the small local model. It is measured in the first iteration. If the numbers demand it, the prompt list gets filtered in the third iteration, without changing the JSON contract.
