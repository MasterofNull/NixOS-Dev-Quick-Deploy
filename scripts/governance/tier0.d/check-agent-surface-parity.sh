#!/usr/bin/env bash
# Tier0 / CI check: every agent lane (claude, codex, gemini, opencode) gets the same MCP servers,
# skills, instruction auto-load, hooks and dispatch modes. Local Qwen is the ONLY declared
# exception (canon/canon.yaml `lanes:` -> exception: reduced-grounding).
#
# Repo-checkable conditions FAIL (exit 1). Host-only conditions (files under $HOME) WARN and are
# skipped when the host files are absent (CI). Env overrides, used by the tests:
#   AGENT_SURFACE_ROOT  repo root (default: git toplevel)
#   AGENT_SURFACE_HOME  home dir for host checks (default: $HOME); AGENT_SURFACE_SKIP_HOST=1 skips them
set -uo pipefail

ROOT="${AGENT_SURFACE_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}"
HOME_DIR="${AGENT_SURFACE_HOME:-${HOME:-}}"
export ROOT HOME_DIR

exec python3 -I - "$ROOT" <<'PY'
import json
import os
import re
import sys
import tomllib
from pathlib import Path

import yaml

ROOT = Path(sys.argv[1])
HOME = Path(os.environ.get("HOME_DIR") or "/nonexistent")
SKIP_HOST = os.environ.get("AGENT_SURFACE_SKIP_HOST") == "1"
TAG = "[tier0.d/check-agent-surface-parity]"
LANES_KNOWN = {"claude", "codex", "gemini", "opencode"}
fails = 0
warns = 0


def ok(msg):
    print(f"{TAG} PASS: {msg}")


def fail(msg):
    global fails
    fails += 1
    print(f"{TAG} FAIL: {msg}")


def warn(msg):
    global warns
    warns += 1
    print(f"{TAG} WARN: {msg}")


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        fail(f"{path}: unreadable JSON ({exc})")
        return None


def norm(value):
    """Make repo-absolute paths comparable: any checkout path -> {repo}."""
    if isinstance(value, str):
        value = value.replace(str(ROOT), "{repo}")
        return re.sub(r"/home/[^/]+/Documents/NixOS-Dev-Quick-Deploy", "{repo}", value)
    return value


# ---------------------------------------------------------------- 1. MCP catalog vs tracked configs
catalog = load_json(ROOT / "config/agent-mcp-catalog.json")
servers = (catalog or {}).get("servers", {})
if catalog is not None:
    bad = False
    for name, spec in servers.items():
        lanes = set(spec.get("lanes", []))
        if not lanes or not lanes <= LANES_KNOWN:
            fail(f"catalog server {name}: lanes must be a non-empty subset of {sorted(LANES_KNOWN)}")
            bad = True
        if lanes != LANES_KNOWN and not spec.get("exception"):
            fail(f"catalog server {name}: not in every lane ({sorted(LANES_KNOWN - lanes)} missing) and has no `exception` note")
            bad = True
        if "command" not in spec and "url" not in spec:
            fail(f"catalog server {name}: needs command or url")
            bad = True
        for key in ("env", "nix_env"):
            blob = json.dumps(spec.get(key, ""))
            if re.search(r"(?i)(token|secret|password|api[_-]?key)\"\s*:\s*\"(?!/run/secrets)[^\"]{6,}", blob):
                fail(f"catalog server {name}: {key} looks like it carries a secret value")
                bad = True
    if not bad:
        ok(f"catalog structure ({len(servers)} servers; all-lane or documented exception)")

    def compare(lane, rel):
        doc = load_json(ROOT / rel)
        if doc is None:
            return
        tracked = doc.get("mcpServers", {})
        want = {n: s for n, s in servers.items() if lane in s.get("lanes", []) and "url" not in s}
        problems = []
        for name, spec in want.items():
            got = tracked.get(name)
            if got is None:
                problems.append(f"{name} missing")
                continue
            if norm(got.get("command")) != norm(spec["command"]) or [norm(a) for a in got.get("args", [])] != [norm(a) for a in spec["args"]]:
                problems.append(f"{name} command/args differ from catalog")
            for k, v in spec.get("env", {}).items():
                if (got.get("env") or {}).get(k) != v:
                    problems.append(f"{name} env {k} differs from catalog")
        for name in tracked:
            if name not in want:
                problems.append(f"{name} not in catalog for lane {lane}")
        if problems:
            fail(f"{rel} drifts from config/agent-mcp-catalog.json: " + "; ".join(problems))
        else:
            ok(f"{rel} matches the catalog ({len(want)} servers, lane {lane})")

    compare("claude", ".mcp.json")
    compare("gemini", ".gemini/settings.json")

