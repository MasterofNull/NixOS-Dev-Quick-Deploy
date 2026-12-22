#!/usr/bin/env python3
"""Test parity inventory and OpenAI routing defaults."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "ai" / "aq-pi-roam-parity"


def executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


class ParityTests(unittest.TestCase):
    def test_matrix(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            bin_dir = repo / "bin"
            hints = executable(repo / "scripts" / "ai" / "aq-hints")
            qa = executable(bin_dir / "aq-qa")
            halt = executable(bin_dir / "aq-halt")
            review = executable(bin_dir / "aq-multi-probe-review")
            contracts = repo / "nix" / "pkgs" / "harness-contracts.nix"
            contracts.parent.mkdir(parents=True)
            contracts.touch()
            env = dict(os.environ, PATH=str(bin_dir), AQ_USAGE_LEDGER=str(repo / "usage.jsonl"))
            command = [sys.executable, str(CLI), "--repo-root", str(repo), "--json"]

            report = json.loads(subprocess.check_output(command, env=env))
            self.assertEqual(report["external"], {"pi": None, "roam": None})
            self.assertEqual(
                {row["classification"] for row in report["capabilities"].values()},
                {"missing_external"},
            )
            self.assertIs(report["migration_ready"], False)

            pi = executable(bin_dir / "pi")
            roam = executable(bin_dir / "roam")
            report = json.loads(subprocess.check_output(command, env=env))
            self.assertEqual(report["external"], {"pi": pi, "roam": roam})
            expected = {
                "aq-hints": (hints, "parity_candidate"),
                "aq-qa": (qa, "parity_candidate"),
                "aq-halt": (halt, "retain_aq_shim"),
                "harness-contracts": (str(contracts), "retain_aq_shim"),
                "aq-multi-probe-review": (review, "parity_candidate"),
                "aq-model-ab-bench": (None, "retain_aq_shim"),
            }
            self.assertEqual(
                report["capabilities"],
                {
                    name: {
                        "aq_path": path,
                        "classification": classification,
                        "upstream_parity_proven": False,
                    }
                    for name, (path, classification) in expected.items()
                },
            )
            self.assertIs(report["migration_ready"], False)

    def test_openai_tiers(self):
        config = json.loads((ROOT / "config" / "model-coordinator.json").read_text())
        tiers = config["tiers"]["openai"]
        self.assertEqual(tiers["flagship"], "gpt-6.3-astra")
        self.assertEqual(tiers["balanced"], "gpt-6.2-sol")
        self.assertEqual(tiers["fast"], "gpt-6-luna")


if __name__ == "__main__":
    unittest.main()
