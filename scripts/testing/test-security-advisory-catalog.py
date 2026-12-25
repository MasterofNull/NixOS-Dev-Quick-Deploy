#!/usr/bin/env python3
"""Unit tests for security-advisory-catalog-20261209 (OSV-Scanner, Vulnix, CycloneDX 1.5 VEX)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "security" / "aq-advisory-sync"


def _load_module():
    loader = importlib.machinery.SourceFileLoader("aq_advisory_sync", str(SCRIPT))
    spec = importlib.util.spec_from_loader("aq_advisory_sync", loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestSecurityAdvisoryCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_module()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_parse_osv_and_vulnix_into_valid_cyclonedx_vex(self) -> None:
        osv_sample = {
            "results": [
                {
                    "source": {"path": "flake.lock"},
                    "packages": [
                        {
                            "package": {"name": "openssl", "version": "3.0.12", "ecosystem": "NixOS"},
                            "vulnerabilities": [
                                {
                                    "id": "GHSA-xxxx-yyyy-zzzz",
                                    "aliases": ["CVE-2026-0001"],
                                    "summary": "Sample OpenSSL issue",
                                    "database_specific": {"severity": "HIGH"},
                                }
                            ],
                        }
                    ],
                }
            ]
        }
        vulnix_sample = [
            {
                "pname": "curl",
                "version": "8.9.0",
                "derivation": "/nix/store/abc-curl-8.9.0.drv",
                "affected_by": ["CVE-2026-0002"],
            }
        ]

        osv_records = self.mod.parse_osv_scanner_json(osv_sample)
        vulnix_records = self.mod.parse_vulnix_json(vulnix_sample)
        self.assertEqual(len(osv_records), 1)
        self.assertEqual(len(vulnix_records), 1)

        combined = self.mod.deduplicate_advisories(osv_records + vulnix_records + osv_records)
        self.assertEqual(len(combined), 2)

        triaged = self.mod.apply_triage_and_revocations(
            combined,
            triage={"GHSA-xxxx-yyyy-zzzz": "exploitable"},
            revoked_ids={"CVE-2026-0002"},
        )
        vex = self.mod.build_cyclonedx_vex(triaged)
        self.assertEqual(self.mod.validate_cyclonedx_vex(vex), [])
        self.assertEqual(vex["bomFormat"], "CycloneDX")
        self.assertEqual(vex["specVersion"], "1.5")

        by_id = {v["id"]: v for v in vex["vulnerabilities"]}
        self.assertEqual(by_id["GHSA-xxxx-yyyy-zzzz"]["analysis"]["state"], "exploitable")
        self.assertEqual(by_id["CVE-2026-0002"]["analysis"]["state"], "false_positive")
        props = {p["name"]: p["value"] for p in by_id["CVE-2026-0002"]["properties"]}
        self.assertEqual(props["aq:revoked"], "true")

    def test_cli_end_to_end_and_workflow_wiring(self) -> None:
        osv_path = self.tmp / "osv.json"
        vex_out = self.tmp / "out.vex.json"
        md_out = self.tmp / "summary.md"
        osv_path.write_text(
            json.dumps(
                {
                    "results": [
                        {
                            "source": {"path": "flake.lock"},
                            "packages": [
                                {
                                    "package": {"name": "zlib", "version": "1.3.1", "ecosystem": "NixOS"},
                                    "vulnerabilities": [{"id": "CVE-2026-9999", "summary": "Test CVE"}],
                                }
                            ],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--osv-json",
                str(osv_path),
                "--triage",
                "CVE-2026-9999=resolved",
                "--vex-out",
                str(vex_out),
                "--summary-md",
                str(md_out),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        summary = json.loads(proc.stdout)
        self.assertTrue(summary["vex_valid"])
        self.assertEqual(summary["total_vulnerabilities"], 1)
        self.assertEqual(summary["by_state"]["resolved"], 1)
        self.assertTrue(vex_out.is_file())
        self.assertIn("CycloneDX 1.5 VEX", md_out.read_text(encoding="utf-8"))

        # Confirm workflow wiring in .github/workflows/flake-cve-autofix.yml.
        wf = (REPO / ".github" / "workflows" / "flake-cve-autofix.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/security/aq-advisory-sync", wf)

    def test_sac_s3_durable_sweeper_advisory_catalog_visibility(self) -> None:
        # 1. Fail-open summary when no VEX snapshot exists yet
        empty_summary = self.mod.summarize_advisory_catalog(
            repo_root=REPO,
            vex_path=self.tmp / "nonexistent.vex.json",
        )
        self.assertTrue(empty_summary["available"])
        self.assertEqual(empty_summary["status"], "configured")
        self.assertFalse(empty_summary["vex_loaded"])
        self.assertGreater(empty_summary["origins_total"], 0)
        self.assertEqual(empty_summary["total_vulnerabilities"], 0)

        # 2. Summary with a valid local CycloneDX 1.5 VEX snapshot
        records = self.mod.parse_osv_scanner_json(
            {
                "results": [
                    {
                        "source": {"path": "flake.lock"},
                        "packages": [
                            {
                                "package": {"name": "openssl", "version": "3.0.12", "ecosystem": "NixOS"},
                                "vulnerabilities": [
                                    {"id": "CVE-2026-1111", "summary": "Sample A"},
                                    {"id": "CVE-2026-2222", "summary": "Sample B"},
                                ],
                            }
                        ],
                    }
                ]
            }
        )
        triaged = self.mod.apply_triage_and_revocations(
            records,
            triage={"CVE-2026-1111": "exploitable"},
            revoked_ids={"CVE-2026-2222"},
        )
        vex = self.mod.build_cyclonedx_vex(triaged)
        vex_file = self.tmp / "latest.vex.json"
        vex_file.write_text(json.dumps(vex), encoding="utf-8")

        loaded = self.mod.summarize_advisory_catalog(repo_root=REPO, vex_path=vex_file)
        self.assertTrue(loaded["available"])
        self.assertEqual(loaded["status"], "active")
        self.assertTrue(loaded["vex_loaded"])
        self.assertTrue(loaded["vex_valid"])
        self.assertEqual(loaded["total_vulnerabilities"], 2)
        self.assertEqual(loaded["by_origin"].get("osv"), 2)
        self.assertEqual(loaded["by_state"].get("exploitable"), 1)
        self.assertEqual(loaded["by_state"].get("false_positive"), 1)
        self.assertEqual(loaded["revoked_count"], 1)

        # 3. Verify /durable/sweeper wires advisory_catalog in dashboard/backend/api/routes/aistack.py
        aistack = (REPO / "dashboard" / "backend" / "api" / "routes" / "aistack.py").read_text(encoding="utf-8")
        self.assertIn('@router.get("/durable/sweeper")', aistack)
        self.assertIn("def _advisory_catalog_summary()", aistack)
        self.assertIn('"advisory_catalog": advisory_catalog', aistack)


if __name__ == "__main__":
    unittest.main()
