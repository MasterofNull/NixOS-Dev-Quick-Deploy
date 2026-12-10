#!/usr/bin/env python3
"""aq-ledger-sync: hermetic proof on temp git repos (no network, no aq-land)."""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, "scripts/ai/aq-ledger-sync")
CFG = os.path.join(ROOT, "config/ledger-sync.json")
fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)
        print(f"FAIL: {msg}")


def git(d, *a):
    return subprocess.run(["git", "-C", d, *a], capture_output=True, text=True, check=True).stdout


def write(d, path, text, mode="w"):
    full = os.path.join(d, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, mode) as f:
        f.write(text)


def fixture(tmp):
    os.makedirs(tmp, exist_ok=True)
    bare, work, other = (os.path.join(tmp, n) for n in ("origin.git", "work", "other"))
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", bare], check=True)
    for d in (work, other):
        subprocess.run(["git", "clone", "-q", bare, d], check=True, capture_output=True)
        git(d, "config", "user.email", "t@t")
        git(d, "config", "user.name", "t")
    git(work, "checkout", "-q", "-b", "main")
    os.makedirs(os.path.join(work, "config"))
    shutil.copy(CFG, os.path.join(work, "config/ledger-sync.json"))
    write(work, ".gitignore", ".agents/delegation/outputs/\n")
    write(work, "app.py", "v1\n")
    write(work, ".agent/memory/issues-backlog.md", "a\nb\n")
    write(work, ".agent/collaboration/rsi-incidents.json", json.dumps({"incidents": {"x": {"last_seen": "1", "n": 1}}}))
    git(work, "add", "-A")
    git(work, "commit", "-qm", "base")
    git(work, "push", "-q", "origin", "main")
    git(other, "pull", "-q", "origin", "main")
    return work, other


def run(work, *args, **env):
    r = subprocess.run([sys.executable, SCRIPT, "--repo", work, *args], capture_output=True, text=True,
                       env={**os.environ, **env}, timeout=120)
    return r.returncode, r.stdout + r.stderr