# ---------------------------------------------------------------- 2. skills
skills_dir = ROOT / ".agent/skills"
if skills_dir.is_dir():
    bad = []
    count = 0
    draft_bad = []

    def check_skill(md, label, sink=None):
        text = md.read_text(encoding="utf-8", errors="replace")
        m = re.match(r"---\s*\n(.*?)\n---", text, re.S)
        fm = {}
        if m:
            try:
                fm = yaml.safe_load(m.group(1)) or {}
            except yaml.YAMLError:
                fm = {}
        if not isinstance(fm, dict) or not str(fm.get("name", "")).strip() or not str(fm.get("description", "")).strip():
            (bad if sink is None else sink).append(f"{label}: SKILL.md frontmatter lacks name/description")

    for d in sorted(p for p in skills_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        count += 1
        md = d / "SKILL.md"
        if md.is_file():
            check_skill(md, d.name)
            continue
        # A container dir (e.g. auto-generated/) is valid when it holds skill dirs.
        nested = sorted(c / "SKILL.md" for c in d.iterdir() if c.is_dir() and (c / "SKILL.md").is_file())
        if not nested:
            bad.append(f"{d.name}: no SKILL.md")
        for n in nested:
            check_skill(n, f"{d.name}/{n.parent.name}", draft_bad)  # container = unreviewed drafts: WARN only
    if draft_bad:
        warn(f"{len(draft_bad)} draft skill stub(s) in a container dir lack name/description (e.g. {draft_bad[0]})")
    if bad:
        fail("SSOT skills invalid: " + "; ".join(bad))
    else:
        ok(f"all {count} SSOT skill dirs have SKILL.md with name + description")
else:
    fail(".agent/skills missing")

# ---------------------------------------------------------------- 3. lanes (canon/canon.yaml)
try:
    canon = yaml.safe_load((ROOT / "canon/canon.yaml").read_text(encoding="utf-8")) or {}
except (OSError, yaml.YAMLError) as exc:
    canon = {}
    fail(f"canon/canon.yaml unreadable ({exc})")
lanes = canon.get("lanes") or {}
if not lanes:
    fail("canon/canon.yaml has no `lanes:` declaration")
else:
    exceptions = {n: s.get("exception") for n, s in lanes.items() if s.get("exception")}
    if set(exceptions) != {"local"} or exceptions.get("local") != "reduced-grounding":
        fail(f"only lane `local` may carry exception: reduced-grounding; found {exceptions}")
    else:
        ok("local is the only lane with an exception (reduced-grounding)")
    missing_lanes = (LANES_KNOWN | {"local"}) - set(lanes)
    if missing_lanes:
        fail(f"lanes not declared: {sorted(missing_lanes)}")
    for name, spec in lanes.items():
        inst = ROOT / str(spec.get("instruction", ""))
        if not spec.get("instruction") or not inst.exists():
            fail(f"lane {name}: auto-load instruction path {spec.get('instruction')!r} missing at repo root")
            continue
        if spec.get("exception"):
            ok(f"lane {name}: instruction {spec['instruction']} present (declared exception: {spec['exception']})")
            continue
        body = inst.read_text(encoding="utf-8", errors="replace")
        if "canon:begin" not in body:
            fail(f"lane {name}: {spec['instruction']} lacks canon blocks")
        else:
            ok(f"lane {name}: auto-load instruction {spec['instruction']} present with canon blocks")
        for hook in spec.get("hooks", []):
            src = spec.get("hook_source")
            if not src or not (ROOT / src).is_file():
                warn(f"lane {name}: hook {hook} has no repo-declared hook source ({spec.get('hooks_gap') or src})")
            elif hook not in (ROOT / src).read_text(encoding="utf-8", errors="replace"):
                fail(f"lane {name}: hook {hook} not declared in {src}")
            else:
                ok(f"lane {name}: hook {hook} declared in {src}")
        if not spec.get("hooks") and spec.get("hooks_gap"):
            warn(f"lane {name}: {spec['hooks_gap']}")

# ---------------------------------------------------------------- 4. dispatch modes
cr = ROOT / "scripts/ai/aq-collab-round"
if cr.is_file():
    text = cr.read_text(encoding="utf-8", errors="replace")
    # A dispatch list that names a reviewer role and edit mode is a reviewer with write access.
    rev_edit = [m for m in re.finditer(r"\[[^\]]*?\"--role\"[^\]]*?\"review\w*\"[^\]]*?\]", text, re.S) if re.search(r"\"--mode\"\s*,\s*\"edit\"", m.group(0))]
    rev_edit += [m for m in re.finditer(r"\[[^\]]*?delegate-to-(?:codex|claude|gemini|local)[^\]]*?\]", text, re.S)
                 if re.search(r"\"--mode\"\s*,\s*\"edit\"", m.group(0)) and re.search(r"review", m.group(0))]
    if rev_edit:
        fail(f"{cr.relative_to(ROOT)} dispatches a reviewer with --mode edit")
    else:
        ok(f"{cr.name} gives no reviewer edit mode")
for wrapper in ("delegate-to-codex", "delegate-to-claude", "delegate-to-gemini", "delegate-to-local"):
    p = ROOT / "scripts/ai" / wrapper
    if p.is_file() and not re.search(r"review\w*[^\n]{0,80}edit|edit[^\n]{0,80}review", p.read_text(encoding="utf-8", errors="replace")):
        warn(f"scripts/ai/{wrapper}: no explicit reviewer-must-not-edit guard found (structural defense; dispatch sites are checked above)")
ad = ROOT / "scripts/ai/aq-delegate"
text = ad.read_text(encoding="utf-8", errors="replace") if ad.is_file() else ""
m = re.search(r"^\s*codex\)\s*\n(.*?)^\s*;;", text, re.S | re.M)
if not m:
    fail("scripts/ai/aq-delegate: Codex dispatch case not found")
else:
    subcommands = re.findall(r'^\s*"\$bin"[ \t]+(\S+)', m.group(1), re.M)
    if subcommands and all(command == "exec" for command in subcommands):
        ok("aq-delegate runs codex via `codex exec` only")
    else:
        fail("scripts/ai/aq-delegate: Codex dispatch must invoke `codex exec`")

# ---------------------------------------------------------------- 5. host-only (WARN)
def host_checks():
    if SKIP_HOST or not (HOME / ".codex").is_dir():
        print(f"{TAG} INFO: host checks skipped (no ~/.codex or AGENT_SURFACE_SKIP_HOST=1)")
        return
    ssot = (skills_dir).resolve()
    cl = HOME / ".claude/skills"
    if cl.is_symlink() and os.path.realpath(cl).endswith("/.agent/skills"):
        ok("~/.claude/skills -> SSOT")
    else:
        warn("~/.claude/skills is not a symlink to .agent/skills (run home-manager switch)")
    for dest in (HOME / ".codex/skills", HOME / ".agents/skills"):
        if not dest.is_dir():
            warn(f"{dest} missing (run home-manager switch)")
            continue
        dangling = [p.name for p in dest.iterdir() if p.is_symlink() and not p.exists() and str(os.readlink(p)).startswith(str(ssot))]
        unlinked = [d.name for d in skills_dir.iterdir() if d.is_dir() and not d.name.startswith(".") and not (dest / d.name).exists()]
        if dangling:
            warn(f"{dest}: dangling SSOT links {dangling}")
        if unlinked:
            warn(f"{dest}: SSOT skills not linked: {unlinked[:8]}{'...' if len(unlinked) > 8 else ''}")
        if not dangling and not unlinked:
            ok(f"{dest} links every SSOT skill, no dangling links")
    want = {lane: {n for n, s in servers.items() if lane in s.get("lanes", [])} for lane in LANES_KNOWN}

    def names(path, getter):
        try:
            return set(getter(path))
        except (OSError, ValueError, KeyError, tomllib.TOMLDecodeError):
            return None

    host = {
        "codex": names(HOME / ".codex/config.toml", lambda p: tomllib.loads(p.read_text(encoding="utf-8")).get("mcp_servers", {})),
        "gemini": names(HOME / ".gemini/settings.json", lambda p: json.loads(p.read_text(encoding="utf-8")).get("mcpServers", {})),
        "opencode": names(HOME / ".config/opencode/opencode.json", lambda p: json.loads(p.read_text(encoding="utf-8")).get("mcp", {})),
        "claude": names(HOME / ".claude.json", lambda p: json.loads(p.read_text(encoding="utf-8")).get("mcpServers", {})),
    }
    for lane, got in host.items():
        if got is None:
            warn(f"host MCP config for {lane} unreadable or absent")
        elif want[lane] - got:
            warn(f"host {lane} MCP missing catalog servers {sorted(want[lane] - got)} (run home-manager switch)")
        elif got - want[lane]:
            warn(f"host {lane} MCP has servers outside the catalog {sorted(got - want[lane])}")
        else:
            ok(f"host {lane} MCP set equals the catalog")
    for lane, rel, key in (("codex", ".codex/hooks.json", "PreToolUse"), ("gemini", ".gemini/settings.json", "BeforeTool")):
        try:
            blob = json.dumps(json.loads((HOME / rel).read_text(encoding="utf-8")).get("hooks", {}).get(key, []))
        except (OSError, ValueError):
            warn(f"host {lane} hook config {rel} unreadable")
            continue
        if "aq-bash-tool-policy-hook" in blob:
            ok(f"host {lane} registers aq-bash-tool-policy-hook")
        else:
            warn(f"host {lane} lacks aq-bash-tool-policy-hook (run home-manager switch)")


host_checks()

print(f"{TAG} summary: {fails} FAIL, {warns} WARN")
sys.exit(1 if fails else 0)
PY
