#!/usr/bin/env python3
"""Hermetic test for scripts/governance/check-claims-in-diff.py using a temp git repo."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

CHECK = Path(__file__).resolve().parents[1] / "governance" / "check-claims-in-diff.py"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True, text=True)


def commit(repo, msg, **files):
    for name, text in files.items():
        p = repo / name.replace("__", "/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-m", msg)


def check(repo):
    r = subprocess.run([sys.executable, str(CHECK), "--repo", str(repo), "--base", "base", "--head", "HEAD"],
                       capture_output=True, text=True)
    return r.returncode, json.loads(r.stdout)


def main():
    with tempfile.TemporaryDirectory() as d:
        repo = Path(d)
        git(repo, "init", "-q", "-b", "main")
        commit(repo, "init", scripts__a_tool="1\n", scripts__b_tool="1\n", docs__note_md="x\n")
        git(repo, "tag", "base")

        commit(repo, "fix: update scripts/a_tool\n\nChanged scripts/a_tool as described.", scripts__a_tool="2\n")
        rc, out = check(repo)
        assert rc == 0 and out["unmatched"] == [] and "scripts/a_tool" in out["claims"], (rc, out)

        commit(repo, "fix: also touch scripts/b_tool\n\nThe fix to scripts/b_tool is included.", docs__note_md="y\n")
        rc, out = check(repo)
        assert rc == 1 and out["unmatched"] == ["scripts/b_tool"], (rc, out)

        git(repo, "reset", "-q", "--hard", "HEAD~1")
        commit(repo, "fix: prose only\n\nSee scripts/b_tool for background. This is a note about tools and docs.\n"
                     "Root cause: scripts/b_tool was slow.\n\nCo-Authored-By: scripts/b_tool <a@b.c>",
               docs__note_md="z\n")
        rc, out = check(repo)
        assert rc == 0 and out["unmatched"] == [], (rc, out)

        git(repo, "reset", "-q", "--hard", "base")
        commit(repo, "init2", **{"mod__svc.nix": '{ systemd.services.my-eval = { }; }\n'})
        git(repo, "tag", "-f", "base")
        commit(repo, "fix: my-eval unit now defers", docs__note_md="q\n")
        rc, out = check(repo)
        assert rc == 1 and out["unmatched"] == ["mod/svc.nix"], (rc, out)
        git(repo, "reset", "-q", "--hard", "base")
        commit(repo, "fix: tweak the my-eval.service", **{"mod__svc.nix": '{ systemd.services.my-eval = { a = 1; }; }\n'})
        rc, out = check(repo)
        assert rc == 0 and out["claims"] == ["mod/svc.nix"], (rc, out)

        git(repo, "reset", "-q", "--hard", "base")
        commit(repo, "fix: my-eval defers after timeouts\n\nRoot cause: my-eval saturated.", docs__note_md="w\n")
        rc, out = check(repo)
        assert rc == 1 and out["unmatched"] == ["mod/svc.nix"], (rc, out)
    print("PASS test-check-claims-in-diff")


if __name__ == "__main__":
    main()
