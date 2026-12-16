p='.agent/skills/testing-patterns/SKILL.md'
s=open(p).read()
def sect(s,start,end,new):
    i=s.index(start); j=s.index(end)
    return s[:i]+new+s[j:]
s=s.replace('description: "Testing Patterns Skill"','description: "How to write and run harness_qa checks (scripts/testing/harness_qa): http_get tuple contract, timeouts, mock-vs-live boundaries, phase registration, dashboard/coordinator check patterns, QA authoring rules. Use when adding or debugging an aq-qa check."')
s=s.replace('# Testing Patterns Skill\n','# Testing Patterns Skill\n\nLayout: entry `scripts/testing/harness_qa/main.py` (invoked by `scripts/ai/aq-qa`), helpers in `core/helpers.py`, result builders in `core/result.py`, phases in `phases/phaseN.py` registered in `phases/__init__.py`. Dashboard backend entry is `dashboard/backend/api/main.py` with routers in `dashboard/backend/api/routes/`.\n',1)
s=s.replace('''This bites every new check author. Always unpack immediately.''','''`http_get(url, timeout=5, headers=None)` (core/helpers.py) returns `(-1, "")` on connection error or timeout, so test `status == -1` (service down) separately from non-200 HTTP codes. Related helpers: `http_json` (parsed JSON or None) and `http_post_json(url, payload, headers=None, timeout=10)` returning `(status, parsed_json)`.

This bites every new check author. Always unpack immediately.''')
s=sect(s,'## 3. QA Phase Registration Contract','## 4. Mock vs Live','''## 3. QA Phase Registration Contract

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

''')
old='''status, body = http_post(f"{COORD}/query", payload, headers=headers)
    if status != 200:
        return False, f"coordinator /query returned {status}"
    data = json.loads(body)
    if "results" not in data:'''
assert old in s
s=s.replace(old,'''status, data = http_post_json(f"{COORD}/query", payload, headers=headers)  # (int, parsed JSON or None)
    if status != 200 or not isinstance(data, dict):
        return False, f"coordinator /query returned {status}"
    if "results" not in data:''')
s=sect(s,'## 7. xfail / Known Failures','## 9. Service Restart','''## 7. Known Failures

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

''')
s=sect(s,'## 9. Service Restart','## 10. Adding','''## 9. Service Restart Between Test Runs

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

''')
s=s.replace('2. Verify router is included in `dashboard/backend/api/app.py` (it is — shared router)','2. Verify the router module is imported and included in `dashboard/backend/api/main.py` (`app.include_router(... prefix="/api/...")`; the `aistack` router is already included)')
s=s.replace('4. Restart service: `systemctl restart command-center-dashboard-api`','4. Restart service (owner act): `sudo systemctl restart command-center-dashboard-api.service`')
open(p,'w').write(s)
