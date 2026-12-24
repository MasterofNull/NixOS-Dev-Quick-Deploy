#!/usr/bin/env python3
"""
Unit tests for Sprawl & Hygiene Consolidation:
1. aq-worktree-gc (--dry-run vs --apply):
   - Never removes dirty, unmerged, too-recent, protected-branch, or /tmp/ worktrees.
   - Never deletes main, live-test-all, or unmerged branches.
   - Removes clean, old, merged worktrees and merged old local branches on --apply.
2. aq-oncalld bounded retention (enforce_oncalld_retention):
   - Prunes stale inactive worktrees (age + MiB cap) while preserving active claim worktrees.
   - Archives old *.jsonl journals via zstd and enforces MiB cap on archives.
   - Prunes old terminal DB rows while preserving active incidents/claims.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GC_BIN = REPO_ROOT / "scripts" / "ai" / "aq-worktree-gc"
LIB_DIR = REPO_ROOT / "scripts" / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from oncalld_engine import (
    OnCallDaemonEngine,
    enforce_oncalld_retention,
)


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    merged_env.setdefault("GIT_AUTHOR_NAME", "Test User")
    merged_env.setdefault("GIT_AUTHOR_EMAIL", "test@example.com")
    merged_env.setdefault("GIT_COMMITTER_NAME", "Test User")
    merged_env.setdefault("GIT_COMMITTER_EMAIL", "test@example.com")
    if env:
        merged_env.update(env)
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        env=merged_env,
        check=True,
    )


def _set_old_mtime(path: Path, age_days: float) -> None:
    ts = time.time() - age_days * 86400.0
    os.utime(path, (ts, ts))
    git_entry = path / ".git"
    if git_entry.exists():
        os.utime(git_entry, (ts, ts))


class WorktreeGcTest(unittest.TestCase):
    def setUp(self) -> None:
        # Place synthetic repo outside /tmp so /tmp/ worktree protection is tested faithfully.
        base_parent = Path.home() / ".cache"
        base_parent.mkdir(parents=True, exist_ok=True)
        self.tmpdir = Path(tempfile.mkdtemp(prefix="aq-wt-gc-test-", dir=str(base_parent)))
        self.tmp_wt_dir = Path(tempfile.mkdtemp(prefix="aq-wt-gc-protected-tmp-"))
        self.origin = self.tmpdir / "origin.git"
        self.repo = self.tmpdir / "repo"

        self.origin.mkdir()
        _git(self.origin, "init", "--bare", "-b", "main")
        self.repo.mkdir()
        _git(self.repo, "init", "-b", "main")
        _git(self.repo, "remote", "add", "origin", str(self.origin))

        old_date = (datetime.now(UTC) - timedelta(days=20)).isoformat()
        old_env = {"GIT_AUTHOR_DATE": old_date, "GIT_COMMITTER_DATE": old_date}

        (self.repo / "README.md").write_text("base\n", encoding="utf-8")
        (self.repo / ".gitignore").write_text(".env\n.pytest_cache/\n__pycache__/\n", encoding="utf-8")
        _git(self.repo, "add", "README.md", ".gitignore")
        _git(self.repo, "commit", "-m", "init", env=old_env)
        _git(self.repo, "push", "-u", "origin", "main")

        # Protected branch live-test-all (old & merged, must NEVER be deleted)
        _git(self.repo, "branch", "live-test-all", "main")

        # 1. Clean, old, merged worktree + branch -> MUST be removed
        self.wt_clean_merged = self.tmpdir / "wt-clean-merged"
        _git(self.repo, "worktree", "add", "-b", "feat/old-merged", str(self.wt_clean_merged), "main")
        _set_old_mtime(self.wt_clean_merged, age_days=15)

        # 2. Dirty, old, merged worktree -> MUST NEVER be removed
        self.wt_dirty = self.tmpdir / "wt-dirty"
        _git(self.repo, "worktree", "add", "-b", "feat/dirty-merged", str(self.wt_dirty), "main")
        (self.wt_dirty / "untracked.txt").write_text("wip\n", encoding="utf-8")
        _set_old_mtime(self.wt_dirty, age_days=15)

        # 3. Clean, old, UNMERGED worktree -> MUST NEVER be removed
        self.wt_unmerged = self.tmpdir / "wt-unmerged"
        _git(self.repo, "worktree", "add", "-b", "feat/unmerged", str(self.wt_unmerged), "main")
        (self.wt_unmerged / "unmerged.txt").write_text("new work\n", encoding="utf-8")
        _git(self.wt_unmerged, "add", "unmerged.txt")
        _git(self.wt_unmerged, "commit", "-m", "unmerged commit", env=old_env)
        _set_old_mtime(self.wt_unmerged, age_days=15)

        # 4. Clean, recent, merged worktree -> MUST NEVER be removed (age < 7d)
        self.wt_recent = self.tmpdir / "wt-recent"
        _git(self.repo, "worktree", "add", "-b", "feat/recent-merged", str(self.wt_recent), "main")

        # 5. Clean, old, merged worktree in /tmp -> MUST NEVER be removed (/tmp protected)
        self.wt_tmp = self.tmp_wt_dir / "wt-active-tmp"
        _git(self.repo, "worktree", "add", "-b", "feat/tmp-active", str(self.wt_tmp), "main")
        _set_old_mtime(self.wt_tmp, age_days=15)

        # 6. Standalone old merged local branch (no worktree) -> MUST be deleted
        _git(self.repo, "branch", "chore/old-standalone", "main")

        # 7. Clean, old, SQUASH-MERGED worktree (2 commits squashed onto main) -> MUST be removed
        self.wt_squash_merged = self.tmpdir / "wt-squash-merged"
        _git(self.repo, "worktree", "add", "-b", "feat/squash-merged", str(self.wt_squash_merged), "main")
        (self.wt_squash_merged / "sq1.txt").write_text("part 1\n", encoding="utf-8")
        _git(self.wt_squash_merged, "add", "sq1.txt")
        _git(self.wt_squash_merged, "commit", "-m", "squash part 1", env=old_env)
        (self.wt_squash_merged / "sq2.txt").write_text("part 2\n", encoding="utf-8")
        _git(self.wt_squash_merged, "add", "sq2.txt")
        _git(self.wt_squash_merged, "commit", "-m", "squash part 2", env=old_env)
        _set_old_mtime(self.wt_squash_merged, age_days=15)
        # Squash-merge feat/squash-merged into main and push origin/main
        _git(self.repo, "merge", "--squash", "feat/squash-merged")
        _git(self.repo, "commit", "-m", "feat: squash-merged PR (#999)", env=old_env)
        _git(self.repo, "push", "origin", "main")

        # 8. Clean, old, merged worktree with gitignored .env -> MUST NEVER be removed (has_ignored_files)
        self.wt_ignored_env = self.tmpdir / "wt-ignored-env"
        _git(self.repo, "worktree", "add", "-b", "feat/ignored-env", str(self.wt_ignored_env), "main")
        (self.wt_ignored_env / ".env").write_text("SECRET=keep\n", encoding="utf-8")
        _set_old_mtime(self.wt_ignored_env, age_days=15)

        # 9. Clean, old, merged worktree with ONLY allowlisted cache dirs (root + nested) -> MUST be removed
        self.wt_clean_cache = self.tmpdir / "wt-clean-cache"
        _git(self.repo, "worktree", "add", "-b", "feat/clean-cache", str(self.wt_clean_cache), "main")
        (self.wt_clean_cache / ".pytest_cache").mkdir()
        (self.wt_clean_cache / ".pytest_cache" / "v").write_text("ok\n", encoding="utf-8")
        (self.wt_clean_cache / "lib" / "__pycache__").mkdir(parents=True)
        (self.wt_clean_cache / "lib" / "__pycache__" / "m.pyc").write_bytes(b"pyc")
        _set_old_mtime(self.wt_clean_cache, age_days=15)

        # 10. Reused branch name with NEW unmerged commit (stub gh returns older headRefOid) -> MUST NEVER be removed
        self.wt_reused_branch = self.tmpdir / "wt-reused-branch"
        _git(self.repo, "worktree", "add", "-b", "feat/reused-pr-branch", str(self.wt_reused_branch), "main")
        self.reused_old_oid = _git(self.wt_reused_branch, "rev-parse", "HEAD").stdout.strip()
        (self.wt_reused_branch / "new_unmerged.txt").write_text("keep me\n", encoding="utf-8")
        _git(self.wt_reused_branch, "add", "new_unmerged.txt")
        _git(self.wt_reused_branch, "commit", "-m", "new commit after PR merge", env=old_env)
        _set_old_mtime(self.wt_reused_branch, age_days=15)

        # 11. Branch proven merged ONLY via stub gh headRefOid match -> MUST be removed
        self.wt_gh_verified = self.tmpdir / "wt-gh-verified"
        _git(self.repo, "worktree", "add", "-b", "feat/gh-oid-verified", str(self.wt_gh_verified), "main")
        (self.wt_gh_verified / "gh_only.txt").write_text("merged in gh\n", encoding="utf-8")
        _git(self.wt_gh_verified, "add", "gh_only.txt")
        _git(self.wt_gh_verified, "commit", "-m", "merged via PR with different main diff", env=old_env)
        self.gh_verified_oid = _git(self.wt_gh_verified, "rev-parse", "HEAD").stdout.strip()
        _set_old_mtime(self.wt_gh_verified, age_days=15)

        # Stub `gh` CLI returning headRefName + headRefOid
        self.stub_bin = self.tmpdir / "stub-bin"
        self.stub_bin.mkdir()
        stub_gh = self.stub_bin / "gh"
        payload = json.dumps(
            [
                {"headRefName": "feat/reused-pr-branch", "headRefOid": self.reused_old_oid},
                {"headRefName": "feat/gh-oid-verified", "headRefOid": self.gh_verified_oid},
            ]
        )
        stub_gh.write_text(f"#!/usr/bin/env sh\nprintf '%s\\n' '{payload}'\n", encoding="utf-8")
        stub_gh.chmod(0o755)

        # Custom TMPDIR to prove /tmp worktrees stay protected even when TMPDIR is overridden
        self.custom_tmpdir = self.tmpdir / "custom-tmp"
        self.custom_tmpdir.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        shutil.rmtree(self.tmp_wt_dir, ignore_errors=True)

    def _run_gc(self, *extra_args: str, use_stub_gh: bool = False) -> dict:
        env = os.environ.copy()
        env["TMPDIR"] = str(self.custom_tmpdir)
        cmd = [sys.executable, str(GC_BIN), "--repo", str(self.repo), "--json", *extra_args]
        if use_stub_gh:
            env["PATH"] = f"{self.stub_bin}:{env.get('PATH', '')}"
        else:
            cmd.append("--no-gh")
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        return json.loads(proc.stdout)

    def test_dry_run_and_apply_safety_invariants(self) -> None:
        # Default is --dry-run: identifies eligible targets without removing anything.
        dry = self._run_gc("--max-age-days", "7", use_stub_gh=True)
        self.assertTrue(dry["ok"])
        self.assertEqual(dry["mode"], "dry_run")
        self.assertEqual(dry["removed_worktrees"], [])
        self.assertEqual(dry["deleted_branches"], [])
        eligible_wt_paths = {item["path"] for item in dry["eligible_worktrees"]}
        self.assertEqual(
            eligible_wt_paths,
            {
                str(self.wt_clean_merged.resolve()),
                str(self.wt_squash_merged.resolve()),
                str(self.wt_clean_cache.resolve()),
                str(self.wt_gh_verified.resolve()),
            },
        )
        eligible_branches = {item["branch"] for item in dry["eligible_branches"]}
        self.assertEqual(
            eligible_branches,
            {
                "feat/old-merged",
                "chore/old-standalone",
                "feat/squash-merged",
                "feat/clean-cache",
                "feat/gh-oid-verified",
            },
        )
        self.assertTrue(self.wt_clean_merged.exists())
        self.assertTrue(self.wt_squash_merged.exists())

        # --apply removes ONLY clean merged/squash-merged/gh-oid-verified old worktrees + branches.
        applied = self._run_gc("--apply", "--max-age-days", "7", use_stub_gh=True)
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["mode"], "apply")
        self.assertEqual(
            {item["path"] for item in applied["removed_worktrees"]},
            {
                str(self.wt_clean_merged.resolve()),
                str(self.wt_squash_merged.resolve()),
                str(self.wt_clean_cache.resolve()),
                str(self.wt_gh_verified.resolve()),
            },
        )
        self.assertEqual(
            {item["branch"] for item in applied["deleted_branches"]},
            {
                "feat/old-merged",
                "chore/old-standalone",
                "feat/squash-merged",
                "feat/clean-cache",
                "feat/gh-oid-verified",
            },
        )

        # Verify filesystem & branch state: protected worktrees MUST survive.
        self.assertFalse(self.wt_clean_merged.exists())
        self.assertFalse(self.wt_squash_merged.exists())
        self.assertFalse(self.wt_clean_cache.exists())
        self.assertFalse(self.wt_gh_verified.exists())
        self.assertTrue(self.wt_dirty.exists())
        self.assertTrue(self.wt_unmerged.exists())
        self.assertTrue(self.wt_recent.exists())
        self.assertTrue(self.wt_tmp.exists(), "system tmp worktree must survive even with custom TMPDIR")
        self.assertTrue(self.wt_ignored_env.exists(), "worktree with gitignored .env must survive")
        self.assertTrue((self.wt_ignored_env / ".env").is_file())
        self.assertTrue(self.wt_reused_branch.exists(), "reused branch name with new commit must survive")

        branches_out = _git(self.repo, "branch", "--format=%(refname:short)").stdout.splitlines()
        self.assertIn("main", branches_out)
        self.assertIn("live-test-all", branches_out)
        self.assertIn("feat/dirty-merged", branches_out)
        self.assertIn("feat/unmerged", branches_out)
        self.assertIn("feat/recent-merged", branches_out)
        self.assertIn("feat/tmp-active", branches_out)
        self.assertIn("feat/ignored-env", branches_out)
        self.assertIn("feat/reused-pr-branch", branches_out)
        self.assertNotIn("feat/old-merged", branches_out)
        self.assertNotIn("chore/old-standalone", branches_out)
        self.assertNotIn("feat/squash-merged", branches_out)
        self.assertNotIn("feat/clean-cache", branches_out)
        self.assertNotIn("feat/gh-oid-verified", branches_out)


class OncalldRetentionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = Path(tempfile.mkdtemp(prefix="aq-oncalld-ret-test-"))
        self.state_dir = self.tmpdir / "state"
        self.wt_dir = self.state_dir / "worktrees"
        self.wt_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_worktree_cap_journal_archival_and_db_pruning(self) -> None:
        now = time.time()

        # Active worktree (old, must NOT be removed)
        active_wt = self.wt_dir / "claim-active-1"
        active_wt.mkdir()
        (active_wt / "blob.bin").write_bytes(b"a" * 1024)
        _set_old_mtime(active_wt, age_days=30)

        # Stale inactive worktree (> 14d, MUST be removed by age)
        stale_wt = self.wt_dir / "claim-stale-1"
        stale_wt.mkdir()
        (stale_wt / "blob.bin").write_bytes(b"b" * 1024)
        _set_old_mtime(stale_wt, age_days=20)

        # Recent but oversized inactive worktree (MUST be evicted by 1 MiB cap)
        big_wt = self.wt_dir / "claim-big-1"
        big_wt.mkdir()
        (big_wt / "big.bin").write_bytes(b"x" * (2 * 1024 * 1024))

        # Old completed journal file (MUST be archived to zstd if zstd is present)
        old_journal = self.state_dir / "old-run.jsonl"
        old_journal.write_text('{"step":"s1","status":"completed"}\n', encoding="utf-8")
        _set_old_mtime(old_journal, age_days=20)

        # Initialize real oncall.db and insert one old resolved incident + one active incident.
        engine = OnCallDaemonEngine(repo_root=REPO_ROOT, state_dir=self.state_dir)
        old_ts = (datetime.now(UTC) - timedelta(days=30)).isoformat()
        recent_ts = datetime.now(UTC).isoformat()
        with sqlite3.connect(str(engine.storage.db_path)) as conn:
            conn.execute(
                "INSERT INTO oncall_incidents VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                ("inc-old", "old", "test", "low", "service_down", 0.9, "k-old", None, "RESOLVED", "{}", old_ts, old_ts),
            )
            conn.execute(
                "INSERT INTO oncall_incidents VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                ("inc-active", "active", "test", "high", "service_down", 0.9, "k-act", None, "ADMITTED", "{}", recent_ts, recent_ts),
            )
            conn.commit()

        report = enforce_oncalld_retention(
            state_dir=self.state_dir,
            worktrees_dir=self.wt_dir,
            active_worktree_paths={str(active_wt.resolve())},
            db_path=engine.storage.db_path,
            max_age_days=14.0,
            max_state_mib=1.0,
            now_ts=now,
        )

        self.assertTrue(active_wt.exists(), "Active claim worktree must never be removed")
        self.assertFalse(stale_wt.exists(), "Stale inactive worktree must be removed")
        self.assertFalse(big_wt.exists(), "Oversized inactive worktree must be evicted by MiB cap")
        self.assertLessEqual(report["mutable_bytes_after"], 1024 * 1024)
        self.assertEqual(report["pruned_db_rows"]["incidents"], 1)

        with sqlite3.connect(str(engine.storage.db_path)) as conn:
            ids = {row[0] for row in conn.execute("SELECT incident_id FROM oncall_incidents").fetchall()}
        self.assertEqual(ids, {"inc-active"})

        if shutil.which("zstd"):
            self.assertFalse(old_journal.exists())
            self.assertTrue((self.state_dir / "archive" / "old-run.jsonl.zst").is_file())

    def test_engine_enforce_retention_reads_db_claims_and_fails_closed_on_fallback(self) -> None:
        # 1. Engine reads active claim worktree path directly from oncall.db and preserves it.
        engine = OnCallDaemonEngine(repo_root=REPO_ROOT, state_dir=self.state_dir)
        active_wt = self.wt_dir / "claim-db-active-1"
        active_wt.mkdir()
        _set_old_mtime(active_wt, age_days=30)

        stale_wt = self.wt_dir / "claim-db-stale-1"
        stale_wt.mkdir()
        _set_old_mtime(stale_wt, age_days=30)

        ts = datetime.now(UTC).isoformat()
        with sqlite3.connect(str(engine.storage.db_path)) as conn:
            conn.execute(
                "INSERT INTO oncall_incidents VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                ("inc-db", "db", "test", "high", "service_down", 0.9, "k-db", None, "CLAIMED", "{}", ts, ts),
            )
            conn.execute(
                "INSERT INTO oncall_claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "claim-db-1",
                    "inc-db",
                    1,
                    "codex",
                    str(active_wt),
                    "fix/claim-db-1",
                    "AWAITING_REVIEW",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    ts,
                    ts,
                ),
            )
            conn.commit()

        prev_deleg = os.environ.pop("AQ_DELEGATION_DIR", None)
        try:
            res = engine.enforce_retention(max_age_days=14.0, max_state_mib=50.0)
        finally:
            if prev_deleg is not None:
                os.environ["AQ_DELEGATION_DIR"] = prev_deleg

        self.assertTrue(active_wt.exists(), "Active DB claim worktree must be preserved")
        self.assertFalse(stale_wt.exists(), "Unclaimed stale worktree must be removed")
        self.assertIn(str(stale_wt.resolve()), res["removed_worktrees"])

        # 2. Corrupt oncall.db triggers :memory: fallback -> enforce_retention MUST fail closed.
        bad_state = self.tmpdir / "corrupt-state"
        bad_wt_dir = bad_state / "worktrees"
        bad_wt_dir.mkdir(parents=True)
        (bad_state / "oncall.db").write_bytes(b"not a valid sqlite database")
        protected_wt = bad_wt_dir / "claim-maybe-active"
        protected_wt.mkdir()
        _set_old_mtime(protected_wt, age_days=30)

        fallback_engine = OnCallDaemonEngine(repo_root=REPO_ROOT, state_dir=bad_state)
        self.assertTrue(fallback_engine.storage._fallback_memory)
        fb_res = fallback_engine.enforce_retention(max_age_days=14.0, max_state_mib=50.0)
        self.assertTrue(fb_res.get("skipped"))
        self.assertEqual(fb_res.get("reason"), "storage_fallback_memory")
        self.assertTrue(protected_wt.exists(), "Fallback mode must never prune worktrees")

        # 3. Declarative guard: oncalld.nix tmpfiles rule on worktreesDir must NOT carry an age field.
        oncalld_nix = (REPO_ROOT / "nix" / "modules" / "services" / "oncalld.nix").read_text(encoding="utf-8")
        self.assertIn("\"d '${cfg.worktreesDir}' 0750 hyperd users - -\"", oncalld_nix)


if __name__ == "__main__":
    unittest.main()
