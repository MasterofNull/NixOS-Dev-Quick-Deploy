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
        results = self._run_in_worker(self._ctx(str(uuid.uuid4())))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status.name.upper(), "PASS", results[0].description)
        self.assertEqual([d["provider_id"] for d in results[0].details], ["codex", "qwen", "claude", "pi"])

    def test_missing_invocation_id_fails_closed(self) -> None:
        results = self._run_in_worker(self._ctx(None))
        self.assertEqual(results[0].status.name.upper(), "FAIL")


if __name__ == "__main__":
    unittest.main()
