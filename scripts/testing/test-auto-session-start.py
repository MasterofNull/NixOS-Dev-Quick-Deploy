#!/usr/bin/env python3
"""aq-session-start runs automatically (detached) at interactive session start."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "scripts/ai/aq-hook-session-start"


def wait_for(path, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if path.exists() and path.read_text().strip():
            return True
        time.sleep(0.05)
    return False



# CI test runners (scripts/governance/sweep-tests.py) export AQ_DELEGATION_DIR; any of
# these makes aq-hook-session-start treat itself as a delegate and skip brief/spawn.
_DELEGATE_KEYS = {"AQ_DELEGATION_DIR", "AQ_INSTANCE_LANE", "AQ_STOP_GATE"}


def hermetic_env(base):
    return {k: v for k, v in base.items()
            if not k.startswith("AQ_DELEGATE_") and k not in _DELEGATE_KEYS}

class AutoSessionStart(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / ".agent/collaboration").mkdir(parents=True)
        (self.tmp / ".agent/collaboration/RESUME.json").write_text(
            json.dumps({"current_objective": "obj-x", "phase": "p", "resume_hint": "h"}))
        (self.tmp / ".agent/WORKFLOW-CANON.md").touch()
        (self.tmp / "scripts/ai").mkdir(parents=True)
        (self.tmp / "scripts/ai/aq-session-start").touch()
        self.calls = self.tmp / "calls"
        self.stub = self.tmp / "stub"
        self.stub.write_text(f'#!/bin/sh\nsleep 3\necho "$@ agent=$AQ_AGENT_NAME" >> "{self.calls}"\n')
        self.stub.chmod(0o755)

    def run_hook(self, args=(), payload="", **extra):
        env = hermetic_env(os.environ)
        env.update(CLAUDE_PROJECT_DIR=str(self.tmp), AQ_SESSION_START_BIN=str(self.stub),
                   AQ_USAGE_TELEMETRY="0")
        env.update(extra)
        t = time.time()
        r = subprocess.run(["python3", str(HOOK), *args], input=payload,
                           check=False, capture_output=True, text=True, env=env, timeout=10)
        return r, time.time() - t

    def test_detached_within_cap_with_objective_task(self):
        r, dt = self.run_hook()
        self.assertEqual(r.returncode, 0)
        self.assertLess(dt, 2.0)  # stub sleeps 3 s: hook must not wait for it
        self.assertIn("Active Objective: obj-x", r.stdout)
        self.assertTrue(wait_for(self.calls, 8))
        self.assertIn("--task obj-x", self.calls.read_text())

    def test_launcher_uses_one_refresh_path_per_agent(self):
        scripts = self.tmp / "scripts/ai"
        scripts.mkdir(parents=True, exist_ok=True)
        launcher = scripts / "aq-agent-launcher"
        shutil.copyfile(ROOT / "scripts/ai/aq-agent-launcher", launcher)
        hook = scripts / HOOK.name
        hook.write_text(
            "import sys\n"
            "if '--print-brief' not in sys.argv:\n"
            f"    with open({str(self.calls)!r}, 'a') as calls:\n"
            "        print('launcher' if '--spawn-only' in sys.argv else 'session hook', file=calls)\n"
        )
        claude = scripts / "claude"
        # Emulate Claude invoking the registered hook for startup and resume.
        claude.write_text(f'#!/bin/sh\nexec python3 "{hook}"\n')
        claude.chmod(0o755)
        chat = scripts / "aq-chat"
        chat.write_text("#!/bin/sh\nexit 0\n")
        chat.chmod(0o755)
        env = dict(os.environ, HOME=str(self.tmp), CLAUDE_PROJECT_DIR=str(self.tmp))
        for action in ("new", "resume"):
            for agent, expected in (("claude", "session hook"), ("local", "launcher")):
                with self.subTest(action=action, agent=agent):
                    self.calls.write_text("")
                    r = subprocess.run(["bash", str(launcher), agent, action], input="",
                                       check=False, capture_output=True, text=True, env=env, timeout=10)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(self.calls.read_text().splitlines(), [expected])

    def test_missing_resume_uses_generic_task(self):
        (self.tmp / ".agent/collaboration/RESUME.json").unlink()
        r, _ = self.run_hook()
        self.assertEqual(r.returncode, 0)
        self.assertTrue(wait_for(self.calls, 8))
        self.assertIn("--task interactive session start (auto)", self.calls.read_text())

    def test_failing_binary_never_fails_hook(self):
        r, _ = self.run_hook(AQ_SESSION_START_BIN=str(self.tmp / "missing"))
        self.assertEqual(r.returncode, 0)

    def test_delegate_and_kill_switch_skip(self):
        delegates = (
            {"AQ_DELEGATE_HANDBACK": "1"},
            {"AQ_DELEGATION_DIR": str(self.tmp / "delegation")},
            {"AQ_INSTANCE_LANE": "claude"},
            {"AQ_STOP_GATE": "0"},
            {"AQ_SESSION_START_AUTO": "0"},
        )
        for extra in delegates:
            r, _ = self.run_hook(**extra)
            self.assertEqual(r.returncode, 0)
            time.sleep(4)
            self.assertFalse(self.calls.exists(), extra)

    def test_real_claude_session_payload_hydrates_and_refreshes(self):
        payload = json.dumps({"session_id": "claude-real-session", "source": "startup"})
        r, _ = self.run_hook(payload=payload)
        self.assertEqual(r.returncode, 0)
        self.assertTrue((self.tmp / ".agent/collaboration/sessions/claude-real-session/session-start.marker").exists())
        end = time.time() + 8
        while time.time() < end and (not self.calls.exists() or len(self.calls.read_text().splitlines()) < 2):
            time.sleep(0.05)
        calls = self.calls.read_text()
        self.assertIn("--no-write", calls)  # synchronous hydration
        self.assertGreaterEqual(len(calls.splitlines()), 2)  # detached refresh also ran

    def test_launcher_spawns_via_hook(self):
        scripts = self.tmp / "scripts/ai"
        scripts.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "scripts/ai/aq-agent-launcher", scripts / "aq-agent-launcher")
        shutil.copyfile(HOOK, scripts / "aq-hook-session-start")
        chat = scripts / "aq-chat"
        chat.write_text("#!/bin/sh\ntrue\n")
        chat.chmod(0o755)
        env = dict(os.environ, HOME=str(self.tmp), CLAUDE_PROJECT_DIR=str(self.tmp),
                   AQ_SESSION_START_BIN=str(self.stub), AQ_USAGE_TELEMETRY="0",
                   PATH=str(scripts) + os.pathsep + os.environ["PATH"])
        env = hermetic_env(env)
        r = subprocess.run(["bash", str(scripts / "aq-agent-launcher"), "local", "new"],
                           input="", check=False, capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(wait_for(self.calls, 8))
        self.assertIn("--task obj-x", self.calls.read_text())

    def brief_path(self):
        d = self.tmp / ".agents/scratchpad"
        d.mkdir(parents=True, exist_ok=True)
        return d / "session-start-brief.txt"

    def test_cached_brief_printed_bounded_with_age(self):
        b = self.brief_path()
        b.write_text("\n".join(f"line{i} " + "x" * 200 for i in range(100)))
        old = time.time() - 12 * 60
        os.utime(b, (old, old))
        r, _ = self.run_hook()
        self.assertIn("[session-start brief, 12m old]", r.stdout)
        body = r.stdout.split("\n", 1)[1].split("[SessionStart]")[0].strip()
        self.assertLessEqual(len(body.encode()), 3000)
        self.assertLessEqual(len(body.splitlines()), 40)
        self.assertIn("line0", r.stdout)

    def test_stale_brief_not_printed(self):
        b = self.brief_path()
        b.write_text("secret-stale")
        old = time.time() - 25 * 3600
        os.utime(b, (old, old))
        r, _ = self.run_hook()
        self.assertNotIn("secret-stale", r.stdout)

    def test_launcher_prints_cached_brief(self):
        b = self.brief_path()
        b.write_text("cached-launcher-brief")
        scripts = self.tmp / "scripts/ai"
        scripts.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "scripts/ai/aq-agent-launcher", scripts / "aq-agent-launcher")
        shutil.copyfile(HOOK, scripts / "aq-hook-session-start")
        chat = scripts / "aq-chat"
        chat.write_text("#!/bin/sh\ntrue\n")
        chat.chmod(0o755)
        env = hermetic_env(os.environ)
        env.update(HOME=str(self.tmp), CLAUDE_PROJECT_DIR=str(self.tmp), AQ_SESSION_START_AUTO="0",
                   AQ_USAGE_TELEMETRY="0", PATH=str(scripts) + os.pathsep + os.environ["PATH"])
        r = subprocess.run(["bash", str(scripts / "aq-agent-launcher"), "local", "new"],
                           input="", check=False, capture_output=True, text=True, env=env, timeout=10)
        self.assertIn("cached-launcher-brief", r.stdout)

    def test_launcher_login_and_shell_do_not_start_session(self):
        scripts = self.tmp / "scripts/ai"
        scripts.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "scripts/ai/aq-agent-launcher", scripts / "aq-agent-launcher")
        shutil.copyfile(HOOK, scripts / "aq-hook-session-start")
        shell = self.tmp / "shell"
        shell.write_text("#!/bin/sh\nexit 0\n")
        shell.chmod(0o755)
        env = hermetic_env(os.environ)
        env.update(HOME=str(self.tmp), CLAUDE_PROJECT_DIR=str(self.tmp),
                   AQ_SESSION_START_BIN=str(self.stub), AQ_USAGE_TELEMETRY="0",
                   SHELL=str(shell), PATH=str(scripts) + os.pathsep + os.environ["PATH"])
        r = subprocess.run(["bash", str(scripts / "aq-agent-launcher"), "local", "prompt"],
                           input="4m3q", check=False, capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Initiating sign-in", r.stdout)
        self.assertIn("Spawning dev shell", r.stdout)
        self.assertFalse(wait_for(self.calls, 5), "Login or shell started a session refresh")

    def test_refresh_writes_brief_and_failure_keeps_last_good(self):
        b = self.brief_path()
        ok = self.tmp / "ok"
        ok.write_text('#!/bin/sh\necho fresh-brief\n')
        ok.chmod(0o755)
        self.run_hook(AQ_SESSION_START_BIN=str(ok))
        end = time.time() + 8
        while time.time() < end and not (b.exists() and "fresh-brief" in b.read_text()):
            time.sleep(0.05)
        self.assertEqual(b.read_text().strip(), "fresh-brief")
        bad = self.tmp / "bad"
        bad.write_text('#!/bin/sh\necho garbage\nexit 1\n')
        bad.chmod(0o755)
        self.run_hook(AQ_SESSION_START_BIN=str(bad))
        time.sleep(1.5)
        self.assertEqual(b.read_text().strip(), "fresh-brief")
        self.assertEqual([p.name for p in b.parent.glob("*.tmp")], [])

    def test_event_recorded_in_usage_ledger(self):
        ledger = self.tmp / "ledger.jsonl"
        env = dict(os.environ, AQ_USAGE_LEDGER=str(ledger), AQ_AGENT_NAME="claude",
                   HYBRID_COORDINATOR_URL="http://127.0.0.1:9")
        subprocess.run([str(ROOT / "scripts/ai/aq-session-start"), "--task", "t", "--no-write", "--machine"],
                       check=False, capture_output=True, text=True, env=env, timeout=120)
        rec = json.loads(ledger.read_text().splitlines()[0])
        self.assertEqual(rec["command"], "session-start")
        self.assertEqual(rec["agent"], "claude")


if __name__ == "__main__":
    unittest.main()
