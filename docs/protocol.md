# Platform protocol v1

The brain and a platform client are separate processes. The brain spawns the client for one session and talks to it over stdin/stdout using one JSON object per line. Diagnostics go to stderr (redirected by the brain-side client to `~/.lindive/platform-server.log`) and to log files, never to stdout.

## Lifecycle

- Spawn per session: the client starts lazily on the first request and exits on stdin EOF. The desktop app creates one client per task run and closes it when the run ends.
- A request that times out (30 seconds) or a crashed client ends the session with a clear error. There is no automatic restart in this iteration.
- The fake platform stays in-process for unit tests. The real X11 client is the subprocess.

## Envelopes

Request:

```json
{"v": 1, "id": 7, "method": "launch", "params": {"argv": ["firefox"]}}
```

Success response:

```json
{"v": 1, "id": 7, "ok": true, "result": "launched firefox pid=1234"}
```

Error response:

```json
{"v": 1, "id": 7, "ok": false, "error": {"code": "executor_error", "message": "unknown executable: foo"}}
```

`id` values increase monotonically per session and are echoed back. Responses with a mismatched id or version are protocol errors on the brain side.

## Methods

| Method | Params | Result |
|---|---|---|
| `launch` | `argv` (non-empty list of strings) | observation string |
| `click` | `x`, `y` (integers) | observation string |
| `type` | `text` | observation string |
| `focus` | `query` | observation string |
| `windows` | `{}` | list of window title strings |
| `screenshot` | `{}` | base64 PNG string or null |

Unknown methods and malformed envelopes return `ok: false` with code `invalid_request`. Executor failures return code `executor_error` with the failure message.

## Launch semantics (X11 client)

`launch` is focus-or-launch:

1. Search existing windows by title, then by WM class, for the program name. Matching is substring-based on normalized text, so reverse-DNS classes such as `org.gnome.Nautilus` match `nautilus`.
2. If a matching window exists, focus it and return without starting a process. If the window vanishes between listing and focus, the X11 client re-lists and retries the focus once.
3. Otherwise start the program detached (no shell, stdout/stderr to a log file, new session, home directory as cwd).
4. Poll windows every 250 ms for up to 5 seconds. If no matching window appears, the request fails with `executor_error`, which feeds the brain correction loop.

## Timeouts

Every request has a 30 second budget on the brain side. Screenshot capture in the X11 client uses 30 second subprocess timeouts per capture tool, so on the fallback path the brain-side budget can expire first and end the session.
