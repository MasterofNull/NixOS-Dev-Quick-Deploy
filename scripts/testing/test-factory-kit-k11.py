#!/usr/bin/env python3
"""Unit tests for software-dev-factory-rollout K11 (check-kit-parity.sh)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE_SCRIPT = REPO_ROOT / "scripts" / "governance" / "tier0.d" / "check-kit-parity.sh"


class TestFactoryKitK11ParityGate(unittest.TestCase):
    def _run_gate(self, root: Path) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["KIT_PARITY_ROOT"] = str(root)
        return subprocess.run(
            ["bash", str(GATE_SCRIPT)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def _make_minimal_repo(self, dst: Path) -> None:
        files_to_copy = [
            "factory/packs/dp1-portable-core-kit.json",
            "factory/factory.yaml",
            "contracts/factory-domain-pack-v1.json",
            "config/semgrep/aq-os-taint.yaml",
            "scripts/ai/aq-factory",
            "scripts/testing/test-factory-domain-packs.py",
        ]
        for rel in files_to_copy:
            src = REPO_ROOT / rel
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
        # Directory layer referenced by dp1-portable-core-kit.json
        (dst / "crates" / "contract-validator").mkdir(parents=True, exist_ok=True)

    def test_gate_passes_on_real_repo(self) -> None:
        self.assertTrue(GATE_SCRIPT.is_file(), f"Missing {GATE_SCRIPT}")
        self.assertTrue(os.access(GATE_SCRIPT, os.X_OK), f"{GATE_SCRIPT} must be executable")
        res = self._run_gate(REPO_ROOT)
        self.assertEqual(res.returncode, 0, f"Gate failed on real repo:\n{res.stdout}\n{res.stderr}")
        self.assertIn("[tier0.d/check-kit-parity] PASS", res.stdout)

    def test_gate_fails_on_missing_layer(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            self._make_minimal_repo(tmp)
            pack_file = tmp / "factory/packs/dp1-portable-core-kit.json"
            pack = json.loads(pack_file.read_text(encoding="utf-8"))
            pack["layers"].append("nonexistent/layer/file.yaml")
            pack_file.write_text(json.dumps(pack, indent=2), encoding="utf-8")

            res = self._run_gate(tmp)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("declared layer missing on disk", res.stderr)

    def test_gate_fails_on_schema_violation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            self._make_minimal_repo(tmp)
            pack_file = tmp / "factory/packs/dp1-portable-core-kit.json"
            pack = json.loads(pack_file.read_text(encoding="utf-8"))
            pack["unexpected_key"] = "disallowed"
            pack["isolation_mode"] = "invalid-mode"
            pack_file.write_text(json.dumps(pack, indent=2), encoding="utf-8")

            res = self._run_gate(tmp)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("disallowed extra keys", res.stderr)
            self.assertIn("isolation_mode", res.stderr)

    def test_gate_fails_on_missing_cli_symbol(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            self._make_minimal_repo(tmp)
            cli = tmp / "scripts/ai/aq-factory"
            text = cli.read_text(encoding="utf-8").replace("def cmd_validate_pack(", "def cmd_removed(")
            cli.write_text(text, encoding="utf-8")

            res = self._run_gate(tmp)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("cmd_validate_pack", res.stderr)


if __name__ == "__main__":
    unittest.main()
