#!/usr/bin/env python3
"""Prove tier0.d/check-gate-canaries.sh itself can fail (and passes on a valid set).

Each case builds a throwaway repo layout under a temp dir and points the meta-check at it via
GATE_CANARY_REPO; the real repo is never modified.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
META = REPO / "scripts" / "governance" / "tier0.d" / "check-gate-canaries.sh"
GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_PREFIX",
            "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES")
GOOD_REASON = "Needs a live external service that no hermetic fixture can provide here."


def make_repo(root: Path, checks: dict[str, str], canaries: dict[str, str], entries: list[dict]) -> None:
    tier0 = root / "scripts" / "governance" / "tier0.d"
    tier0.mkdir(parents=True)
    for name, body in checks.items():
        (tier0 / name).write_text(f"#!/usr/bin/env bash\n{body}\n")
    for rel, body in canaries.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"#!/usr/bin/env bash\n{body}\n")
    (root / "config").mkdir()
    (root / "config" / "gate-canaries.json").write_text(json.dumps({"version": 1, "entries": entries}))


def run_meta(root: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    env["GATE_CANARY_REPO"] = str(root)
    env.pop("GATE_CANARY_MANIFEST", None)
    return subprocess.run(["bash", str(META)], env=env, capture_output=True, text=True, timeout=120)


# A canary for a check: exits 0 only if the check FAILED (non-zero), like the real canaries.
FAIL_EXPECTING_CANARY = 'if bash "$(dirname "$0")/../../governance/tier0.d/%s" >/dev/null 2>&1; then echo "check did not fail" >&2; exit 1; fi; exit 0'


class GateCanaryMetaCheck(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="gate-canary-meta.")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _valid_layout(self, extra_checks: dict[str, str] | None = None, entries_extra: list[dict] | None = None):
        checks = {"check-real.sh": "exit 1"}
        checks.update(extra_checks or {})
        canaries = {"scripts/testing/gate-canaries/check-real.sh": FAIL_EXPECTING_CANARY % "check-real.sh"}
        entries = [{"check": "check-real.sh", "canary": "scripts/testing/gate-canaries/check-real.sh"}]
        entries += entries_extra or []
        make_repo(self.root, checks, canaries, entries)

    def test_valid_set_passes(self) -> None:
        self._valid_layout(
            extra_checks={"check-warn-only.sh": "exit 0"},
            entries_extra=[{"check": "check-warn-only.sh", "exempt": GOOD_REASON}],
        )
        r = run_meta(self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 canaried", r.stdout)

    def test_missing_entry_fails(self) -> None:
        self._valid_layout(extra_checks={"check-unlisted.sh": "exit 1"})
        r = run_meta(self.root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("check-unlisted.sh has no entry", r.stderr)

    def test_always_passing_check_fails(self) -> None:
        # The check under canary is a stub `exit 0`: the canary must exit non-zero, so the meta-check fails.
        make_repo(
            self.root,
            {"check-stub.sh": "exit 0"},
            {"scripts/testing/gate-canaries/check-stub.sh": FAIL_EXPECTING_CANARY % "check-stub.sh"},
            [{"check": "check-stub.sh", "canary": "scripts/testing/gate-canaries/check-stub.sh"}],
        )
        r = run_meta(self.root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("canary for check-stub.sh failed", r.stderr)

    def test_blank_or_generic_exemption_fails(self) -> None:
        for reason in ("", "   ", "n/a", "TODO", "cannot test"):
            with self.subTest(reason=reason):
                make_repo_dir = self.root / f"r-{abs(hash(reason))}"
                make_repo_dir.mkdir()
                make_repo(make_repo_dir, {"check-x.sh": "exit 0"}, {}, [{"check": "check-x.sh", "exempt": reason}])
                r = run_meta(make_repo_dir)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("blank or generic", r.stderr)

    def test_entry_for_missing_check_or_canary_fails(self) -> None:
        self._valid_layout(entries_extra=[
            {"check": "check-ghost.sh", "exempt": GOOD_REASON},
            {"check": "check-real.sh", "canary": "scripts/testing/gate-canaries/nope.sh"},
        ])
        r = run_meta(self.root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("check-ghost.sh", r.stderr)

    def test_real_repo_manifest_is_loadable(self) -> None:
        doc = json.loads((REPO / "config" / "gate-canaries.json").read_text())
        self.assertTrue(doc["entries"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
