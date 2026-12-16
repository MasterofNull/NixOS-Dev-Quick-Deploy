---
name: testing-patterns
description: "How to write and run harness_qa checks (scripts/testing/harness_qa): http_get tuple contract, timeouts, mock-vs-live boundaries, phase registration, dashboard/coordinator check patterns, QA authoring rules. Use when adding or debugging an aq-qa check."
---

# Testing Patterns Skill

Layout: entry `scripts/testing/harness_qa/main.py` (invoked by `scripts/ai/aq-qa`), helpers in `core/helpers.py`, result builders in `core/result.py`, phases in `phases/phaseN.py` registered in `phases/__init__.py`. Dashboard backend entry is `dashboard/backend/api/main.py` with routers in `dashboard/backend/api/routes/`.
## Tags
qa, testing, harness_qa, http_get, check, phase, smoke, unit, mock, qdrant, coordinator, timeout
## When to Use
Writing a new QA check; understanding why a check is failing; adding a new phase to harness_qa;
deciding whether to mock or call live services; debugging 3-second timeout failures; understanding
the `http_get()` return type.

---

## 1. http_get() Returns a Tuple — Not a Dict

```python
# CORRECT — http_get returns (status_code: int, body: str):
status, body = http_get(f"{BASE}/api/health")
if status != 200:
    return False, f"health returned {status}"
data = json.loads(body)

# WRONG — will raise TypeError: cannot unpack non-sequence:
response = http_get(f"{BASE}/api/health")
if response["status"] != 200:    # AttributeError: 'tuple' has no attribute...
```

`http_get(url, timeout=5, headers=None)` (core/helpers.py) returns `(-1, "")` on connection error or timeout, so test `status == -1` (service down) separately from non-200 HTTP codes. Related helpers: `http_json` (parsed JSON or None) and `http_post_json(url, payload, headers=None, timeout=10)` returning `(status, parsed_json)`.

This bites every new check author. Always unpack immediately.

---

## 2. Timeout: 3s (curl bash) vs 5s (Python http_get)

The bash smoke tests use `curl --max-time 3`. The Python `http_get()` uses a 5-second timeout.

**Symptom**: check passes in Python harness but fails in bash health-spider or vice versa.
**Cause**: slow endpoints (coordinator with large RAG result, local model warm-up) hit the 3s
curl limit but not the 5s Python limit.

When writing a new check for an endpoint known to be slow:
```python
# Use explicit timeout for slow endpoints:
status, body = http_get(url, timeout=15)
```

For bash smoke tests, use `--max-time 10` for coordinator/llama endpoints.

---

## 3. QA Phase Registration Contract

A phase is a module `scripts/testing/harness_qa/phases/phaseN.py` exposing `run(ctx: RunContext) -> list[CheckResult]`. Each check is a function taking `ctx` and returning `list[CheckResult]` built with the helpers in `core/result.py`:

```python
from ..core.context import RunContext
from ..core.helpers import http_get
from ..core.result import CheckResult, passed, failed, skipped

def _check_my_endpoint(ctx: RunContext) -> list[CheckResult]:
    status, body = http_get(f"{BASE}/api/aistack/new-endpoint")
    if status != 200:
        return [failed(2, "0.99.1", "new endpoint answers", f"status {status}")]
    return [passed(2, "0.99.1", "new endpoint answers")]
```

Signatures: `passed(layer, id, description, phase="0")`, `failed(layer, id, description, reason="", phase="0")`, `skipped(layer, id, description, reason="", phase="0")`. `layer` is the dependency layer (1 = infra, higher = depends on lower; used by `--layer N` and `--causality`).

Registration:
- Phase 0: add the function to `_plan(ctx)` in `phases/phase0.py` (`plan.append(_check_my_endpoint)`); `run()` executes the plan under per-check and whole-phase deadlines.
- New phase: create `phases/phaseN.py` with `run(ctx)`, then import it and add `"N": phaseN.run` in `_load_phases()` and the id in `ALL_PHASES` in `phases/__init__.py`.
- Phases not yet migrated (e.g. `phase8.py`) are stubs that call `scripts/ai/_aq-qa-bash <phase> --json`; for those the bash `check_phase_NN()` function is the real implementation.

Number checks sequentially within a phase (`0.99.1`, `0.99.2`). Check IDs are permanent: once committed, do not renumber.

---

## 4. Mock vs Live Service Boundaries

| Service | Mock for unit tests | Live for QA |
|---------|---------------------|-------------|
| Qdrant / AIDB | YES — use in-memory dict fixture | NO — QA must verify real collection |
| Coordinator (:8003) | YES for unit; NO for integration | YES — QA runs full stack |
| llama.cpp (:8080) | YES for unit | NO — QA verifies model is responsive |
| Dashboard API (:8889) | Never mock in QA | Always hit live |
| Redis | OK to mock for unit | Live for QA |

