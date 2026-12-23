#!/usr/bin/env python3
"""Session-rule enforcement for Claude sessions: usage guard, RSI context-usage adapter, stop gate, session start.

All transcripts are synthetic. Set AQ_SCRIPTS_DIR to a scripts/ai copy (e.g. origin/main's) to prove
the tests fail against the pre-change versions.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = Path(os.environ.get("AQ_SCRIPTS_DIR") or REPO / "scripts" / "ai")


def load_script(name):
    loader = SourceFileLoader(name.replace("-", "_"), str(SCRIPTS / name))
    return _load(loader)


def _load(loader):
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def write_transcript(path, totals, ts=None, error_at=None):
    lines = []
    for i, total in enumerate(totals):
        usage = {"input_tokens": 10, "cache_creation_input_tokens": 90, "cache_read_input_tokens": total - 100,
                 "output_tokens": 5}
        lines.append(json.dumps({"type": "assistant", "timestamp": ts or "2026-12-10T00:00:00Z",
                                 "message": {"id": f"msg_{i}", "usage": usage}}))
    if error_at is not None:
        lines.append(json.dumps({"type": "user", "timestamp": error_at, "message": {"content": [
            {"type": "tool_result", "is_error": True, "content": "boom"}]}}))
    Path(path).write_text("\n".join(lines) + "\n")


BASELINE = 55000  # measured first-request input (system prompt + CLAUDE.md + tools)


def run_hook(name, payload, repo, extra_env=None, timeout=30):
    env = {k: v for k, v in os.environ.items() if not k.startswith("AQ_") and k != "CLAUDE_CODE_ENTRYPOINT"}
    env.update({"CLAUDE_PROJECT_DIR": str(repo), "AQ_STOP_GATE_PROC_ROOT": "/nonexistent", **(extra_env or {})})
    return subprocess.run([sys.executable, str(SCRIPTS / name)], input=json.dumps(payload), capture_output=True,
                          text=True, env=env, timeout=timeout, check=False)


class UsageParse(unittest.TestCase):
    def test_last_request_total_includes_cache(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.jsonl"
            write_transcript(f, [1000, 60000, 245000])
            with f.open("a") as s:  # streamed duplicate of the last id, plus a zero placeholder
                s.write(json.dumps({"message": {"id": "msg_2", "usage": {"input_tokens": 5, "cache_read_input_tokens": 70000}}}) + "\n")
                s.write(json.dumps({"message": {"id": "msg_9", "usage": {"input_tokens": 0}}}) + "\n")
            self.assertEqual(load_script("aq-session-compact").scan_claude_usage(f), 70005)

    def test_unreadable_or_empty_is_unknown(self):
        compact = load_script("aq-session-compact")
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(compact.scan_claude_usage(Path(d) / "missing.jsonl"))
            empty = Path(d) / "e.jsonl"
            empty.write_text("not json\n")
            self.assertIsNone(compact.scan_claude_usage(empty))


class UsageGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.transcript = self.repo / "t.jsonl"
        self.addCleanup(self.tmp.cleanup)

    usage_path = ".agent/collaboration/sessions/s1/session-usage.json"

    def run_guard(self, total, extra_env=None, first=BASELINE):
        if total is not None:
            write_transcript(self.transcript, [first, total])
        return run_hook("aq-hook-usage-guard", {"session_id": "s1", "transcript_path": str(self.transcript),
                                                "hook_event_name": "PostToolUse"}, self.repo, extra_env)

    def test_over_budget_warns_and_writes_usage_record(self):
        r = self.run_guard(245000)
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertIn("/compact", out["additionalContext"])
        self.assertEqual(out["hookEventName"], "PostToolUse")
        record = json.loads(Path(self.repo, self.usage_path).read_text())
        self.assertEqual((record["input_tokens"], record["baseline_input_tokens"]), (245000, BASELINE))
        verdict = load_script("aq-session-compact").verify_usage(record, 50000)
        self.assertEqual(verdict["status"], "handoff_required")

    def test_under_budget_is_silent_but_recorded(self):
        r = self.run_guard(80000)
        self.assertEqual(r.stdout.strip(), "")
        record = json.loads(Path(self.repo, self.usage_path).read_text())
        self.assertEqual(load_script("aq-session-compact").verify_usage(record, 50000)["status"], "within_budget_unverified")

    def test_budget_env_override(self):
        self.assertIn("additionalContext", self.run_guard(80000, {"AQ_CONTEXT_BUDGET_TOKENS": "20000"}).stdout)

    def test_constant_baseline_never_warns(self):
        write_transcript(self.transcript, [BASELINE] * 40)
        r = run_hook("aq-hook-usage-guard", {"session_id": "s1", "transcript_path": str(self.transcript)}, self.repo)
        self.assertEqual(r.stdout.strip(), "")

    def test_growth_to_120k_warns(self):
        write_transcript(self.transcript, [BASELINE] * 3 + [120000])
        r = run_hook("aq-hook-usage-guard", {"session_id": "s1", "transcript_path": str(self.transcript)}, self.repo)
        self.assertIn("above the session baseline", r.stdout)

    def compaction(self, previous, current):
        self.run_guard(previous)
        self.run_guard(current)
        return json.loads(Path(self.repo, self.usage_path).read_text()).get("compaction_observed", False)

    def test_compaction_measured_on_growth_over_baseline(self):
        self.assertTrue(self.compaction(140000, 70000))

    def test_small_drop_is_not_compaction(self):
        self.assertFalse(self.compaction(90000, 85000))
        self.assertFalse(self.compaction(140000, 120000))

    def test_state_is_keyed_by_session(self):
        self.run_guard(80000)
        run_hook("aq-hook-usage-guard", {"session_id": "s2", "transcript_path": str(self.transcript)}, self.repo)
        for sid in ("s1", "s2"):
            self.assertTrue((self.repo / ".agent/collaboration/sessions" / sid / "session-usage.json").is_file())

    def test_unreadable_transcript_notes_unknown_and_exits_zero(self):
        r = run_hook("aq-hook-usage-guard", {"session_id": "s1", "transcript_path": str(self.repo / "nope.jsonl")}, self.repo)
        self.assertEqual(r.returncode, 0)
        self.assertIn("usage unknown", r.stdout)

    def test_garbage_stdin_fails_open(self):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.repo))
        r = subprocess.run([sys.executable, str(SCRIPTS / "aq-hook-usage-guard")], input="{{{", capture_output=True,
                           text=True, env=env, check=False)
        self.assertEqual(r.returncode, 0)

    def test_warning_is_throttled(self):
        self.run_guard(245000)
        self.assertEqual(self.run_guard(245000).stdout.strip(), "")


class ContextUsageAdapter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        spec = importlib.util.spec_from_file_location("rsi_sweep_under_test", SCRIPTS / "lib" / "rsi_sweep.py")
        assert spec is not None and spec.loader is not None
        self.sweep = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(SCRIPTS / "lib"))
        self.addCleanup(sys.path.remove, str(SCRIPTS / "lib"))
        spec.loader.exec_module(self.sweep)
        slug = str(self.sweep._REPO).replace("/", "-")
        self.proj = Path(self.tmp.name) / (slug + "-worktree")
        (self.proj / "sess" / "subagents").mkdir(parents=True)

    def test_flags_growth_stream_including_subagents_not_constant_baseline(self):
        write_transcript(self.proj / "sess" / "subagents" / "agent-a.jsonl", [55000] * 2 + [120000] * 28)
        write_transcript(self.proj / "short.jsonl", [245000] * 5)
        write_transcript(self.proj / "lean.jsonl", [20000] * 40)
        write_transcript(self.proj / "flat55.jsonl", [BASELINE] * 40)
        state, findings, _ = self.sweep.adapter_context_usage(projects_root=self.tmp.name)
        self.assertEqual(state, "findings")
        self.assertEqual([f["subject"] for f in findings], ["context-usage:agent-a"])
        self.assertEqual(findings[0]["severity"], "medium")

    def test_unreadable_transcript_is_unknown_never_ok(self):
        (self.proj / "bad.jsonl").mkdir()  # exists, matches the glob, cannot be opened as a file
        state, findings, _ = self.sweep.adapter_context_usage(projects_root=self.tmp.name)
        self.assertEqual(state, "unknown")
        self.assertEqual(list(findings), [])

    def test_registered_in_default_sweep(self):
        self.assertIn('"context-usage": adapter_context_usage', (SCRIPTS / "lib" / "rsi_sweep.py").read_text())


class StopGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.collab = self.repo / ".agent" / "collaboration"
        self.collab.mkdir(parents=True)
        now = time.time()
        for name, age in (("RESUME.json", 600), ("PULSE.log", 600)):
            (self.collab / name).write_text("x")
            os.utime(self.collab / name, (now - age, now - age))
        self.state = self.collab / "sessions" / "s1"
        self.state.mkdir(parents=True)
        (self.state / "session-start.marker").write_text("{}")  # started "now": both files predate it

    def touch_fresh(self, *paths):
        future = time.time() + 60
        for p in paths:
            Path(p).parent.mkdir(parents=True, exist_ok=True)
            Path(p).write_text("x")
            os.utime(p, (future, future))

    def stop(self, payload=None, env=None):
        return run_hook("aq-hook-stop", payload or {"session_id": "s1"}, self.repo, env)

    def test_blocks_when_stale_with_decision_block(self):
        r = self.stop()
        decision = json.loads(r.stdout)
        self.assertEqual(decision["decision"], "block")
        self.assertIn("RESUME.json", decision["reason"])
        self.assertTrue((self.collab / "memory-seed-pending.json").is_file())

    def test_blocks_only_once_per_session(self):
        self.assertIn("block", self.stop().stdout)
        self.assertNotIn("block", self.stop().stdout)

    def test_passes_when_fresh(self):
        self.touch_fresh(self.collab / "RESUME.json", self.collab / "PULSE.log")
        self.assertNotIn("block", self.stop().stdout)
        self.assertTrue((self.collab / "memory-seed-pending.json").is_file())

    def test_never_blocks_when_stop_hook_active(self):
        self.assertNotIn("block", self.stop({"session_id": "s1", "stop_hook_active": True}).stdout)

    def test_kill_switch(self):
        r = self.stop(env={"AQ_STOP_GATE": "0"})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, ""))

    def test_tool_errors_require_issues_backlog(self):
        self.touch_fresh(self.collab / "RESUME.json", self.collab / "PULSE.log")
        transcript = self.repo / "t.jsonl"
        write_transcript(transcript, [1000], error_at="2099-01-01T00:00:00Z")
        r = self.stop({"session_id": "s1", "transcript_path": str(transcript)})
        self.assertIn("issues-backlog.md", json.loads(r.stdout)["reason"])

    def test_worktree_session_reads_main_checkout_files(self):
        main = Path(self.tmp.name) / "main"
        wt = Path(self.tmp.name) / "wt"
        main.mkdir()
        git = ["git", "-C", str(main), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(git + ["init", "-q", "-b", "main"], check=True)
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "x"], check=True)
        subprocess.run(git + ["worktree", "add", "-q", str(wt)], check=True)
        mcollab = main / ".agent" / "collaboration"
        self.touch_fresh(mcollab / "RESUME.json", mcollab / "PULSE.log")  # gitignored: only in the main checkout
        state = wt / ".agent" / "collaboration" / "sessions" / "s1"
        state.mkdir(parents=True)
        (state / "session-start.marker").write_text("{}")
        r = run_hook("aq-hook-stop", {"session_id": "s1"}, wt)
        self.assertNotIn("block", r.stdout)
        os.utime(mcollab / "PULSE.log", (time.time() - 600, time.time() - 600))  # now stale: the same session must block
        self.assertIn("PULSE.log", json.loads(run_hook("aq-hook-stop", {"session_id": "s1"}, wt).stdout)["reason"])

    def test_sessions_do_not_share_the_marker(self):
        r = run_hook("aq-hook-stop", {"session_id": "other"}, self.repo)
        self.assertEqual(r.stdout.strip(), "")  # no marker for that session: fail open, s1's marker untouched

    def test_headless_entrypoint_allows(self):
        for entry in ("sdk-cli", "sdk-py"):
            self.assertEqual(self.stop(env={"CLAUDE_CODE_ENTRYPOINT": entry}).stdout.strip(), "")

    def test_non_sdk_entrypoint_still_blocks(self):
        self.assertIn("block", self.stop(env={"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}).stdout)

    def test_interactive_entrypoint_still_blocks(self):
        self.assertIn("block", self.stop(env={"CLAUDE_CODE_ENTRYPOINT": "cli"}).stdout)

    def test_parent_argv_print_flag_allows(self):
        root = self.repo / "fakeproc"
        for pid, argv, ppid in ((os.getpid(), "python3\0x", 77), (77, "claude\0-p\0hi", 1)):
            (root / str(pid)).mkdir(parents=True)
            (root / str(pid) / "cmdline").write_bytes(argv.encode())
            (root / str(pid) / "status").write_text(f"PPid:\t{ppid}\n")
        self.assertEqual(self.stop(env={"AQ_STOP_GATE_PROC_ROOT": str(root)}).stdout.strip(), "")

    def test_headless_delegate_exports_kill_switch(self):
        self.assertIn("export AQ_STOP_GATE=0", (SCRIPTS / "delegate-to-claude").read_text())

    def test_fails_open_without_marker(self):
        (self.state / "session-start.marker").unlink()
        self.assertEqual(self.stop().stdout.strip(), "")


class SessionStart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        (self.repo / ".agent" / "collaboration").mkdir(parents=True)
        (self.repo / ".agent" / "WORKFLOW-CANON.md").touch()
        (self.repo / "scripts" / "ai").mkdir(parents=True)
        (self.repo / "scripts" / "ai" / "aq-session-start").touch()

    def fake_bin(self, body):
        p = self.repo / "fake-session-start"
        p.write_text("#!/usr/bin/env bash\n" + body + "\n")
        p.chmod(0o755)
        return {"AQ_SESSION_START_BIN": str(p)}

    def start(self, env):
        return run_hook("aq-hook-session-start", {"session_id": "s1", "source": "startup"}, self.repo, env)

    def test_writes_marker_and_caps_hydration_output(self):
        r = self.start(self.fake_bin("head -c 20000 /dev/zero | tr '\\0' 'x'"))
        self.assertTrue((self.repo / ".agent/collaboration/sessions/s1/session-start.marker").is_file())
        self.assertLessEqual(len(r.stdout), 1700)
        self.assertIn("x" * 100, r.stdout)

    def marker_after(self, source):
        marker = self.repo / ".agent/collaboration/sessions/s1/session-start.marker"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("orig")
        run_hook("aq-hook-session-start", {"session_id": "s1", "source": source}, self.repo, self.fake_bin("true"))
        return marker.read_text()

    def test_marker_not_overwritten_on_compact_or_resume(self):
        for source in ("compact", "resume"):
            self.assertEqual(self.marker_after(source), "orig")

    def test_marker_rewritten_on_startup_and_clear(self):
        for source in ("startup", "clear"):
            self.assertNotEqual(self.marker_after(source), "orig")

    def test_hydration_timeout_is_bounded_and_fail_open(self):
        env = self.fake_bin("sleep 30")
        env["AQ_SESSION_START_TIMEOUT_S"] = "1"
        t0 = time.time()
        r = self.start(env)
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(r.returncode, 0)
        self.assertIn("timed out", r.stdout)
        self.assertTrue((self.repo / ".agent/collaboration/sessions/s1/session-start.marker").is_file())

    def test_prints_catchup_queue_head_only(self):
        (self.repo / ".agent/collaboration/AGENT-CATCHUP-QUEUE.md").write_text("\n".join(f"line{i}" for i in range(40)))
        out = self.start(self.fake_bin("true")).stdout
        self.assertIn("line9", out)
        self.assertNotIn("line10", out)


if __name__ == "__main__":
    unittest.main()
