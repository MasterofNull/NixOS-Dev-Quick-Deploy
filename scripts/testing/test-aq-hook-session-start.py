#!/usr/bin/env python3
"""Regression: repo-boundary guard and Gemini output of aq-hook-session-start."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[2] / "scripts/ai/aq-hook-session-start"
DROP = ("AQ_DELEGATE_", "AQ_DELEGATION_DIR", "AQ_INSTANCE_LANE", "AQ_STOP_GATE",
        "AQ_HOOK_FORMAT", "CLAUDE_PROJECT_DIR", "GEMINI_PROJECT_DIR")


class SessionStartHook(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        (self.repo / ".git").mkdir()

    def run_hook(self, args=(), cwd=None, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith(DROP)}
        base.update(AQ_USAGE_TELEMETRY="0", AQ_SESSION_START_AUTO="0", AQ_SESSION_START_HYDRATE="0")
        base.update(env)
        payload = {"session_id": "s1", "source": "startup", "cwd": str(cwd or self.repo)}
        return subprocess.run([sys.executable, str(HOOK), *args], input=json.dumps(payload), cwd=self.repo,
                              env=base, check=False, capture_output=True, text=True, timeout=10)

    def harness(self):
        collab = self.repo / ".agent/collaboration"
        collab.mkdir(parents=True)
        (self.repo / ".agent/WORKFLOW-CANON.md").touch()
        (self.repo / "scripts/ai").mkdir(parents=True)
        (self.repo / "scripts/ai/aq-session-start").touch()
        (collab / "RESUME.json").write_text(json.dumps({"current_objective": "obj-x"}))

    def test_unrelated_repo_is_silent_and_untouched(self):
        cases = [((), {}), (("--format", "gemini"), {"GEMINI_PROJECT_DIR": str(self.repo)}),
                 (("--spawn-only",), {"AQ_SESSION_START_AUTO": "1"}),
                 (("--print-brief",), {"CLAUDE_PROJECT_DIR": str(self.repo)})]
        for args, env in cases:
            r = self.run_hook(args, **env)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), args)
            self.assertEqual([p.name for p in self.repo.iterdir()], [".git"], args)

    def test_single_marker_is_not_a_harness(self):
        for marker in (".agent/WORKFLOW-CANON.md", "scripts/ai/aq-session-start"):
            path = self.repo / marker
            path.parent.mkdir(parents=True)
            path.touch()
            before = sorted(self.repo.rglob("*"))
            r = self.run_hook()
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), marker)
            self.assertEqual(sorted(self.repo.rglob("*")), before, marker)
            path.unlink()

    def test_subdirectory_of_harness_resolves_to_root(self):
        self.harness()
        sub = self.repo / "nix/home"
        sub.mkdir(parents=True)
        self.assertIn("obj-x", self.run_hook(cwd=sub).stdout)
        self.assertFalse((sub / ".agent").exists())

    def test_gemini_format_is_single_json_object(self):
        self.harness()
        for args, env in ((("--format", "gemini"), {}), ((), {"AQ_HOOK_FORMAT": "gemini"})):
            out = json.loads(self.run_hook(args, **env).stdout)
            self.assertIn("obj-x", out["hookSpecificOutput"]["additionalContext"])


if __name__ == "__main__":
    unittest.main()