Rule: **harness_qa checks are always integration tests**. They hit live services.
Unit test mocks live in `tests/` (if they exist). Don't mix contexts.

---

## 5. Dashboard API Check Pattern

```python
BASE = os.environ.get("DASHBOARD_URL", "http://127.0.0.1:8889")

def check_dashboard_endpoint() -> tuple[bool, str]:
    status, body = http_get(f"{BASE}/api/aistack/my-route")
    if status == 404:
        return False, "route not registered — did you add router.include_router()?"
    if status == 500:
        return False, f"server error: {body[:200]}"
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return False, f"non-JSON response: {body[:100]}"
    # Validate shape:
    if "expected_key" not in data:
        return False, f"missing expected_key in response: {data.keys()}"
    return True, f"ok — value={data['expected_key']}"
```

Always check 404 explicitly — it means the route was never wired, not a runtime error.

---

## 6. Coordinator Check Pattern

Coordinator checks must handle the auth header for non-loopback test runners:

```python
COORD = os.environ.get("COORD_URL", "http://127.0.0.1:8003")
COORD_KEY = os.environ.get("COORD_API_KEY", "")

def check_coordinator_query() -> tuple[bool, str]:
    payload = {"query": "test pattern", "n_results": 1}
    headers = {"X-API-Key": COORD_KEY} if COORD_KEY else {}
    status, data = http_post_json(f"{COORD}/query", payload, headers=headers)  # (int, parsed JSON or None)
    if status != 200 or not isinstance(data, dict):
        return False, f"coordinator /query returned {status}"
    if "results" not in data:
        return False, f"missing results key: {list(data.keys())}"
    return True, f"ok — {len(data['results'])} results"
```

From 127.0.0.1 (loopback), coordinator doesn't require API key for paths in LOOPBACK_AGENT_PREFIXES.
`/query` IS in that list. `X-API-Key` is optional for loopback.

---

## 7. Known Failures

There is no `[xfail]` mechanism in harness_qa (no such marker is parsed anywhere). For a check that cannot run in some environments, return `skipped(layer, id, description, reason)` so it is excluded from the pass/fail tally with a visible reason; do not delete a failing check. Log a check that is genuinely broken in `.agent/memory/issues-backlog.md` (Rule 11) and resolve it within two phases.

---

## 8. Running Specific Phase Checks

```bash
aq-qa 0                      # phase 0 (a phase id: 0-10, 54-59, 68-73, rsi, or all)
aq-qa 0 --json               # machine-readable
aq-qa 0 --machine            # deterministic plain text for agents
aq-qa 0 --layer 2            # only layer-2 checks
aq-qa 0 --causality          # include dependency layers (L1..LN)
aq-qa 0 --sudo               # checks that need sudo (owner shell)
aq-qa 0 --remediate          # auto-diagnose failures with the local model
```
Flags come from `harness_qa/main.py`. There is no `runner.py` and no single-check-by-ID flag; run the phase and filter the JSON for the id (`aq-qa 0 --json | jq '.tests[] | select(.id|startswith("0.99"))'`).

---

## 9. Service Restart Between Test Runs

After editing dashboard backend Python files, restart is an owner act; give the owner the exact commands:
```bash
sudo systemctl restart command-center-dashboard-api.service
sleep 2   # cold start takes ~1-2 seconds
aq-qa 0   # now run checks (agent)
```

After NixOS module changes (AppArmor, service units, new packages), the owner runs in a terminal:
```bash
sudo nixos-rebuild switch --flake .#hyperd-ai-dev     # or: aq-deploy-current
```

Stale `.pyc` files can make edits appear to not take effect: list them with `fd -e pyc --newer dashboard/backend/api/routes/aistack.py . dashboard/backend`, archive them (Rule 12, do not delete), then have the owner restart the service.

---

## 10. Adding a New Dashboard Route (Full Checklist)

1. Add route handler in `dashboard/backend/api/routes/aistack.py`
2. Verify the router module is imported and included in `dashboard/backend/api/main.py` (`app.include_router(... prefix="/api/...")`; the `aistack` router is already included)
3. Add a QA check in the current phase file
4. Restart service (owner act): `sudo systemctl restart command-center-dashboard-api.service`
5. Verify: `curl -s http://127.0.0.1:8889/api/aistack/new-route | jq .`
6. Run QA: `aq-qa 0`
7. If AppArmor is in enforce mode — check `journalctl -u apparmor.service` for denials
