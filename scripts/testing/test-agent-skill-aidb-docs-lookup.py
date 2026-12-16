#!/usr/bin/env python3
"""aidb-knowledge docs_lookup.py: relative and out-of-repo --docs paths list, search and show without crashing."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".agent/skills/aidb-knowledge/scripts/docs_lookup.py"
FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def run(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True, timeout=60)


with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    docs = tmp / "docs"
    (docs / "sub").mkdir(parents=True)
    (docs / "alpha.md").write_text("# Alpha\nneedle-term here\n")
    (docs / "sub" / "beta.md").write_text("# Beta\nnothing\n")

    r = run("--docs", "docs", "--list", cwd=tmp)
    check("relative --docs outside repo lists", r.returncode == 0 and "alpha.md" in r.stdout and "beta.md" in r.stdout,
          r.stderr[-400:])
    r = run("--docs", "docs", "--search", "needle-term", "--limit", "1", cwd=tmp)
    check("relative --docs outside repo searches", r.returncode == 0 and "alpha.md" in r.stdout, r.stderr[-400:])
    r = run("--docs", str(docs), "--show", "alpha.md", cwd=tmp)
    check("absolute --docs outside repo shows", r.returncode == 0 and "needle-term" in r.stdout, r.stderr[-400:])

r = run("--docs", "docs", "--list", cwd=ROOT)
check("relative --docs inside repo lists repo-relative paths",
      r.returncode == 0 and "\n- docs/" in r.stdout and "Traceback" not in r.stderr, r.stderr[-400:])

if FAILS:
    print(f"FAILED: {', '.join(FAILS)}")
    sys.exit(1)
print("ALL PASSED")
