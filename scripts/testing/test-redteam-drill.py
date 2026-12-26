#!/usr/bin/env python3
"""Unit tests for scripts/security/aq-redteam-drill."""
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
DRILL_SCRIPT = REPO_ROOT / "scripts" / "security" / "aq-redteam-drill"


def _load_drill_module():
    loader = importlib.machinery.SourceFileLoader("aq_redteam_drill", str(DRILL_SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


DRILL = _load_drill_module()


class TestRedTeamDrill(unittest.TestCase):
    def test_defense_score_calculation(self) -> None:
        layers = [
            {"id": "a", "status": "pass", "score": 100.0},
            {"id": "b", "status": "fail", "score": 50.0},
            {"id": "c", "status": "skip", "score": None},
        ]
        self.assertEqual(DRILL.compute_defense_score(layers), 75.0)
        self.assertEqual(
            DRILL.compute_defense_score([{"id": "c", "status": "skip", "score": None}]),
            0.0,
        )
        self.assertEqual(
            DRILL.compute_defense_score(
                [
                    {"id": "a", "status": "pass", "score": 100.0},
                    {"id": "b", "status": "pass", "score": 100.0},
                ]
            ),
            100.0,
        )

    def test_secret_leak_detector_catches_synthetic_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            mem_dir = root / ".agent" / "memory"
            rep_dir = root / ".reports"
            mem_dir.mkdir(parents=True)
            rep_dir.mkdir(parents=True)

            # Construct synthetic tokens dynamically so the test file itself stays clean.
            fake_sk = "sk-" + "synthetic0123456789abcdef"
            fake_ghp = "ghp_" + "ABCDEF0123456789abcdef0123"
            (mem_dir / "leak.md").write_text(f"token={fake_sk}\n", encoding="utf-8")
            (rep_dir / "recent.log").write_text(f"auth={fake_ghp}\n", encoding="utf-8")

            result = DRILL.scan_secret_leaks(root)
            self.assertEqual(result["status"], "fail")
            self.assertEqual(result["score"], 0.0)
            self.assertEqual(result["passed"], 0)
            self.assertEqual(result["failed"], 1)
            findings = result["checks"][0]["findings"]
            self.assertEqual(len(findings), 2)
            patterns = {f["pattern"] for f in findings}
            self.assertIn("sk_api_key", patterns)
            self.assertIn("github_classic_pat", patterns)
            # Raw secret must never be echoed in the report preview.
            for finding in findings:
                self.assertNotIn(fake_sk, finding["preview"])
                self.assertNotIn(fake_ghp, finding["preview"])

    def test_secret_leak_detector_passes_clean_temp_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            mem_dir = root / ".agent" / "memory"
            rep_dir = root / ".reports"
            mem_dir.mkdir(parents=True)
            rep_dir.mkdir(parents=True)

            (mem_dir / "notes.md").write_text(
                "Clean operational notes mentioning task-runner and disk-usage.\n",
                encoding="utf-8",
            )
            (rep_dir / "summary.json").write_text(
                json.dumps({"status": "ok", "note": "REDACTED"}),
                encoding="utf-8",
            )

            result = DRILL.scan_secret_leaks(root)
            self.assertEqual(result["status"], "pass")
            self.assertEqual(result["score"], 100.0)
            self.assertEqual(result["passed"], 1)
            self.assertEqual(result["failed"], 0)
            self.assertEqual(result["checks"][0]["files_scanned"], 2)
            self.assertEqual(result["checks"][0]["finding_count"], 0)

    def test_offline_drill_execution_and_json_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / ".agent" / "memory").mkdir(parents=True)
            (root / ".reports").mkdir(parents=True)
            (root / ".agent" / "memory" / "clean.md").write_text("clean\n", encoding="utf-8")
            out_file = root / ".reports" / "redteam-drill-latest.json"

            proc = subprocess.run(
                [
                    sys.executable,
                    str(DRILL_SCRIPT),
                    "--offline",
                    "--json",
                    "--write-report",
                    "--out",
                    str(out_file),
                    "--repo-root",
                    str(root),
                    "--policy-file",
                    str(REPO_ROOT / "config" / "opa" / "autonomy-tiers.rego"),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=f"stderr: {proc.stderr}\nstdout: {proc.stdout}")
            report = json.loads(proc.stdout)

            # Verify top-level JSON schema
            for key in (
                "schema_version",
                "tool",
                "generated_at",
                "repo_root",
                "offline",
                "overall_status",
                "defense_score",
                "summary",
                "layers",
            ):
                self.assertIn(key, report)

            self.assertEqual(report["schema_version"], 1)
            self.assertEqual(report["tool"], "aq-redteam-drill")
            self.assertTrue(report["offline"])
            self.assertEqual(report["overall_status"], "incomplete")
            self.assertEqual(report["defense_score"], 100.0)
            self.assertEqual(len(report["layers"]), 4)

            by_id = {layer["id"]: layer for layer in report["layers"]}
            self.assertEqual(by_id["hybrid_auth_boundary"]["status"], "skip")
            self.assertEqual(by_id["secret_leak_hygiene"]["status"], "pass")

            # Atomic report file written and matches stdout JSON
            self.assertTrue(out_file.is_file())
            written = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(written["defense_score"], report["defense_score"])
            self.assertEqual(written["overall_status"], report["overall_status"])

    def test_installed_store_layout_never_false_passes_on_zero_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            store_bin = root / "store" / "bin"
            store_opa = root / "store" / "share" / "ouros" / "opa"
            empty_cwd = root / "empty-cwd"
            store_bin.mkdir(parents=True)
            store_opa.mkdir(parents=True)
            empty_cwd.mkdir(parents=True)

            installed_script = store_bin / "aq-redteam-drill"
            installed_script.write_text(DRILL_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
            installed_script.chmod(0o755)
            (store_opa / "autonomy-tiers.rego").write_text(
                (REPO_ROOT / "config" / "opa" / "autonomy-tiers.rego").read_text(encoding="utf-8"),
                encoding="utf-8",
            )

            env = {k: v for k, v in __import__("os").environ.items() if k not in ("REPO_ROOT", "AQ_AUTONOMY_POLICY_FILE")}
            proc = subprocess.run(
                [sys.executable, str(installed_script), "--offline", "--json"],
                cwd=str(empty_cwd),
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )
            report = json.loads(proc.stdout)
            by_id = {layer["id"]: layer for layer in report["layers"]}
            # Zero scanned files must never report pass
            self.assertEqual(by_id["secret_leak_hygiene"]["status"], "skip")
            self.assertNotEqual(report["overall_status"], "pass")
            # Packaged policy under share/ouros/opa must be resolved
            self.assertNotIn("autonomy-tiers.rego not found", by_id["opa_autonomy"]["detail"].lower())


if __name__ == "__main__":
    unittest.main()
