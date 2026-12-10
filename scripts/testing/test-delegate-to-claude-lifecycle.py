#!/usr/bin/env python3
"""Lifecycle + admission-control checks for delegate-to-claude (stub provider)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class DelegateClaudeLifecycleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name) / "repo"
        lib = self.repo / "scripts/ai/lib"
        lib.mkdir(parents=True)
        (self.repo / "config").mkdir()
        (self.repo / ".agents/delegation/outputs").mkdir(parents=True)
        self.wrapper = self.repo / "scripts/ai/delegate-to-claude"
        shutil.copy2(ROOT / "scripts/ai/delegate-to-claude", self.wrapper)
        shutil.copy2(ROOT / "scripts/ai/lib/claude-background-worker.sh", lib)
        for name in ("registry-update.py", "task_registry.py", "dispatch_evidence.py", "pgroup.sh"):
            shutil.copy2(ROOT / "scripts/ai/lib" / name, lib)
        shutil.copy2(ROOT / "config/model-coordinator.json", self.repo / "config")
        # Egress gate fails closed without its tool and config.
        shutil.copy2(ROOT / "config/remote-lane-egress.json", self.repo / "config")
        shutil.copy2(ROOT / "scripts/ai/lib/remote_lane_egress.py", lib)
        (lib / "audit-write.sh").write_text(
            "audit_event_start() { :; }\naudit_event_end() { :; }\naudit_save_session() { :; }\n")
        (lib / "harness-grounding.sh").write_text("harness_grounding() { :; }\n")
        (lib / "audit-post.sh").write_text("exit 0\n")
        self.fake = Path(self.temp.name) / "claude"
        self.fake.write_text(
            "#!/usr/bin/env python3\n"
            "import os, sys, time\n"
            "time.sleep(float(os.environ.get('FAKE_SLEEP', '0')))\n"
            "def publish(path, text):\n"
            "    open(path + '.tmp', 'w').write(text)\n"
            "    os.replace(path + '.tmp', path)\n"
            "if os.environ.get('FAKE_CHILDFILE'):\n"
            "    import signal, subprocess\n"
            "    def on_term(*_):\n"
            "        c = subprocess.Popen(['sleep', '60'])\n"
            "        publish(os.environ['FAKE_CHILDFILE'], str(c.pid))\n"
            "        sys.exit(0)\n"
            "    signal.signal(signal.SIGTERM, on_term)\n"
            "if os.environ.get('FAKE_PIDFILE'):\n"
            "    publish(os.environ['FAKE_PIDFILE'], str(os.getpid()))\n"
            "end = time.time() + 60\n"
            "while os.environ.get('FAKE_GATE') and not os.path.exists(os.environ['FAKE_GATE']) and time.time() < end:\n"
            "    time.sleep(0.05)\n"
            "print('STUB_OUTPUT')\n"
            "sys.exit(int(os.environ.get('FAKE_EXIT', '0')))\n")
        self.fake.chmod(0o755)
        self.env = {
            **os.environ,
            "CLAUDE_BIN": str(self.fake),
            "HOME": self.temp.name,
            "DELEGATE_CLAUDE_HEARTBEAT_S": "1",
        }
        self.procs: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
        self.temp.cleanup()

    def run_wrapper(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.wrapper), *args], cwd=self.repo, env={**self.env, **env},
            text=True, capture_output=True, timeout=30, check=False)

    def spawn(self, *args: str, **env: str) -> subprocess.Popen:
        p = subprocess.Popen(
            [str(self.wrapper), *args], cwd=self.repo, env={**self.env, **env},
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.procs.append(p)
        return p

    def registry(self) -> list[dict]:
        path = self.repo / ".agents/delegation/registry.jsonl"
        if not path.exists():
            return []
        return [json.loads(x) for x in path.read_text().splitlines() if x]

    def wait_for(self, pred, timeout: float = 10.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if pred():
                return True
            time.sleep(0.1)
        return False

    def test_foreground_review_records_output_hash_for_the_receipt_verifier(self) -> None:
        r = self.run_wrapper("--wait", "--role", "review", "--model-tier", "balanced", "--prompt", "rev")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("output hash not recorded", r.stderr)
        row = self.registry()[-1]
        out = self.repo / row["output_file"]
        self.assertEqual(row["output_sha256"], hashlib.sha256(out.read_bytes()).hexdigest())
        self.assertEqual(row["output_bytes"], out.stat().st_size)
        self.assertTrue(row.get("output_recorded_at"))

    # -- defect 1: terminal reconciliation ---------------------------------
    def test_provider_failure_records_terminal_failed_with_exit_code(self) -> None:
        r = self.run_wrapper("--wait", "--prompt", "x", FAKE_EXIT="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.registry()[-1]
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["exit_code"], 1)
        self.assertTrue(row.get("finished_at"))
        self.assertIn("STUB_OUTPUT", r.stdout)

    def test_success_records_done_exit_zero(self) -> None:
        r = self.run_wrapper("--wait", "--prompt", "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.registry()[-1]
        self.assertEqual((row["status"], row["exit_code"]), ("done", 0))

    def test_pid_and_heartbeat_recorded_while_running(self) -> None:
        p = self.spawn("--wait", "--prompt", "x", FAKE_SLEEP="4")
        self.assertTrue(self.wait_for(lambda: self.registry() and self.registry()[-1].get("pid")))
        row = self.registry()[-1]
        self.assertEqual(row["status"], "running")
        self.assertIsInstance(row["pid"], int)
        first = row["heartbeat_at"]
        self.assertTrue(self.wait_for(lambda: self.registry()[-1].get("heartbeat_at") != first, 6))
        p.communicate(timeout=20)
        self.assertEqual(self.registry()[-1]["status"], "done")

    def test_killed_wrapper_still_reconciles_terminal(self) -> None:
        p = self.spawn("--wait", "--prompt", "x", FAKE_SLEEP="30")
        self.assertTrue(self.wait_for(lambda: self.registry() and self.registry()[-1].get("pid")))
        pid = self.registry()[-1]["pid"]
        p.terminate()
        p.communicate(timeout=20)
        row = self.registry()[-1]
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["exit_code"], 143)
        try:
            os.kill(pid, 9)
        except OSError:
            pass

    def test_background_failure_records_terminal(self) -> None:
        r = self.run_wrapper("--prompt", "x", FAKE_EXIT="3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.wait_for(lambda: self.registry()[-1]["status"] != "running"))
        row = self.registry()[-1]
        self.assertEqual((row["status"], row["exit_code"]), ("failed", 3))

    # -- defect 2: admission control ---------------------------------------
    def test_daily_cap_refuses_with_exit_3_and_force_overrides(self) -> None:
        env = {"DELEGATE_CLAUDE_DAILY_DISPATCH_CAP": "2"}
        for _ in range(2):
            self.assertEqual(self.run_wrapper("--wait", "--prompt", "x", **env).returncode, 0)
        r = self.run_wrapper("--wait", "--prompt", "x", **env)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("cap", r.stderr)
        self.assertEqual(len(self.registry()), 2)  # refusal leaves no ghost row
        self.assertEqual(self.run_wrapper("--budget-check-only", **env).returncode, 3)
        forced = self.run_wrapper("--wait", "--prompt", "x", "--force-budget", **env)
        self.assertEqual(forced.returncode, 0, forced.stderr)

    def test_parallel_limit_and_reviewer_floor(self) -> None:
        env = {"DELEGATE_CLAUDE_MAX_PARALLEL": "2", "FAKE_SLEEP": "6"}
        a = self.spawn("--wait", "--prompt", "impl-a", **env)
        self.assertTrue(self.wait_for(lambda: len(self.registry()) == 1))
        # second implementer: only the reserved review slot remains -> refused
        r = self.run_wrapper("--wait", "--prompt", "impl-b", **env)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("slot", r.stderr)
        self.assertEqual(len(self.registry()), 1)
        # reviewer is admitted into the reserved slot
        b = self.spawn("--wait", "--role", "review", "--prompt", "rev", **env)
        self.assertTrue(self.wait_for(lambda: len(self.registry()) == 2))
        # all slots now full: even a reviewer is refused
        r2 = self.run_wrapper("--wait", "--role", "review", "--prompt", "rev2", **env)
        self.assertEqual(r2.returncode, 3, r2.stderr)
        a.communicate(timeout=30)
        b.communicate(timeout=30)
        self.assertTrue(all(x["status"] == "done" for x in self.registry()))
        # slots released after completion
        self.assertEqual(self.run_wrapper("--wait", "--prompt", "again").returncode, 0)

    def test_background_slot_free_once_terminal_row_visible(self) -> None:
        # Default cap leaves ONE implement slot. A terminal registry row must never be visible
        # while the worker (or a heartbeat sleep it spawned) still holds that slot.
        gate = Path(self.temp.name) / "gate"
        env = {"FAKE_GATE": str(gate), "DELEGATE_CLAUDE_HEARTBEAT_S": "30"}  # its sleep outlives the killed heartbeat subshell
        self.assertEqual(self.run_wrapper("--prompt", "first", **env).returncode, 0)
        self.assertTrue(self.wait_for(lambda: len(self.registry()) == 1))
        busy = self.run_wrapper("--prompt", "second", **env)  # provider is held on the gate, so this is deterministic
        self.assertEqual(busy.returncode, 3, busy.stderr)
        self.assertIn("slot", busy.stderr)
        gate.write_text("go")
        self.assertTrue(self.wait_for(lambda: self.registry()[-1]["status"] != "running", timeout=30))
        again = self.run_wrapper("--prompt", "third", DELEGATE_CLAUDE_HEARTBEAT_S="30")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertTrue(self.wait_for(lambda: len(self.registry()) == 2 and self.registry()[-1]["status"] != "running", timeout=30))

    def assert_group_gone(self, pgid: int, provider: int, childfile: Path) -> None:
        """pgid is the group leader the wrapper registered; the fake provider and its late child are checked separately."""
        self.assertTrue(self.wait_for(childfile.exists), "provider TERM handler never spawned its child")
        child = int(childfile.read_text())
        for label, call in (("group", lambda: os.killpg(pgid, 0)), ("provider", lambda: os.kill(provider, 0)),
                            ("child", lambda: os.kill(child, 0))):
            with self.subTest(label), self.assertRaises(ProcessLookupError):
                call()

    def fake_env(self) -> dict[str, str]:
        t = Path(self.temp.name)
        return {"FAKE_GATE": str(t / "gate"), "FAKE_PIDFILE": str(t / "provider.pid"), "FAKE_CHILDFILE": str(t / "child.pid")}

    def test_worker_term_stops_provider_group_before_slot_is_free(self) -> None:
        # The provider spawns a child from its TERM handler: a PID snapshot taken before TERM misses it.
        env = self.fake_env()
        pidfile, childfile = Path(env["FAKE_PIDFILE"]), Path(env["FAKE_CHILDFILE"])
        self.assertEqual(self.run_wrapper("--prompt", "victim", **env).returncode, 0)
        self.assertTrue(self.wait_for(pidfile.exists))
        provider = int(pidfile.read_text())
        # background mode: the group leader is the internal ledger wrapper, not the fake provider
        self.assertTrue(self.wait_for(lambda: self.registry()[-1].get("provider_pid")))
        pgid = self.registry()[-1]["provider_pid"]
        os.kill(self.registry()[-1]["pid"], signal.SIGTERM)
        self.assertTrue(self.wait_for(lambda: self.registry()[-1]["status"] != "running", timeout=30))
        # Terminal row visible => whole group already gone and slot already free.
        self.assert_group_gone(pgid, provider, childfile)
        again = self.run_wrapper("--prompt", "next")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertTrue(self.wait_for(lambda: len(self.registry()) == 2 and self.registry()[-1]["status"] != "running", timeout=30))

    def test_interrupted_wait_run_stops_provider_group_before_slot_is_free(self) -> None:
        env = self.fake_env()
        pidfile, childfile = Path(env["FAKE_PIDFILE"]), Path(env["FAKE_CHILDFILE"])
        p = self.spawn("--wait", "--prompt", "victim", **env)
        self.assertTrue(self.wait_for(pidfile.exists))
        provider = int(pidfile.read_text())
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=30)
        # The wrapper has exited: its provider group must already be gone and the slot free.
        self.assert_group_gone(provider, provider, childfile)
        again = self.run_wrapper("--wait", "--prompt", "next")
        self.assertEqual(again.returncode, 0, again.stderr)

    def slow_setsid_path(self) -> str:
        """PATH with a setsid shim that sleeps before exec for provider launches (not for `nohup` worker launches)."""
        shim_dir = Path(self.temp.name) / "shim"
        shim_dir.mkdir(exist_ok=True)
        real = shutil.which("setsid")
        shim = shim_dir / "setsid"
        shim.write_text(f'#!/bin/sh\ncase "$1" in nohup) exec {real} "$@" ;; esac\nsleep 2\nexec {real} "$@"\n')
        shim.chmod(0o755)
        return f"{shim_dir}:{os.environ['PATH']}"

    def test_term_before_setsid_completes_never_starts_a_provider_background(self) -> None:
        # TERM lands after $child is recorded but before setsid() made the group: no group exists to signal.
        env = {**self.fake_env(), "PATH": self.slow_setsid_path()}
        pidfile = Path(env["FAKE_PIDFILE"])
        self.assertEqual(self.run_wrapper("--prompt", "early", **env).returncode, 0)
        self.assertTrue(self.wait_for(lambda: self.registry() and self.registry()[-1].get("provider_pid")))
        os.kill(self.registry()[-1]["pid"], signal.SIGTERM)
        self.assertTrue(self.wait_for(lambda: self.registry()[-1]["status"] != "running", timeout=30))
        time.sleep(4)  # longer than the shim delay plus provider start
        self.assertFalse(pidfile.exists(), "provider started after the cancelled worker reported terminal")
        self.assertEqual(self.run_wrapper("--prompt", "next").returncode, 0)

    def test_term_before_setsid_completes_never_starts_a_provider_wait(self) -> None:
        env = {**self.fake_env(), "PATH": self.slow_setsid_path()}
        pidfile = Path(env["FAKE_PIDFILE"])
        p = self.spawn("--wait", "--prompt", "early", **env)
        self.assertTrue(self.wait_for(lambda: self.registry()))
        time.sleep(0.5)  # inside the shim's sleep
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=30)
        time.sleep(4)
        self.assertFalse(pidfile.exists(), "provider started after the cancelled wrapper exited")
        self.assertEqual(self.run_wrapper("--wait", "--prompt", "next").returncode, 0)

    def test_unresolved_group_cleanup_keeps_slot_and_fails_the_row(self) -> None:
        # kill -s TERM/KILL are made no-ops for the worker (BASH_ENV), so the group cannot be stopped.
        nokill = Path(self.temp.name) / "nokill.sh"
        nokill.write_text('kill() { if [[ "$1" == -s && ( "$2" == TERM || "$2" == KILL ) ]]; then return 0; fi; builtin kill "$@"; }\n')
        env = {**self.fake_env(), "BASH_ENV": str(nokill)}
        pidfile = Path(env["FAKE_PIDFILE"])
        self.assertEqual(self.run_wrapper("--prompt", "stuck", **env).returncode, 0)
        self.assertTrue(self.wait_for(pidfile.exists))
        self.assertTrue(self.wait_for(lambda: self.registry()[-1].get("provider_pid")))
        pgid = self.registry()[-1]["provider_pid"]
        os.kill(self.registry()[-1]["pid"], signal.SIGTERM)
        try:
            self.assertTrue(self.wait_for(lambda: self.registry()[-1]["status"] != "running", timeout=40))
            row = self.registry()[-1]
            self.assertEqual((row["status"], row["terminal_reason"]), ("failed", "cleanup_unresolved"))
            self.assertEqual(row.get("cleanup_unresolved_pgid"), pgid)
            busy = self.run_wrapper("--prompt", "second")
            self.assertEqual(busy.returncode, 3, busy.stderr)  # slot still held by the surviving group
        finally:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.assertTrue(self.wait_for(lambda: self.run_wrapper("--prompt", "third").returncode == 0, timeout=20))


if __name__ == "__main__":
    unittest.main()
