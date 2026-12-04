# Local chat streaming: coordinator SSE passthrough + REPL error detail (2026-12-03)

## Defect
`aq [local]` printed `Streaming error:` with an empty message. The hybrid coordinator
(`POST :8003/v1/chat/completions`, `stream=true`) buffered the whole completion
(live measurement: http 200, time_to_first_byte 81.6 s == total 81.6 s) while llama.cpp (:8080)
and the switchboard (:8085) stream token by token. The REPL's `httpx.AsyncClient(timeout=120.0)`
then raised `ReadTimeout`, whose `str()` is empty.

## Root cause and fix
- `_proxy_openai_request_via_coordinator` (ai-stack/mcp-servers/hybrid-coordinator/extensions/openai_a2a_handlers.py)
  called `client.post(...)` and returned `upstream.content`. For `stream: true` it now uses `client.stream` and
  forwards raw SSE chunks through a `web.StreamResponse`. Routing/profile headers are still set. Routing
  (context/profile selection) happens before the call, unchanged. The `/v1/responses` handler needs the full body
  to synthesize its reply, so it passes `allow_stream=False` and stays buffered. Non-stream requests are unchanged.
  The read timeout for streams bounds the gap between chunks (`timeout_s` or `COORDINATOR_STREAM_READ_TIMEOUT_S`, default 600 s).
- REPL (scripts/ai/aq-coordinator-repl): `httpx.Timeout(read=AQ_REPL_STREAM_READ_TIMEOUT_S default 180, connect=10)`;
  `describe_exception` prints the type name and phase (e.g. `ReadTimeout after 120s waiting for the first token`);
  SSE `:` comment lines are skipped.

## Measured TTFB against a stub upstream (scripts/testing/test-local-chat-streaming.py)
The stub emits one chunk, sleeps 3.0 s, then emits the rest.

Fail-before (origin/main versions of both files, same test):
```
$ python3 <scratch>/before/scripts/testing/test-local-chat-streaming.py
AssertionError: first chunk must arrive before upstream finishes (ttfb=3.44s)
```
After (this change):
```
$ python3 scripts/testing/test-local-chat-streaming.py
TTFB=0.49s total=3.49s (upstream delay 3.0s)
ok local chat streaming (coordinator passthrough + REPL error detail)
```
Related existing test:
```
$ python3 scripts/testing/test-continue-coordinator-ingress.py
PASS: Continue authoritative coordinator ingress wiring is present
```
`config/ci-checks.json`: test registered in `tests-misc-i-m` (tests + paths).

## Deploy
Coordinator code change: restart is an owner act (see PR body).

## Objective

Make the hybrid coordinator stream chat completions through instead of buffering, and make the REPL name timeouts instead of printing an empty error.

## Workflow/Session IDs

Worktree `local-chat-streaming-20261203`, 2026-12-03. No harness run-start workflow ID was recorded for this slice.

## Delegation Decision

Bounded slice delegated by the orchestrator; independent review and landing go through `aq-land`.

## Commands Executed

The command blocks under 'Measured TTFB against a stub upstream' (`python3 scripts/testing/test-local-chat-streaming.py` here and against origin/main copies, `test-continue-coordinator-ingress.py`).

## Validation Evidence

'Measured TTFB': 3.44 s before versus 0.49 s after against a stub with a 3.0 s upstream gap.

## Rollback Plan

Revert the commit and restart the coordinator; chat returns to buffered responses.

## Residual Risk

The coordinator restart is an owner act, so the live behaviour is not attested yet. The `/v1/responses` handler stays buffered by design.

## Hint Feedback

None.
