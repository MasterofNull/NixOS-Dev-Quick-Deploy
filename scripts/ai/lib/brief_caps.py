#!/usr/bin/env python3
"""Slice-brief `checks:` and `caps:` parser, validator and per-run measurement.

Brief format (see .agent/skills/slice-authoring/SKILL.md section 9):

    checks:
      command: python3 scripts/testing/test-x.py
      end_state: exit 0 and the output ends with OK
    caps:
      tier: medium            # small | medium | large; sets the defaults below
      input_tokens: 12000     # optional override
      output_tokens: 4000     # optional override
      max_turns: 8
      stop_condition: stop and report to the orchestrator when any cap is hit

Legacy flat fields (check_command, token_budget, turn_cap) are accepted as aliases.

Configuration (no hardwired limits): the tier table comes from config/brief-caps-tiers.json
(override the path with AQ_BRIEF_TIERS_FILE; built-in defaults apply if unreadable); caps are
clamped to the lane context size when known (AQ_BRIEF_LANE_CTX, or AQ_BRIEF_LANE_MODEL naming a
model in config/model-coordinator.json); the checks FAIL date is overridable with
AQ_BRIEF_CHECKS_FAIL_FROM (ISO date, or "never").

Enforcement: validation only (WARN now, FAIL from CHECKS_FAIL_FROM). Token caps are enforced
by a delegate only where it has a hook (delegate-to-local passes output_tokens as max_tokens);
everywhere else they are recorded for measurement in <delegation-dir>/brief-caps.jsonl.

Pre-flight (zero model tokens): lint_brief() reports LB001-LB006 findings and lean_brief() is a
deterministic minimizer. LB001-LB003 are WARN until LINT_FAIL_FROM (AQ_BRIEF_LINT_FAIL_FROM overrides,
"never" disables), FAIL after; LB004-LB006 are always WARN. preflight prints findings once to stderr,
exits 2 on FAIL, else emits the lean brief on stdout (AQ_BRIEF_LEAN=0 emits the brief unchanged).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
from pathlib import Path
from typing import NamedTuple

# Built-in fallbacks; config/brief-caps-tiers.json (or AQ_BRIEF_TIERS_FILE) overrides them.
_BUILTIN_TIERS = {
    "small": {"input_tokens": 2000, "output_tokens": 500, "max_turns": 4},
    "medium": {"input_tokens": 12000, "output_tokens": 4000, "max_turns": 8},
    "large": {"input_tokens": 24000, "output_tokens": 8000, "max_turns": 12},
}
DEFAULT_TIER = "medium"
_BUILTIN_CLAMP = {"input_fraction": 0.5, "output_fraction": 0.25}
_REPO = Path(__file__).resolve().parents[3]
TIERS_FILE = _REPO / "config" / "brief-caps-tiers.json"
COORDINATOR_FILE = _REPO / "config" / "model-coordinator.json"
# Policy default (missing `checks` is WARN before, FAIL on/after); AQ_BRIEF_CHECKS_FAIL_FROM overrides.
_DEFAULT_CHECKS_FAIL_FROM = _dt.date(2026, 12, 2)
CHECKS_FAIL_FROM = _DEFAULT_CHECKS_FAIL_FROM
DEFAULT_STOP = "stop and report to the orchestrator when any cap is hit"
LOG = "brief-caps.jsonl"
# Lint findings LB001-LB003 are WARN before this date (14 days after introduction), FAIL on/after.
_DEFAULT_LINT_FAIL_FROM = _dt.date(2026, 12, 31)
_BUILTIN_LINT = {"max_tokens": {"local": 4000, "sonnet": 8000, "codex": 8000, "gemini": 8000, "default": 8000},
                 "raw_dump_lines": 40}

def _read_json(path: Path) -> dict:
    try:
        v = json.loads(path.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def load_config() -> dict:
    """Tier table, default tier and lane clamp fractions; invalid entries fall back to built-ins."""
    raw = _read_json(Path(os.environ.get("AQ_BRIEF_TIERS_FILE") or TIERS_FILE))
    tiers: dict = {}
    for name, vals in (raw.get("tiers") or {}).items():
        try:
            tiers[str(name).lower()] = {k: int(vals[k]) for k in ("input_tokens", "output_tokens", "max_turns")
                                        if int(vals[k]) > 0}
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if len(tiers[str(name).lower()]) != 3:
            del tiers[str(name).lower()]
    if not tiers:
        tiers = {k: dict(v) for k, v in _BUILTIN_TIERS.items()}
    clamp = dict(_BUILTIN_CLAMP)
    for k, v in (raw.get("lane_clamp") or {}).items():
        try:
            if k in clamp and 0 < float(v) <= 1:
                clamp[k] = float(v)
        except (TypeError, ValueError):
            pass
    default = str(raw.get("default_tier") or "").lower()
    if default not in tiers:
        default = DEFAULT_TIER if DEFAULT_TIER in tiers else sorted(tiers)[0]
    return {"tiers": tiers, "default_tier": default, "lane_clamp": clamp}


def lane_context() -> int | None:
    """Lane context size in tokens, or None when unknown (then caps are not clamped)."""
    env = os.environ.get("AQ_BRIEF_LANE_CTX", "").strip()
    if env:
        try:
            n = int(env.replace("_", ""))
            return n if n > 0 else None
        except ValueError:
            return None
    model = os.environ.get("AQ_BRIEF_LANE_MODEL", "").strip()
    if model:
        n = ((_read_json(COORDINATOR_FILE).get("models") or {}).get(model) or {}).get("max_context_tokens")
        return n if isinstance(n, int) and n > 0 else None
    return None


def checks_fail_from() -> _dt.date | None:
    """Date from which missing `checks` is an error; None means never. Env wins over the default."""
    env = os.environ.get("AQ_BRIEF_CHECKS_FAIL_FROM", "").strip()
    if not env:
        return CHECKS_FAIL_FROM
    if env.lower() in ("never", "off", "none"):
        return None
    try:
        return _dt.date.fromisoformat(env)
    except ValueError:
        return CHECKS_FAIL_FROM


_KV = re.compile(r"^(\s*)(?:-\s+)?([A-Za-z_][\w-]*):\s*(.*?)\s*$")
_BRIEF_MARKER_KEYS = frozenset({
    "slice_objective",
    "checks",
    "caps",
    "check_command",
    "token_budget",
    "turn_cap",
})


def is_slice_brief(text: str) -> bool:
    """True when text declares a top-level slice-brief header/block outside fenced or chunk blocks."""
    in_fence = False
    in_chunk = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "--- CHUNK ---":
            in_chunk = True
            continue
        if stripped == "--- END CHUNK ---":
            in_chunk = False
            continue
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_chunk or in_fence or not stripped or line.lstrip().startswith("#"):
            continue
        m = _KV.match(line)
        if m and len(m.group(1)) == 0 and m.group(2) in _BRIEF_MARKER_KEYS:
            return True
    return False


def _scalar(v: str) -> str:
    v = re.sub(r"\s+#.*$", "", v).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def parse_brief(text: str) -> dict:
    """Return {'checks': {...}, 'caps': {...}} from top-level blocks plus legacy flat fields."""
    out: dict = {"checks": {}, "caps": {}}
    block: str | None = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _KV.match(line)
        if not m:
            continue
        indent, key, val = len(m.group(1)), m.group(2), _scalar(m.group(3))
        if indent == 0:
            block = key if key in out and not val else None
            if block:
                continue
            if key == "check_command" and val:
                out["checks"].setdefault("command", val)
            elif key == "token_budget" and val:
                out["caps"].setdefault("token_budget", val)
            elif key == "turn_cap" and val:
                out["caps"].setdefault("max_turns", val)
        elif block:
            out[block][key] = val
    return out


def resolve_caps(caps: dict, lane_ctx: int | None = None) -> dict:
    """Apply tier defaults; explicit values win. Raises ValueError on a bad tier or number.

    Tier-derived token caps are clamped to the lane context (lane_ctx, else lane_context());
    explicit brief values are the author's choice and are only flagged via `clamped_to_lane`
    when they exceed the lane budget, never silently changed.
    """
    cfg = load_config()
    tiers = cfg["tiers"]
    tier = (caps.get("tier") or cfg["default_tier"]).lower()
    if tier not in tiers:
        raise ValueError(f"unknown tier {tier!r}; use one of {sorted(tiers)}")
    res: dict = dict(tiers[tier])
    ctx = lane_ctx if lane_ctx is not None else lane_context()
    limits: dict = {}
    if ctx:
        limits = {"input_tokens": max(1, int(ctx * cfg["lane_clamp"]["input_fraction"])),
                  "output_tokens": max(1, int(ctx * cfg["lane_clamp"]["output_fraction"]))}
        for k, lim in limits.items():
            res[k] = min(res[k], lim)
    for k in ("input_tokens", "output_tokens", "max_turns"):
        if caps.get(k) not in (None, ""):
            try:
                n = int(str(caps[k]).replace("_", ""))
            except ValueError:
                raise ValueError(f"caps.{k} must be an integer, got {caps[k]!r}") from None
            if n <= 0:
                raise ValueError(f"caps.{k} must be positive")
            res[k] = n
    if caps.get("token_budget") and "input_tokens" not in caps:
        # Legacy single budget: treat as the input cap; output stays at the tier default.
        try:
            n = int(str(caps["token_budget"]).replace("_", ""))
        except ValueError:
            raise ValueError(f"caps.token_budget must be an integer, got {caps['token_budget']!r}") from None
        if n <= 0:
            raise ValueError("caps.token_budget must be positive")
        res["input_tokens"] = n
    res["tier"] = tier
    if limits:
        res["lane_ctx"] = ctx
        res["over_lane_budget"] = sorted(k for k, lim in limits.items() if res[k] > lim)
    res["stop_condition"] = caps.get("stop_condition") or DEFAULT_STOP
    return res


def validate(text: str, today: _dt.date | None = None) -> dict:
    """Return {'errors': [...], 'warnings': [...], 'caps': resolved-or-None}."""
    today = today or _dt.date.today()
    b = parse_brief(text)
    errors: list[str] = []
    warnings: list[str] = []
    if not b["checks"].get("command"):
        msg = "missing required 'checks.command' (deterministic command plus checks.end_state)"
        fail_from = checks_fail_from()
        if fail_from is not None and today >= fail_from:
            errors.append(msg)
        elif fail_from is not None:
            warnings.append(msg + f"; becomes FAIL on {fail_from.isoformat()}")
        else:
            warnings.append(msg)
    elif not b["checks"].get("end_state"):
        warnings.append("checks.end_state not stated: say what a pass looks like")
    if not b["caps"]:
        warnings.append(f"no 'caps' block; tier defaults ({load_config()['default_tier']}) will be recorded")
    resolved = None
    try:
        resolved = resolve_caps(b["caps"])
    except ValueError as e:
        errors.append(str(e))
    return {"errors": errors, "warnings": warnings, "caps": resolved}


def measure(delegation_dir: Path, run_id: str, brief_text: str, *, lane: str = "local",
            turns: int | None = None, now: str | None = None) -> dict:
    """Append actual-vs-cap tokens/turns for one run to <delegation-dir>/brief-caps.jsonl.

    Actuals come from the registry row (dispatch folds .usage.json into it) and fall back to
    outputs/<run_id>.log.usage.json; elapsed time comes from the .timing.json receipt.
    """
    d = Path(delegation_dir)
    row: dict = {}
    try:
        for ln in (d / "registry.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("id") == run_id:
                row = r
    except OSError:
        pass
    out_file = Path(row.get("output_file") or d / "outputs" / f"{run_id}.log")
    side = _load(Path(str(out_file) + ".usage.json"))

    def _int_or_none(val: object) -> int | None:
        return val if isinstance(val, int) and not isinstance(val, bool) else None

    tin = _int_or_none(row.get("tokens_in"))
    if tin is None:
        tin = _int_or_none(side.get("tokens_in"))
    tout = _int_or_none(row.get("tokens_out"))
    if tout is None:
        tout = _int_or_none(side.get("tokens_out"))
    timing = _load(Path(str(out_file) + ".timing.json"))
    b = parse_brief(brief_text)
    try:
        caps = resolve_caps(b["caps"])
    except ValueError:
        caps = resolve_caps({})
    def within(actual, cap):
        return None if not isinstance(actual, int) else actual <= cap
    rec = {
        "schema": "aq.brief-caps.v1",
        "recorded_at": now or _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_id": run_id,
        "lane": lane,
        "tier": caps["tier"],
        "checks_declared": bool(b["checks"].get("command")),
        "caps": {k: caps[k] for k in ("input_tokens", "output_tokens", "max_turns")},
        "actual": {"input_tokens": tin if isinstance(tin, int) else None,
                   "output_tokens": tout if isinstance(tout, int) else None,
                   "turns": turns},
        "within_caps": {"input_tokens": within(tin, caps["input_tokens"]),
                        "output_tokens": within(tout, caps["output_tokens"]),
                        "turns": within(turns, caps["max_turns"])},
        "elapsed_seconds": timing.get("request_elapsed_seconds"),
    }
    d.mkdir(parents=True, exist_ok=True)
    fd = os.open(d / LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(rec, sort_keys=True) + "\n").encode())
    finally:
        os.close(fd)
    return rec


def _load(p: Path) -> dict:
    try:
        v = json.loads(p.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def summarize(records: list[dict]) -> dict:
    """Raw counts for the scoreboard: runs, unknown actuals, and over-cap runs per dimension."""
    s = {"runs": len(records), "no_checks_declared": 0,
         "over_cap": {"input_tokens": 0, "output_tokens": 0, "turns": 0},
         "unknown": {"input_tokens": 0, "output_tokens": 0, "turns": 0}}
    for r in records:
        if not r.get("checks_declared"):
            s["no_checks_declared"] += 1
        for k, v in (r.get("within_caps") or {}).items():
            if k in s["over_cap"]:
                if v is None:
                    s["unknown"][k] += 1
                elif v is False:
                    s["over_cap"][k] += 1
    return s


# ── Pre-flight lint + lean prompter (pure stdlib, zero model tokens) ──────────

class LintFinding(NamedTuple):
    rule: str
    severity: str  # "WARN" | "FAIL"
    line: int      # 1-based; 0 when the finding is about the whole brief
    message: str


_FAIL_RULES = frozenset({"LB001", "LB002", "LB003"})
_FENCE = re.compile(r"^\s*(```|~~~)")
_LEAK = re.compile(r"^\s*(?:Human:|Assistant:|<system-reminder>|<function_results>|\[Tool result"
                   r"|This session is being continued from a previous conversation"
                   r"|Summary of the conversation)", re.I)
_FIELDS = {
    "objective": r"objective|goal|task|purpose|slice",
    "files/paths": r"files?|paths?|scope|targets?",
    "acceptance": r"acceptance|checks?|done when|success|end[_ ]state|validat\w*|tests?|verify",
    "constraints": r"constraints?|caps|rules|limits|out of scope|must not|do not",
}
_LOGLINE = re.compile(r"^\s*(?:\[?\d{4}-\d\d-\d\d[T ]\d\d:\d\d|\d\d:\d\d:\d\d|\[?(?:ERROR|WARN(?:ING)?|INFO|DEBUG)\b"
                      r"|\w{3} +\d+ \d\d:\d\d:\d\d)")
_ABSPATH = re.compile(r"(?<![\w:/.~$@-])(/(?:[\w.@+-]+/)+[\w.@+-]*)")


def est_tokens(text: str) -> int:
    return (len(text) + 3) // 4


def lint_fail_from() -> _dt.date | None:
    env = os.environ.get("AQ_BRIEF_LINT_FAIL_FROM", "").strip()
    if not env:
        return _DEFAULT_LINT_FAIL_FROM
    if env.lower() in ("never", "off", "none"):
        return None
    try:
        return _dt.date.fromisoformat(env)
    except ValueError:
        return _DEFAULT_LINT_FAIL_FROM


def _lint_config() -> dict:
    raw = (_read_json(Path(os.environ.get("AQ_BRIEF_TIERS_FILE") or TIERS_FILE)).get("lint") or {})
    caps = dict(_BUILTIN_LINT["max_tokens"])
    for k, v in (raw.get("max_tokens") or {}).items():
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            caps[str(k).lower()] = v
    n = raw.get("raw_dump_lines")
    n = n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else _BUILTIN_LINT["raw_dump_lines"]
    return {"max_tokens": caps, "raw_dump_lines": n}


def _fence_map(lines: list) -> list:
    """True for every line inside (or delimiting) a fenced block."""
    out, marker = [], None
    for ln in lines:
        m = _FENCE.match(ln)
        if marker is None:
            if m:
                marker = m.group(1)
                out.append(True)
            else:
                out.append(False)
        else:
            out.append(True)
            if m and m.group(1) == marker:
                marker = None
    return out


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def _has_field(lines: list, pat: str) -> bool:
    rx = re.compile(r"\b(?:" + pat + r")\b", re.I)
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        label = None
        if s.startswith("#"):
            label = s.lstrip("#")
        else:
            m = re.match(r"^[>*_\-\s]*([^:\n]{1,60}):", s)
            if m:
                label = m.group(1)
        if label is not None and rx.search(label):
            return True
    return False


def lint_brief(text: str, tier: str = "default", today: _dt.date | None = None) -> list:
    """Deterministic pre-flight findings for an outgoing brief. LB001-LB003 are WARN before
    lint_fail_from() and FAIL from it; the rest are always WARN."""
    today = today or _dt.date.today()
    cfg = _lint_config()
    lines = text.splitlines()
    fenced = _fence_map(lines)
    found: list = []

    cap = cfg["max_tokens"].get(str(tier).lower(), cfg["max_tokens"].get("default", 8000))
    est = est_tokens(text)
    if est > cap:
        found.append(LintFinding("LB001", "FAIL", 0,
                                 f"brief is ~{est} tokens (chars/4), above the {tier} cap of {cap}; "
                                 "pass file paths instead of pasted content"))
    for i, ln in enumerate(lines, 1):
        if _LEAK.match(ln):
            found.append(LintFinding("LB002", "FAIL", i,
                                     "transcript/history leakage; send the objective and paths, never conversation history"))
    if len(text) >= 400:
        for name, pat in _FIELDS.items():
            if not _has_field(lines, pat):
                found.append(LintFinding("LB003", "FAIL", 0, f"required field missing: {name} (heading or 'label:')"))

    covered: set = set()
    seen_para: dict = {}
    para: list = []

    def flush() -> None:
        if len(para) >= 2:
            key = _norm(" ".join(l for _, l in para))
            if len(key) >= 40:
                if key in seen_para:
                    found.append(LintFinding("LB004", "WARN", para[0][0],
                                             f"duplicate paragraph (first at line {seen_para[key]})"))
                    covered.update(n for n, _ in para)
                else:
                    seen_para[key] = para[0][0]
        para.clear()

    for i, ln in enumerate(lines, 1):
        if fenced[i - 1] or not ln.strip():
            flush()
        else:
            para.append((i, ln))
    flush()
    seen_line: dict = {}
    for i, ln in enumerate(lines, 1):
        if fenced[i - 1] or i in covered:
            continue
        key = _norm(ln)
        if len(key) < 20:
            continue
        if key in seen_line:
            found.append(LintFinding("LB004", "WARN", i, f"duplicate line (first at line {seen_line[key]})"))
        else:
            seen_line[key] = i

    n = cfg["raw_dump_lines"]
    i = 0
    while i < len(lines):
        if fenced[i] and _FENCE.match(lines[i]):
            j = i + 1
            while j < len(lines) and fenced[j] and not (_FENCE.match(lines[j]) and j > i):
                j += 1
            body = j - i - 1
            if body > n:
                found.append(LintFinding("LB005", "WARN", i + 1,
                                         f"fenced block of {body} lines (limit {n}); pass a path instead of pasting it"))
            i = j + 1
            continue
        if not fenced[i] and _LOGLINE.match(lines[i]):
            j = i
            while j < len(lines) and not fenced[j] and _LOGLINE.match(lines[j]):
                j += 1
            if j - i > n:
                found.append(LintFinding("LB005", "WARN", i + 1,
                                         f"log paste of {j - i} lines (limit {n}); pass a path instead of pasting it"))
            i = j
            continue
        i += 1

    seen_path: set = set()
    for i, ln in enumerate(lines, 1):
        if fenced[i - 1]:
            continue
        for m in _ABSPATH.finditer(ln):
            p = m.group(1).rstrip(".,;:)")
            if p in seen_path or p.count("/") < 2:
                continue
            seen_path.add(p)
            if not os.path.exists(p):
                found.append(LintFinding("LB006", "WARN", i, f"absolute path does not exist: {p}"))

    fail_from = lint_fail_from()
    out = []
    for f in found:
        g = f
        if f.rule in _FAIL_RULES and not (fail_from is not None and today >= fail_from):
            msg = f.message + (f"; becomes FAIL on {fail_from.isoformat()}" if fail_from else "")
            g = f._replace(severity="WARN", message=msg)
        elif f.rule not in _FAIL_RULES:
            g = f._replace(severity="WARN")
        out.append(g)
    return sorted(out, key=lambda f: (f.line, f.rule))


_HRULE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_EMPH_ONLY = re.compile(r"^\s*(?:\*{2,}|_{2,}|\*\s*\*|~{2,})\s*$")


def _lean_once(text: str) -> str:
    lines = text.splitlines()
    fenced = _fence_map(lines)
    seen: set = set()
    kept: list = []
    for raw, fz in zip(lines, fenced, strict=True):
        if fz:
            kept.append((raw, True))
            continue
        ln = raw.rstrip()
        if _HRULE.match(ln) or _EMPH_ONLY.match(ln):
            continue
        key = _norm(ln)
        if len(key) >= 12 and not ln.startswith(("    ", "\t")):
            if key in seen:
                continue
            seen.add(key)
        kept.append((ln, False))
    out: list = []
    para: list = []
    seen_para: set = set()

    def flush() -> None:
        if para:
            key = _norm(" ".join(para))
            if len(para) < 2 or key not in seen_para:
                out.extend(para)
                seen_para.add(key)
            para.clear()

    blank_pending = False
    for ln, fz in kept:
        if fz:
            flush()
            if blank_pending and out:
                out.append("")
            blank_pending = False
            out.append(ln)
        elif not ln.strip():
            if para or out:
                flush_had = bool(para)
                flush()
                blank_pending = blank_pending or flush_had or bool(out)
        else:
            if blank_pending and not para and out and out[-1] != "":
                out.append("")
            blank_pending = False
            para.append(ln)
    flush()
    while out and not out[-1].strip():
        out.pop()
    while out and not out[0].strip():
        out.pop(0)
    return "\n".join(out) + ("\n" if out else "")


def lean_brief(text: str) -> str:
    """Lossless-in-meaning minimizer: trailing whitespace, blank runs, exact duplicate lines and
    paragraphs, horizontal rules and emphasis-only lines. Fenced blocks are copied verbatim."""
    prev = None
    cur = text
    for _ in range(8):
        if cur == prev:
            break
        prev, cur = cur, _lean_once(cur)
    return cur


def preflight(text: str, tier: str = "default", stream=None) -> tuple:
    """(exit_code, outgoing_text). Findings go to stream (stderr) once; exit 2 on FAIL."""
    stream = stream or sys.stderr
    findings = lint_brief(text, tier)
    for f in findings:
        print(f"{f.severity}: {f.rule} line {f.line}: {f.message}", file=stream)
    if any(f.severity == "FAIL" for f in findings):
        return 2, text
    if os.environ.get("AQ_BRIEF_LEAN", "1") == "0":
        return 0, text
    lean = lean_brief(text)
    saved = est_tokens(text) - est_tokens(lean)
    if saved > 0:
        print(f"lean: ~{est_tokens(text)} -> ~{est_tokens(lean)} tokens (-{saved})", file=stream)
    return 0, lean


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="WARN/FAIL on a brief file (exit 1 on errors)")
    v.add_argument("file")
    ib = sub.add_parser("is-brief", help="exit 0 if file looks like a slice brief, 1 otherwise")
    ib.add_argument("file")
    o = sub.add_parser("output-tokens", help="print the resolved output_tokens cap")
    o.add_argument("file")
    m = sub.add_parser("measure", help="append actual-vs-cap for one run")
    m.add_argument("file")
    m.add_argument("--run-id", required=True)
    m.add_argument("--delegation-dir", required=True)
    m.add_argument("--lane", default="local")
    m.add_argument("--turns", type=int)
    for name, hlp in (("lint", "zero-token brief lint (exit 0 clean, 1 WARN only, 2 FAIL)"),
                      ("lean", "print the lean brief; token estimates before/after"),
                      ("preflight", "lint to stderr (exit 2 on FAIL), else print the outgoing brief")):
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument("file")
        sp.add_argument("--tier", default="default", help="lane tier for the LB001 size cap")
        sp.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    text = Path(a.file).read_text(encoding="utf-8")
    if a.cmd == "lint":
        fs = lint_brief(text, a.tier)
        if a.json:
            print(json.dumps({"tokens": est_tokens(text), "findings": [f._asdict() for f in fs]}, sort_keys=True))
        else:
            for f in fs:
                print(f"{f.severity}: {f.rule} line {f.line}: {f.message}")
        return 2 if any(f.severity == "FAIL" for f in fs) else (1 if fs else 0)
    if a.cmd == "lean":
        lean = lean_brief(text)
        b, af = est_tokens(text), est_tokens(lean)
        if a.json:
            print(json.dumps({"before_tokens": b, "after_tokens": af, "text": lean}, sort_keys=True))
        else:
            sys.stdout.write(lean)
            print(f"tokens: {b} -> {af}", file=sys.stderr)
        return 0
    if a.cmd == "preflight":
        rc, out = preflight(text, a.tier)
        if rc == 0:
            sys.stdout.write(out)
        return rc
    if a.cmd == "is-brief":
        return 0 if is_slice_brief(text) else 1
    if a.cmd == "validate":
        r = validate(text)
        for w in r["warnings"]:
            print(f"WARN: {w}")
        for e in r["errors"]:
            print(f"FAIL: {e}")
        if r["caps"]:
            print("caps: " + json.dumps(r["caps"], sort_keys=True))
        return 1 if r["errors"] else 0
    if a.cmd == "output-tokens":
        try:
            print(resolve_caps(parse_brief(text)["caps"])["output_tokens"])
        except ValueError:
            return 1
        return 0
    print(json.dumps(measure(Path(a.delegation_dir), a.run_id, text, lane=a.lane, turns=a.turns),
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
