#!/usr/bin/env python3
"""
scripts/testing/test-foundation-c-confinement.py

Bucket D Wave 2 unit tests for aqos-foundation-c (c2sci-activate, c6-activate, c4):
- aq-bwrap-sandbox --no-net confinement (--unshare-net, /run/secrets & ~/.ssh masked)
- Landlock LSM kernel ABI probe
- C2-SCI SOPS key-path & distinct Ed25519 key-family audit
- C6 owner public-key allowlist & placeholder-key detection (A1 readiness)
- C4 declarative nftables localhost-isolation ruleset audit
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIT_SCRIPT = REPO_ROOT / "scripts" / "security" / "aq-foundation-c-audit"


def _load_audit_module():
    loader = importlib.machinery.SourceFileLoader("aq_foundation_c_audit", str(AUDIT_SCRIPT))
    spec = importlib.util.spec_from_loader("aq_foundation_c_audit", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestFoundationCConfinement(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_audit_module()

    def test_cli_full_audit_json(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(AUDIT_SCRIPT), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"audit failed:\n{proc.stdout}\n{proc.stderr}")
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        self.assertTrue(report["bwrap_sandbox"]["ok"])
        self.assertTrue(report["c2sci_sops_audit"]["ok"])
        self.assertTrue(report["c6_owner_key_audit"]["ok"])
        self.assertTrue(report["c4_nftables_audit"]["ok"])
        self.assertIn("lsm_enabled", report["landlock_kernel"])
        self.assertIn("abi_version", report["landlock_kernel"])

    def test_c2sci_distinct_key_families(self) -> None:
        res = self.mod.audit_c2sci_sops()
        self.assertTrue(res["declarative_sops_wired"])
        self.assertTrue(res["distinct_key_families"])
        self.assertGreaterEqual(res["c2sci_active_key_count"], 1)
        self.assertGreaterEqual(res["lease_active_key_count"], 1)

    def test_c6_placeholder_key_detection(self) -> None:
        self.assertTrue(self.mod.is_placeholder_key("0" * 64))
        self.assertTrue(self.mod.is_placeholder_key(""))
        self.assertTrue(self.mod.is_placeholder_key("not-hex"))
        self.assertFalse(self.mod.is_placeholder_key("b876b7ea06325552668e0f585713bc0e8f3b2b5c15ee92994fc8174524bfdef8"))

        with tempfile.TemporaryDirectory(prefix="aq-fc-c6-") as tmp:
            fake_keys = Path(tmp) / "owner-keys.json"
            fake_keys.write_text(
                json.dumps(
                    {
                        "schema_version": "1",
                        "keys": [
                            {"key_id": "placeholder", "ed25519_public_key": "0" * 64, "status": "active"}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = self.mod.audit_c6_owner_keys(owner_keys_path=fake_keys)
            self.assertEqual(res["active_owner_keys"], 0)
            self.assertFalse(res["a1_owner_key_ready"])
            self.assertIn("placeholder", res["placeholder_key_ids"])

    def test_c4_nftables_and_bwrap_confinement(self) -> None:
        c4 = self.mod.audit_c4_nftables()
        self.assertTrue(c4["ok"])
        self.assertTrue(all(c4["checks"].values()))

        bwrap = self.mod.probe_bwrap_sandbox()
        self.assertTrue(bwrap["ok"])
        self.assertEqual(bwrap["missing_flags"], [])


if __name__ == "__main__":
    unittest.main()
