#!/usr/bin/env python3
"""Hermetic tests for tier0.d/check-agent-surface-parity.sh: PASS on a coherent fixture repo,
FAIL on each repo-checkable parity break, WARN-only (exit 0) for host drift."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "scripts/governance/tier0.d/check-agent-surface-parity.sh"
HOOKS = ["aq-bash-tool-policy-hook", "aq-hook-session-start"]

CATALOG = {
    "servers": {
        "alpha": {"command": "{repo}/bin/alpha", "args": ["--x"], "lanes": ["claude", "codex", "gemini", "opencode"]},
        "docs": {"url": "https://example.invalid/mcp", "lanes": ["codex"], "exception": "provider-docs"},
    }
}
CANON = """
lanes:
  claude:   {instruction: CLAUDE.md, hook_source: .claude/settings.json, hooks: [aq-bash-tool-policy-hook], mcp: true}
  codex:    {instruction: AGENTS.md, hook_source: nix/home/base.nix, hooks: [aq-bash-tool-policy-hook], mcp: true}
  gemini:   {instruction: .agent/GEMINI.md, hook_source: nix/home/base.nix, hooks: [aq-bash-tool-policy-hook], mcp: true}
  opencode: {instruction: AGENTS.md, hook_source: null, hooks: [], mcp: true}
  local:    {instruction: .agent/LOCAL-AGENT.md, hooks: [], mcp: false, exception: reduced-grounding}
"""


def build(root: Path):
    for rel, body in {
        "CLAUDE.md": "<!-- canon:begin x -->\n", "AGENTS.md": "<!-- canon:begin x -->\n",
        ".agent/GEMINI.md": "<!-- canon:begin x -->\n", ".agent/LOCAL-AGENT.md": "local\n",
        ".claude/settings.json": " ".join(HOOKS), "nix/home/base.nix": " ".join(HOOKS),
        "canon/canon.yaml": CANON,
        ".agent/skills/s1/SKILL.md": "---\nname: s1\ndescription: d\n---\nbody\n",
        "scripts/ai/aq-delegate": '    codex)\n      "$bin" exec -C . "$task"\n      ;;\n',
        "scripts/ai/aq-collab-round": 'cmd = ["bash", "x/delegate-to-codex", "--role", "reviewer", "--mode", "safe"]\n',
    }.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    (root / "config").mkdir()
    (root / "config/agent-mcp-catalog.json").write_text(json.dumps(CATALOG))
    servers = {"alpha": {"command": f"{root}/bin/alpha", "args": ["--x"]}}
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": servers}))
    (root / ".gemini").mkdir()
    (root / ".gemini/settings.json").write_text(json.dumps({"mcpServers": servers}))


def run(root: Path):
    env = dict(os.environ, AGENT_SURFACE_ROOT=str(root), AGENT_SURFACE_SKIP_HOST="1")
    p = subprocess.run(["bash", str(CHECK)], env=env, capture_output=True, text=True, check=False)
    return p.returncode, p.stdout


def mutate(root, rel, fn):
    p = root / rel
    p.write_text(fn(p.read_text()))


with tempfile.TemporaryDirectory() as d:
    base = Path(d) / "ok"
    base.mkdir()
    build(base)
    rc, out = run(base)
    assert rc == 0 and "] FAIL:" not in out, out

    cases = {
        "mcp-drift": lambda r: mutate(r, ".mcp.json", lambda s: s.replace("--x", "--y")),
        "gemini-extra": lambda r: (r / ".gemini/settings.json").write_text(json.dumps({"mcpServers": {"alpha": {"command": str(r) + "/bin/alpha", "args": ["--x"]}, "rea": {"command": "rea", "args": []}}})),
        "no-exception-note": lambda r: (r / "config/agent-mcp-catalog.json").write_text(json.dumps({"servers": {"alpha": {"command": "c", "args": [], "lanes": ["claude"]}}})),
        "skill-no-md": lambda r: (r / ".agent/skills/s2").mkdir(),
        "skill-no-desc": lambda r: (r / ".agent/skills/s1/SKILL.md").write_text("---\nname: s1\n---\n"),
        "no-instruction": lambda r: (r / ".agent/GEMINI.md").unlink(),
        "second-exception": lambda r: mutate(r, "canon/canon.yaml", lambda s: s.replace("hooks: [], mcp: true}", "hooks: [], mcp: true, exception: reduced-grounding}", 1)),
        "hook-missing": lambda r: (r / "nix/home/base.nix").write_text("nothing"),
        "reviewer-edit": lambda r: mutate(r, "scripts/ai/aq-collab-round", lambda s: s.replace('"safe"', '"edit"')),
        "bare-codex": lambda r: mutate(r, "scripts/ai/aq-delegate", lambda s: s.replace('exec -C . ', "")),
        "no-codex-case": lambda r: mutate(r, "scripts/ai/aq-delegate", lambda s: s.replace("codex)", "other)")),
        "no-codex-exec": lambda r: mutate(r, "scripts/ai/aq-delegate", lambda s: s.replace('"$bin" exec', '# "$bin" exec')),
    }
    for name, fn in cases.items():
        r = Path(d) / name
        shutil.copytree(base, r)
        fn(r)
        rc, out = run(r)
        assert rc == 1 and "] FAIL:" in out, f"{name}: rc={rc}\n{out}"
        if name == "no-codex-case":
            assert "FAIL: scripts/ai/aq-delegate: Codex dispatch case not found" in out, out

print(f"PASS (1 coherent fixture + {len(cases)} parity breaks)")
sys.exit(0)
