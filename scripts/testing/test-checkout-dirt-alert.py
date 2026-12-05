#!/usr/bin/env python3
"""Dirty-checkout alert in ai-stack-health-monitor: fixture repos -> alert / no alert."""
import importlib.util
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("mon_dirt", ROOT / "scripts/health/ai-stack-health-monitor.py")
assert spec is not None and spec.loader is not None
mon: Any = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mon)

pushed = []
mon.push_alert = lambda **kw: pushed.append(kw)


def git(repo, *a):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)


tmp = Path(tempfile.mkdtemp(prefix="dirt-alert-"))
try:
    repo, state = tmp / "r", tmp / "state" / "dirty-since.json"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "config").mkdir()
    shutil.copy(ROOT / "config/ledger-sync.json", repo / "config/ledger-sync.json")
    (repo / ".gitignore").write_text("ignored/\n")
    (repo / "ledger").mkdir()
    (repo / ".agent/memory").mkdir(parents=True)
    (repo / ".agent/memory/issues-backlog.md").write_text("a\n")
    (repo / "app.py").write_text("v1\n")
    (repo / "rename-source.py").write_text("rename me\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    t0 = 1_000_000.0
    H = 3600

    assert not mon.alert_checkout_dirt(repo, state, now=t0), mon.checkout_dirt(repo)
    assert not state.exists(), mon.checkout_dirt(repo)

    (repo / "ignored").mkdir()
    (repo / "ignored/x").write_text("x")
    (repo / ".agent/memory/issues-backlog.md").write_text("a\nb\n")  # allowlisted ledger dirt
    assert not mon.alert_checkout_dirt(repo, state, now=t0 + 99 * H), "ignored + ledger dirt must not alert"

    (repo / "stray.txt").write_text("u")
    assert not mon.alert_checkout_dirt(repo, state, now=t0), "fresh dirt: timer starts, no alert"
    assert json.loads(state.read_text())["since"] == t0
    assert not mon.alert_checkout_dirt(repo, state, now=t0 + 23 * H), "under 24h: no alert"
    assert mon.alert_checkout_dirt(repo, state, now=t0 + 25 * H), "over 24h: alert"
    a = pushed[-1]
    assert a["dedup_key"] == "dirty-main-checkout" and "stray.txt" in a["detail"], a

    (repo / "stray.txt").unlink()
    (repo / "app.py").write_text("v2\n")  # tracked, non-allowlisted
    assert mon.alert_checkout_dirt(repo, state, now=t0 + 30 * H) and "app.py" in pushed[-1]["detail"]

    git(repo, "checkout", "--", "app.py")
    git(repo, "checkout", "--", ".agent/memory/issues-backlog.md")
    assert not mon.alert_checkout_dirt(repo, state, now=t0 + 31 * H) and not state.exists(), "cleaned: reset"

    git(repo, "mv", "rename-source.py", "rename-target.py")
    dirt = mon.checkout_dirt(repo)
    assert "rename-source.py" in dirt["tracked_other"], dirt
    assert "rename-target.py" in dirt["tracked_other"], dirt
    assert "ame-source.py" not in dirt["tracked_other"], dirt
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("PASS: checkout dirt alert (clean, ignored, ledger-only, <24h, >24h untracked, >24h tracked, reset, rename paths)")
