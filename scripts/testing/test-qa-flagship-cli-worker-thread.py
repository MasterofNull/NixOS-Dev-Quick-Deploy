#!/usr/bin/env python3
"""0.6.1 must pass when run from a scheduler worker thread (the process_lifecycle signal
controller needs a main thread, so the check runs the probe as its own process)."""
import os
import shutil
import sys
import tempfile
import threading
import unittest
import uuid
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "testing"))
from harness_qa.phases import phase0  # noqa: E402


class FlagshipCliWorkerThreadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for rel in (
            "scripts/testing/qa-provider-probe.py",
            "scripts/testing/harness_qa/core/process_lifecycle.py",
            "config/qa-provider-probe-policy.json",
        ):
            dest = self.root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dest)
        (self.root / ".agent/qa").mkdir(parents=True)
        (self.root / ".agent/qa").chmod(0o700)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("codex", "qwen", "claude", "pi"):
            exe = self.bin / name
            exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            exe.chmod(0o700)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ctx(self, invocation_id):
        return SimpleNamespace(
            should_run=lambda _layer: True,
            repo_root=self.root,
            qa_invocation_id=invocation_id,
            primary_user_path=f"{self.bin}:{os.environ.get('PATH', '')}",
            primary_home=str(self.root),
        )

    def _run_in_worker(self, ctx):
        box = {}
        worker = threading.Thread(target=lambda: box.update(r=phase0._check_flagship_cli(ctx)))
        worker.start()
        worker.join()
        return box["r"]

    def test_passes_from_worker_thread(self) -> None:
        invocation_id = str(uuid.uuid4())
        results = self._run_in_worker(self._ctx(invocation_id))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status.name.upper(), "PASS", results[0].reason)
        self.assertEqual([d["provider_id"] for d in results[0].details], ["codex", "qwen", "claude", "pi"])
        self.assertEqual({d.get("invocation_id") for d in results[0].details}, {invocation_id})
        artifact = self.root / ".agent/qa/provider-probe-active.json"
        self.assertTrue(artifact.is_file(), "canonical heartbeat artifact missing")
        self.assertIn(invocation_id, artifact.read_text(encoding="utf-8"))

    def test_missing_invocation_id_fails_closed(self) -> None:
        results = self._run_in_worker(self._ctx(None))
        self.assertEqual(results[0].status.name.upper(), "FAIL")

    def _stub_probe(self, body):
        (self.root / "scripts/testing/qa-provider-probe.py").write_text(body, encoding="utf-8")
        return self._run_in_worker(self._ctx(str(uuid.uuid4())))[0]

    def test_crash_before_json_reports_rc_and_stderr(self) -> None:
        r = self._stub_probe("import sys\nsys.stderr.write('unsafe aggregate directory')\nsys.exit(7)\n")
        self.assertEqual(r.status.name.upper(), "FAIL")
        self.assertIn("rc=7", r.reason)
        self.assertIn("unsafe aggregate directory", r.reason)

    def test_non_dict_json_fails(self) -> None:
        r = self._stub_probe("print('[1, 2]')\n")
        self.assertEqual(r.status.name.upper(), "FAIL")
        self.assertIn("list 'results'", r.reason)

    def test_non_list_results_fails(self) -> None:
        r = self._stub_probe("import json\nprint(json.dumps({'results': {'a': 1}}))\n")
        self.assertEqual(r.status.name.upper(), "FAIL")
        self.assertIn("list 'results'", r.reason)

    def test_empty_results_with_nonzero_rc_fails(self) -> None:
        r = self._stub_probe("import json,sys\nprint(json.dumps({'results': []}))\nsys.exit(2)\n")
        self.assertEqual(r.status.name.upper(), "FAIL")
        self.assertIn("rc=2", r.reason)

    def test_empty_results_with_zero_rc_fails_closed(self) -> None:
        r = self._stub_probe("import json\nprint(json.dumps({'results': []}))\n")
        self.assertEqual(r.status.name.upper(), "FAIL")
        self.assertIn("empty 'results'", r.reason)

    def test_timeout_with_long_argv_is_demoted(self) -> None:
        long_root = self.root / ("d" * 120)
        (long_root / "scripts/testing").mkdir(parents=True)
        (long_root / "scripts/testing/qa-provider-probe.py").write_text("", encoding="utf-8")
        ctx = self._ctx(str(uuid.uuid4()))
        ctx.repo_root = long_root

        def boom(*a, **k):
            raise phase0.subprocess.TimeoutExpired(a[0], 230)

        with mock.patch.object(phase0.subprocess, "run", boom):
            r = self._run_in_worker(ctx)[0]
        self.assertEqual(r.status.name.upper(), "FAIL")
        self.assertTrue(phase0._is_timeout_failure(r, []))


if __name__ == "__main__":
    unittest.main()
