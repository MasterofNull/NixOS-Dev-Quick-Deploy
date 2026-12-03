#!/usr/bin/env python3
"""Regression: fs-integrity-check must not flag unrelated journal lines.

Root cause (2026-12-03): the bare patterns `status=4` and `status=1/FAILURE`
matched `status=401 ... invalid_api_key` and any failing unit, producing a false
CRITICAL + offline-e2fsck recommendation on a clean root filesystem.

FS_INTEGRITY_SCRIPT overrides the script under test (to prove fail-before).
"""

import os
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = Path(os.environ.get("FS_INTEGRITY_SCRIPT", REPO_ROOT / "scripts" / "health" / "fs-integrity-check.sh"))


def run_check(text: str):
    env = {"PATH": os.environ["PATH"], "FS_INTEGRITY_LOG_TEXT": text, "ROOT_UUID_OVERRIDE": "1111-2222"}
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)


class TestFsIntegrityFalsePositive(unittest.TestCase):
    def assert_clean(self, text):
        r = run_check(text)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def assert_flagged(self, text):
        r = run_check(text)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("matched:", r.stdout)
        return r

    def test_aidb_status_401_not_flagged(self):
        self.assert_clean(
            'Dec 03 host hybrid[1]: aidb_hint_feedback_record_failed status=401 body={"detail":"invalid_api_key"}'
        )

    def test_generic_unit_failure_not_flagged(self):
        self.assert_clean("Dec 03 host systemd[1]: foo.service: Main process exited, code=exited, status=1/FAILURE")

    def test_fsck_unit_failure_flagged(self):
        r = self.assert_flagged(
            "Dec 03 host systemd[1]: systemd-fsck@dev-sda1.service: Main process exited, code=exited, status=4/NOPERMISSION"
        )
        self.assertIn("systemd-fsck@", r.stdout)

    def test_fsck_unit_status_1_flagged(self):
        self.assert_flagged("systemd[1]: File System Check on /dev/sda1: Main process exited, status=1/FAILURE")

    def test_ext4_error_flagged(self):
        self.assert_flagged("Dec 03 host kernel: EXT4-fs error (device sda2): ext4_lookup:1855: inode #2: comm x")

    def test_emergency_mode_flagged(self):
        self.assert_flagged("Dec 03 host systemd[1]: You are in emergency mode.")

    def test_matched_lines_capped_and_truncated(self):
        text = "\n".join(f"kernel: EXT4-fs error {i} " + "x" * 400 for i in range(9))
        r = self.assert_flagged(text)
        lines = [l for l in r.stdout.splitlines() if "matched:" in l]
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(len(l) < 260 for l in lines))


if __name__ == "__main__":
    unittest.main()
