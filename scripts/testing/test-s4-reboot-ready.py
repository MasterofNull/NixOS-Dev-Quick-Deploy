#!/usr/bin/env python3
"""Unit and acceptance tests for S4-REBOOT-READY (aq-resume --reboot-check / --drain)."""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
AQ_RESUME = REPO_ROOT / "scripts" / "ai" / "aq-resume"
AQ_LAND = REPO_ROOT / "scripts" / "ai" / "aq-land"
LIB_DIR = REPO_ROOT / "scripts" / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import work_ledger as wl  # noqa: E402

_GIT_ENV_STRIP = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
)


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for key in _GIT_ENV_STRIP:
        env.pop(key, None)
    env["AQ_REBOOT_SKIP_SYSTEM_PROBES"] = "1"
    if extra:
        env.update(extra)
    return env


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
        env=_clean_env(),
    )
    return res.stdout.strip()


def _run_resume(
    args: list[str],
    *,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(AQ_RESUME), *args],
        capture_output=True,
        text=True,
        timeout=30,
        env=_clean_env(extra_env),
    )


class TestS4RebootReady(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="test-s4-reboot-ready-")
        self.tmp = Path(self._tmp.name)
        self.delegation_dir = self.tmp / "delegation"
        self.delegation_dir.mkdir(parents=True)
        self.drain_file = self.tmp / "run" / "aq-drain"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _base_args(self, *more: str) -> list[str]:
        return [
            "--delegation-dir",
            str(self.delegation_dir),
            "--drain-file",
            str(self.drain_file),
            *more,
        ]

    def _init_git_worktree_with_remote(self, wt_name: str = "feat-s4-wt") -> tuple[Path, Path]:
        origin = self.tmp / "origin.git"
        origin.mkdir(parents=True)
        _git(origin, "init", "--bare", "-b", "main")

        seed = self.tmp / "seed"
        seed.mkdir(parents=True)
        _git(seed, "init", "-b", "main")
        _git(seed, "config", "user.email", "test@example.com")
        _git(seed, "config", "user.name", "Test")
        (seed / "README.md").write_text("init\n", encoding="utf-8")
        _git(seed, "add", "README.md")
        _git(seed, "commit", "-m", "chore(test): init")
        _git(seed, "remote", "add", "origin", str(origin))
        _git(seed, "push", "-u", "origin", "main")

        wt_root = self.delegation_dir / "worktrees"
        wt_root.mkdir(parents=True, exist_ok=True)
        wt = wt_root / wt_name
        _git(seed, "worktree", "add", "-b", "feat/test-branch", str(wt), "origin/main")
        return origin, wt

    def test_j4_go_when_clean(self) -> None:
        res = _run_resume(self._base_args("--reboot-check"))
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("REBOOT READINESS: GO", res.stdout)

    def test_j4_nogo_when_ledger_running_live_pid(self) -> None:
        wl.append_event(
            "dispatch-live-1",
            "init",
            delegation_dir=self.delegation_dir,
            lane="codex",
            role="implementer",
            task="implement S4",
            pid=os.getpid(),
            status="running",
        )
        res = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
        data: dict[str, Any] = json.loads(res.stdout)
        self.assertEqual(data["verdict"], "NO-GO")
        self.assertFalse(data["ready"])
        categories = [b["category"] for b in data["blockers"]]
        self.assertIn("running_ledger", categories)
        self.assertEqual(len(data["checks"]["running_ledger"]), 1)
        self.assertEqual(data["checks"]["running_ledger"][0]["id"], "dispatch-live-1")

        # Mark done -> GO
        wl.append_event(
            "dispatch-live-1",
            "status",
            delegation_dir=self.delegation_dir,
            status="done",
            reason="finished",
        )
        res_go = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res_go.returncode, 0, res_go.stderr + res_go.stdout)
        self.assertEqual(json.loads(res_go.stdout)["verdict"], "GO")

    def test_reconciles_prior_boot_and_dead_pid_as_go(self) -> None:
        # Prior boot entry -> reduced as interrupted by work_ledger
        wl.append_event(
            "dispatch-prior-boot",
            "init",
            delegation_dir=self.delegation_dir,
            lane="gemini",
            role="reviewer",
            task="old boot review",
            boot_id="00000000-0000-0000-0000-000000000000",
            pid=os.getpid(),
            status="running",
        )
        # Dead PID from current boot -> reconciled via read_pid_start_ticks
        short = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_pid = short.pid
        short.wait(timeout=10)
        wl.append_event(
            "dispatch-dead-pid",
            "init",
            delegation_dir=self.delegation_dir,
            lane="local",
            role="implementer",
            task="crashed worker",
            pid=dead_pid,
            status="running",
        )
        res = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        data = json.loads(res.stdout)
        self.assertEqual(data["verdict"], "GO")
        self.assertTrue(any("dispatch-dead-pid" in w for w in data["warnings"]))

    def test_j4_nogo_when_worktree_has_unpushed_commits_and_go_after_push(self) -> None:
        _, wt = self._init_git_worktree_with_remote()

        # Initially at origin/main with no new commits -> GO
        res_init = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res_init.returncode, 0, res_init.stderr + res_init.stdout)
        self.assertEqual(json.loads(res_init.stdout)["verdict"], "GO")

        # Create unpushed commit -> NO-GO
        (wt / "feature.txt").write_text("work\n", encoding="utf-8")
        _git(wt, "add", "feature.txt")
        _git(wt, "commit", "-m", "feat(test): local commit")

        res_nogo = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res_nogo.returncode, 1, res_nogo.stderr + res_nogo.stdout)
        data = json.loads(res_nogo.stdout)
        self.assertEqual(data["verdict"], "NO-GO")
        self.assertIn("worktree_unpushed", [b["category"] for b in data["blockers"]])

        # Push -> GO
        _git(wt, "push", "-u", "origin", "feat/test-branch")
        res_pushed = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res_pushed.returncode, 0, res_pushed.stderr + res_pushed.stdout)
        self.assertEqual(json.loads(res_pushed.stdout)["verdict"], "GO")

    def test_nogo_when_worktree_dirty(self) -> None:
        _, wt = self._init_git_worktree_with_remote("feat-dirty-wt")
        (wt / "uncommitted.txt").write_text("dirty\n", encoding="utf-8")

        res = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
        data = json.loads(res.stdout)
        self.assertIn("worktree_dirty", [b["category"] for b in data["blockers"]])

    def test_nogo_when_in_flight_review_in_registry(self) -> None:
        reg = self.delegation_dir / "registry.jsonl"
        reg.write_text(
            json.dumps({
                "id": "rev-1",
                "lane": "gemini",
                "role": "reviewer",
                "status": "running",
                "pid": os.getpid(),
                "task": "review S4",
            }) + "\n",
            encoding="utf-8",
        )
        res = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
        data = json.loads(res.stdout)
        self.assertIn("in_flight_review", [b["category"] for b in data["blockers"]])
        self.assertEqual(len(data["checks"]["in_flight_reviews"]), 1)

    def test_nogo_when_land_runner_lock_held(self) -> None:
        lock_dir = self.delegation_dir / "outputs" / "aq-land"
        lock_dir.mkdir(parents=True)
        lock_file = lock_dir / "lock"
        with open(lock_file, "w", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fh.write(f"pid {os.getpid()} branch feat/s4-reboot-ready")
            fh.flush()
            res = _run_resume(self._base_args("--reboot-check", "--json"))
            self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
            data = json.loads(res.stdout)
            self.assertIn("land_runner", [b["category"] for b in data["blockers"]])
            self.assertTrue(data["checks"]["land_runner"]["active"])

        # After lock released -> GO
        res_after = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res_after.returncode, 0, res_after.stderr + res_after.stdout)

    def test_json_output_schema(self) -> None:
        res = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        data = json.loads(res.stdout)
        for key in ("schema", "verdict", "ready", "checked_at", "delegation_dir", "drain", "blockers", "warnings", "checks"):
            self.assertIn(key, data)
        self.assertEqual(data["schema"], 1)
        self.assertIsInstance(data["ready"], bool)
        self.assertIsInstance(data["blockers"], list)
        self.assertIsInstance(data["warnings"], list)
        for sub in ("running_ledger", "worktrees", "in_flight_reviews", "db_jobs", "land_runner"):
            self.assertIn(sub, data["checks"])

    def test_drain_and_clear_drain_lifecycle(self) -> None:
        self.assertFalse(self.drain_file.exists())

        # --drain creates drain file and reports GO when clean
        res_drain = _run_resume(self._base_args("--drain", "--drain-wait-secs", "0", "--json"))
        self.assertEqual(res_drain.returncode, 0, res_drain.stderr + res_drain.stdout)
        self.assertTrue(self.drain_file.exists())
        drain_data = json.loads(res_drain.stdout)
        self.assertTrue(drain_data["drain"]["active"])
        self.assertEqual(drain_data["verdict"], "GO")

        # --reboot-check reports drain active
        res_chk = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res_chk.returncode, 0, res_chk.stderr + res_chk.stdout)
        self.assertTrue(json.loads(res_chk.stdout)["drain"]["active"])

        # --clear-drain removes drain file (and is idempotent)
        res_clr1 = _run_resume(self._base_args("--clear-drain", "--json"))
        self.assertEqual(res_clr1.returncode, 0, res_clr1.stderr + res_clr1.stdout)
        self.assertFalse(self.drain_file.exists())
        self.assertTrue(json.loads(res_clr1.stdout)["was_active"])

        res_clr2 = _run_resume(self._base_args("--clear-drain", "--json"))
        self.assertEqual(res_clr2.returncode, 0, res_clr2.stderr + res_clr2.stdout)
        self.assertFalse(json.loads(res_clr2.stdout)["was_active"])

        # --reboot-check now reports drain inactive
        res_chk2 = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertFalse(json.loads(res_chk2.stdout)["drain"]["active"])

    def test_drain_waits_for_running_entry_to_finish(self) -> None:
        wl.append_event(
            "dispatch-draining",
            "init",
            delegation_dir=self.delegation_dir,
            lane="codex",
            role="implementer",
            task="finishing up",
            pid=os.getpid(),
            status="running",
        )

        def finish_soon() -> None:
            time.sleep(0.25)
            wl.append_event(
                "dispatch-draining",
                "status",
                delegation_dir=self.delegation_dir,
                status="done",
                reason="drained",
            )

        t = threading.Thread(target=finish_soon, daemon=True)
        t.start()
        res = _run_resume(self._base_args("--drain", "--drain-wait-secs", "5", "--json"))
        t.join(timeout=5)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        data = json.loads(res.stdout)
        self.assertEqual(data["verdict"], "GO")
        self.assertTrue(data["drain"]["active"])

    def test_default_aq_resume_backwards_compatible(self) -> None:
        res = _run_resume([])
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("SESSION RESUME SIGNAL", res.stdout)

    def test_nogo_when_ledger_dir_unreadable(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root bypasses chmod 000")
        wl.append_event(
            "dispatch-hidden-running",
            "init",
            delegation_dir=self.delegation_dir,
            lane="codex",
            role="implementer",
            task="in-flight work",
            pid=os.getpid(),
            status="running",
        )
        ledger_dir = self.delegation_dir / "ledger"
        os.chmod(ledger_dir, 0o000)
        try:
            res = _run_resume(self._base_args("--reboot-check", "--json"))
        finally:
            os.chmod(ledger_dir, 0o700)
        self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
        data = json.loads(res.stdout)
        self.assertEqual(data["verdict"], "NO-GO")
        self.assertFalse(data["ready"])
        self.assertIn("ledger_unreadable", [b["category"] for b in data["blockers"]])

    def test_drain_flag_blocks_aq_land(self) -> None:
        _, wt = self._init_git_worktree_with_remote("feat-drain-land")
        res_drain = _run_resume(self._base_args("--drain", "--drain-wait-secs", "0", "--json"))
        self.assertEqual(res_drain.returncode, 0, res_drain.stderr + res_drain.stdout)
        self.assertTrue(self.drain_file.exists())

        res_land = subprocess.run(
            [sys.executable, str(AQ_LAND), "--worktree", str(wt)],
            capture_output=True,
            text=True,
            timeout=30,
            env=_clean_env({
                "AQ_DRAIN_FILE": str(self.drain_file),
                "AQ_LAND_STATE_DIR": str(self.tmp / "land-state"),
            }),
        )
        self.assertNotEqual(res_land.returncode, 0, res_land.stderr + res_land.stdout)
        self.assertIn("STOP drain:", res_land.stderr)
        self.assertIn("refusing to start new landing step", res_land.stderr)

    def test_db_job_nogo_omits_cmdline_and_credentials(self) -> None:
        proc = subprocess.Popen(
            ["pg_dump", "-c", "import time; time.sleep(30)", "postgresql://user:secretpass@host/db"],
            executable=sys.executable,
        )
        try:
            res = _run_resume(
                self._base_args("--reboot-check", "--json"),
                extra_env={"AQ_REBOOT_SKIP_SYSTEM_PROBES": "0"},
            )
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
        self.assertNotIn("secretpass", res.stdout)
        self.assertNotIn("cmdline", res.stdout)
        data = json.loads(res.stdout)
        self.assertEqual(data["verdict"], "NO-GO")
        self.assertIn("db_job", [b["category"] for b in data["blockers"]])
        matched = [j for j in data["checks"]["db_jobs"] if j.get("pid") == proc.pid]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["name"], "pg_dump")
        self.assertNotIn("cmdline", matched[0])

    def test_go_when_branch_tracking_origin_main_pushed_without_u(self) -> None:
        _, wt = self._init_git_worktree_with_remote("feat-push-no-u")
        self.assertEqual(_git(wt, "rev-parse", "--abbrev-ref", "@{upstream}"), "origin/main")

        (wt / "work.txt").write_text("pushed without -u\n", encoding="utf-8")
        _git(wt, "add", "work.txt")
        _git(wt, "commit", "-m", "feat(test): commit on branch tracking origin/main")

        res_nogo = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res_nogo.returncode, 1, res_nogo.stderr + res_nogo.stdout)
        self.assertIn("worktree_unpushed", [b["category"] for b in json.loads(res_nogo.stdout)["blockers"]])

        # Push to origin/<branch> without -u (upstream stays origin/main)
        _git(wt, "push", "origin", "feat/test-branch")
        self.assertEqual(_git(wt, "rev-parse", "--abbrev-ref", "@{upstream}"), "origin/main")

        res_go = _run_resume(self._base_args("--reboot-check", "--json"))
        self.assertEqual(res_go.returncode, 0, res_go.stderr + res_go.stdout)
        self.assertEqual(json.loads(res_go.stdout)["verdict"], "GO")


if __name__ == "__main__":
    unittest.main()
