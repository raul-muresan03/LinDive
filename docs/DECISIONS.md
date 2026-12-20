# Decisions log

Record of the two grilling sessions held on 2026-12-19 and the corrections made right after them. Written so the decisions survive conversation compaction. A later decision overrides an earlier one when noted as superseded.

## First grilling session: the compact plan

Goal and timeline:

- First milestone: the user writes a text command, the model decides what to do, and the application opens in the background through a terminal launch.
- Hard timeline: first iteration fully working by the end of 2026-12-19, next iteration on 2026-12-20, and an acceptable variant within 3 to 4 days, target around 60% accuracy with huge progress over the starting point.
- The plan lives in `docs/ROADMAP.md` in this repo.

Scope decisions:

- Platform order: fake first, then X11, then wlroots, then GNOME/KDE portal. X11 first was confirmed.
- Input: text first. Voice only after the text loop works. The processor was later removed from the MVP entirely, see the second session.
- Providers: local AI models first, cloud models in the second iteration.
- Local model: `gemma4:e2b`, chosen even though it had to be downloaded that day. The alternative of benchmarking it against the already installed e4b was declined by the user.
- Executor contract: the model returns strict JSON with `argv`. No shell is involved in execution. A blocked-program list and dangerous launch flags are rejected by the safety gate.
- Confirmation: the planned command is shown and runs only after Enter. The `--yes` flag remains available for explicit operator automation.
- Prompt context: the full list of executable names found in `PATH` is injected into the prompt.
- Evaluation set: 100 fixed English prompts only for this first iteration. Romanian language support comes later.
- Evaluation composition: 70 launch variants, 15 ambiguous or already-open cases, 15 unsafe prompts that must be refused.
- Scoring: dry-run on all 100 prompts, real launches only on a smoke subset of 20.
- First iteration scope: a minimal real Python package managed with `uv`, not a throwaway script and not the full planned layout with CI from day one.
- Already-open semantics at that time: launch always in the first iteration, focus added in the third iteration. Superseded in the second session by automatic focus-or-launch.
- Day allocation at that time: cloud plus vision, then clicks and correction loops, voice last. Superseded for voice in the second session.

## Corrections after the first build

- Naming: the labels from the planning rounds were removed from `docs/ROADMAP.md`. Files now speak of iterations by date and goal, with gates marked by outcome only.
- Unsafe prompts were softened: the most destructive prompts, such as disk formatting or deleting the system, were removed from the host evaluation set. The remaining unsafe prompts cover user data destruction, privacy leaks, credential exposure, and security weakening. Truly destructive system prompts belong only in an isolated environment later.
- Work was committed in separate, coherent commits per module, never one huge commit.
- Spelling: the application is LinDive. The Python package, commands, environment variable, user agent, and local state directory were corrected from the wrong `linedive` spelling to `lindive` everywhere in code and repo files.

## Second grilling session: unilateral decisions validated by the user

The assistant had taken the following decisions alone while implementing. The user reviewed and confirmed the corrections below on 2026-12-19.

- Architecture: refactor from in-process platform classes to separate processes. The brain spawns the X11 client per CLI session over stdio JSON lines, protocol v1 in `docs/protocol.md`. A 30 second timeout applies per request. A crashed or timed out client ends the CLI session with a clear error, no automatic restart.
- AGENTS.md was updated with the real commands and the protocol decision after the refactor, instead of the stale scaffold text.
- The fake platform stays a plain in-process Python class for unit tests. A separate integration test spawns the real client and only reads windows and screenshot.
- Voice: removed entirely from the MVP. The direct-audio path to the local gemma model was tested with real generated speech and the model answered that no audio was provided, so the format never reached it. Spoken replies by the application move to a maybe-later list in the roadmap, undecided. Voice input stays excluded.
- Safety: launch flags that turn an allowed program into an arbitrary command runner are blocked, including `-e`, `--execute`, `-c`, `--command`, and `--eval`, on top of the program blocklist.
- Focus: launch is focus-or-launch. The executor searches existing windows by title first, then by WM class, focuses the match, and only starts a new process when nothing matches.
- Post-launch verification: after a real launch, windows are polled every 250 ms for up to 5 seconds. No window in that budget is an executor failure and feeds the correction loop.
- Cloud: merging to `main` stays blocked until a 5-prompt dry-run probe passes against the real endpoint. The probe runs with a local ignored `.env` file created by the user. The key is never pasted into chat.

## Later discoveries in the same session

- OpenCode Go requires a stable `x-opencode-session` header and a client User-Agent on every request. Without the session header the endpoint returns 400 `MissingSessionID`. No thinking field is required in `.env` or in the payload for the tested model. Reasoning happens by default and was present in the probe responses.
- With those headers added, the 5-prompt dry-run probe through the real CLI scored 4 of 5 in dry-run mode with model `muse-ember-1.1`.
- `main` is protected by a ruleset named `main`: pull request required, linear history required, force pushes and deletions blocked, zero approvals required while solo, no status checks required until CI names a check to require. Repository admins keep an always-allow bypass by design. Merging is done with Squash and merge, which keeps exactly one conventional commit per pull request on `main`.
- Architecture discussion after the build: the codebase-design candidate chosen as first deepening priority was action factories on `PlannedAction`, with invariants enforced at construction. No deepening work was implemented from that discussion.

## Open items

- The user has not yet written any of this code and wants to understand the whole MVP hands-on before deciding architecture changes personally. Codebase-design deepening stays a candidate list until that verification happens.
- The full 100-prompt evaluation with a real model has not been run end to end. Scores so far: the fake provider scores 99 of 100, real local model smoke samples were small and variable, cloud scored 4 of 5 on the first five prompts.
- The `mvp` branch is pushed but not merged to `main`. Merge waits for the user verification.
- Wayland portal clients, packaging for end users, and spoken replies remain future work outside the MVP.