tmp = tempfile.mkdtemp(prefix="ledger-sync-")
try:
    # 1. allowlisted-only dirt -> branch created with merged content (origin also moved: union keeps both)
    work, other = fixture(os.path.join(tmp, "t1"))
    write(other, ".agent/memory/issues-backlog.md", "from-origin\n", "a")
    git(other, "commit", "-qam", "origin ledger")
    git(other, "push", "-q", "origin", "main")
    write(work, ".agent/memory/issues-backlog.md", "local-append\n", "a")
    write(work, ".agent/collaboration/rsi-incidents.json", json.dumps({"incidents": {"x": {"last_seen": "9", "n": 2}, "z": {"last_seen": "2"}}}))
    rc, out = run(work, "--no-gate", "--no-land")
    check(rc == 0 and "committed chore/ledger-sync-" in out, f"t1 commit: {rc} {out}")
    br = [b.strip("*+ ").strip() for b in git(work, "branch").splitlines() if "ledger-sync" in b]
    check(len(br) == 1, f"t1 one branch: {br}")
    if br:
        md = git(work, "show", f"{br[0]}:.agent/memory/issues-backlog.md")
        check(md == "a\nb\nfrom-origin\nlocal-append\n", f"t1 union md: {md!r}")
        inc = json.loads(git(work, "show", f"{br[0]}:.agent/collaboration/rsi-incidents.json"))["incidents"]
        check(set(inc) == {"x", "z"} and inc["x"]["n"] == 2, f"t1 local JSON copied verbatim: {inc}")
    rc2, out2 = run(work, "--no-gate", "--no-land")
    check(rc2 == 1 and "previous sync still pending" in out2, f"t1 single-flight pending: {out2}")

    work, other = fixture(os.path.join(tmp, "t1-landed"))
    ledger = ".agent/memory/issues-backlog.md"
    write(other, ledger, "already-landed\nnew-upstream\n", "a")
    git(other, "commit", "-qam", "landed ledger and follow-up")
    git(other, "push", "-q", "origin", "main")
    write(work, ledger, "already-landed\n", "a")
    rc, out = run(work, "--no-gate", "--no-land")
    check(rc == 0 and "clean: no changes to sync against fetched origin/main" in out, f"t1-landed clean: {rc} {out}")
    check("ledger-sync" not in git(work, "branch"), "t1-landed no redundant sync branch")
    md = git(work, "show", f"origin/main:{ledger}")
    check(md == "a\nb\nalready-landed\nnew-upstream\n", f"t1-landed ledger: {md!r}")

    # 2. non-allowlisted tracked dirt -> refuse, no branch, files untouched
    work, _ = fixture(os.path.join(tmp, "t2"))
    write(work, ".agent/memory/issues-backlog.md", "more\n", "a")
    write(work, "app.py", "v2\n")
    write(work, "stray.txt", "u\n")
    rc, out = run(work, "--no-gate", "--no-land")
    check(rc == 0 and "refuse:" in out and "app.py" in out and "untracked" in out, f"t2 refuse: {out}")
    check("ledger-sync" not in git(work, "branch"), "t2 no branch")
    check(open(os.path.join(work, "app.py")).read() == "v2\n", "t2 file untouched")

    # 3. kill switch and clean
    rc, out = run(work, AQ_LEDGER_SYNC="0")
    check("kill switch" in out, f"t3 kill: {out}")
    work, _ = fixture(os.path.join(tmp, "t3"))
    rc, out = run(work)
    check("clean: no ledger changes" in out, f"t3 clean: {out}")

    # 4. A real squash merge retires the worktree while leaving the original checkout alone.
    work, other = fixture(os.path.join(tmp, "t4"))
    md = ".agent/memory/issues-backlog.md"
    write(work, md, "append\n", "a")
    git(work, "add", md)
    work_head = git(work, "rev-parse", "HEAD")
    index_bytes = open(os.path.join(work, ".git/index"), "rb").read()
    rc, out = run(work, "--no-gate", "--no-land")
    check(rc == 0 and "committed chore/ledger-sync-" in out, f"t4 committed: {out}")
    branches = [b.strip("*+ ").strip() for b in git(work, "branch").splitlines() if "ledger-sync" in b]
    if branches:
        git(other, "fetch", work, branches[0])
        git(other, "merge", "--squash", "FETCH_HEAD")
        git(other, "commit", "-qm", "squashed ledger PR")
        git(other, "push", "-q", "origin", "main")
        rc, out = run(work, "--no-gate", "--no-land", "--dry-run")
        check(rc == 0 and "would retire landed" in out and branches[0] in git(work, "branch"),
              f"t4 dry-run retained branch: {rc} {out}")
        rc, out = run(work, "--no-gate", "--no-land")
        check(rc == 0 and "retired landed" in out, f"t4 squash: {rc} {out}")
        check(branches[0] not in git(work, "branch"), "t4 squashed branch retired")
    check(git(work, "rev-parse", "HEAD") == work_head, "t4 checkout HEAD unchanged")
    check(open(os.path.join(work, ".git/index"), "rb").read() == index_bytes, "t4 index bytes unchanged")
    check("append\n" in open(os.path.join(work, md)).read(), "t4 working ledger kept")

    # 5. Divergent JSON blocks the entire batch and leaves both sides intact.
    work, other = fixture(os.path.join(tmp, "t5"))
    rsi = ".agent/collaboration/rsi-incidents.json"
    origin_json = json.dumps({"incidents": {"x": {"last_seen": "1", "n": 1, "status": "resolved"}}})
    local_json = json.dumps({"incidents": {"x": {"last_seen": "1", "n": 1}, "y": {"last_seen": "3"}}})
    write(other, rsi, origin_json)
    git(other, "commit", "-qam", "resolve")
    git(other, "push", "-q", "origin", "main")
    write(work, rsi, local_json)
    write(work, md, "unrelated text append\n", "a")
    rc, out = run(work, "--no-gate", "--no-land")
    check(rc != 0 and "conflict:" in out, f"t5 conflict reported: {rc} {out}")
    check("ledger-sync" not in git(work, "branch"), "t5 no partial sync")
    check(open(os.path.join(work, rsi)).read() == local_json, "t5 local JSON intact")
    check(git(work, "show", f"origin/main:{rsi}") == origin_json, "t5 upstream JSON intact")

    work, _ = fixture(os.path.join(tmp, "t6"))
    outside = os.path.join(tmp, "secret.txt")
    write(tmp, "secret.txt", "s\n")
    os.remove(os.path.join(work, ".agent/memory/issues-backlog.md"))
    os.symlink(outside, os.path.join(work, ".agent/memory/issues-backlog.md"))
    rc, out = run(work, "--no-gate", "--no-land")
    check("symlink" in out and "ledger-sync" not in git(work, "branch"), f"t6 symlink refused: {out}")

    work, other = fixture(os.path.join(tmp, "t6-upstream"))
    md = ".agent/memory/issues-backlog.md"
    os.unlink(os.path.join(other, md))
    os.symlink(outside, os.path.join(other, md))
    git(other, "add", md)
    git(other, "commit", "-qm", "replace ledger with symlink")
    git(other, "push", "-q", "origin", "main")
    write(work, md, "local edit\n", "a")
    rc, out = run(work, "--no-gate", "--no-land")
    check(rc == 1 and "upstream ledger" in out and "ledger-sync" not in git(work, "branch"),
          f"t6 upstream symlink refused: {rc} {out}")

    work, _ = fixture(os.path.join(tmp, "t7"))
    md = ".agent/memory/issues-backlog.md"
    write(work, md, "staged\n", "a")
    git(work, "add", md)
    write(work, md, "worktree-only\n", "a")
    snap = open(os.path.join(work, md)).read()
    rc, out = run(work, "--no-gate", "--no-land")
    check(rc == 0 and "committed chore/ledger-sync-" in out, f"t7 staged append plus later append: {out}")

    work, _ = fixture(os.path.join(tmp, "t7-divergent"))
    write(work, md, "staged\n", "a")
    git(work, "add", md)
    write(work, md, "a\nb\nworktree-only\n")
    snap = open(os.path.join(work, md)).read()
    rc, out = run(work, "--no-gate", "--no-land")
    check(rc == 1 and "divergent staged and working copies" in out
          and "ledger-sync" not in git(work, "branch"), f"t7 divergent snapshot refused: {rc} {out}")
    check(open(os.path.join(work, md)).read() == snap and "staged" in git(work, "diff", "--cached", md),
          f"t7 staged edit kept: {out}")

    work, _ = fixture(os.path.join(tmp, "t8"))
    write(work, md, "x\n", "a")
    rc, out = run(work)
    worktrees = os.path.join(work, ".agents/delegation/worktrees")
    retained = os.listdir(worktrees)
    check(rc == 1 and len(retained) == 1 and "retained staged ledger changes" in out,
          f"t8 tier0 failure retains worktree: {rc} {out}")
    if len(retained) == 1:
        check("+x" in git(os.path.join(worktrees, retained[0]), "diff", "--cached", md),
              "t8 staged data retained for recovery")
    work, _ = fixture(os.path.join(tmp, "t8-land"))
    write(work, md, "x\n", "a")
    bindir = os.path.join(tmp, "bin")
    write(bindir, "aq-land", "#!/bin/sh\nexit 23\n")
    os.chmod(os.path.join(bindir, "aq-land"), 0o755)
    rc, out = run(work, "--no-gate", PATH=bindir + os.pathsep + os.environ["PATH"])
    check(rc == 1 and "aq-land failed (rc=23)" in out
          and len(os.listdir(os.path.join(work, ".agents/delegation/worktrees"))) == 1,
          f"t8 failed landing retained and reported: {rc} {out}")
    work, _ = fixture(os.path.join(tmp, "t9"))
    write(work, md, "pending lock\n", "a")
    with open(os.path.join(work, ".git/aq-ledger-sync.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rc, out = run(work, "--no-gate", "--no-land")
    check(rc == 0 and "holds the lock" in out and "ledger-sync" not in git(work, "branch"),
          f"t9 competing sync skipped: {rc} {out}")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

if fails:
    sys.exit(1)
print("PASS: aq-ledger-sync (safe copy, squash recovery, conflict refusal, single-flight)")
