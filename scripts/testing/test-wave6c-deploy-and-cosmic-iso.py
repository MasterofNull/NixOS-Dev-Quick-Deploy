#!/usr/bin/env python3
"""Verify the Wave 6c deployment planner and COSMIC live ISO module."""

import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts/deploy/aq-deploy"
DEPLOY = runpy.run_path(str(CLI), run_name="aq_deploy")


class DeployTests(unittest.TestCase):
    def test_chassis_class(self):
        classify = DEPLOY["detect_chassis_class"]
        for chassis in ("8", "9", "10", "11", "14", "30", "31", "32"):
            with self.subTest(chassis=chassis):
                self.assertEqual(classify(chassis + "\n"), "laptop")
        self.assertEqual(classify("7"), "desktop")

    def test_model_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            models = root / "models"
            cache = root / "hub"
            models.mkdir()
            snapshot = cache / "repo" / "snapshots" / "revision"
            snapshot.mkdir(parents=True)
            local_model = models / "model.gguf"
            cached_model = snapshot / local_model.name
            cached_model.write_bytes(b"cached")
            local_model.touch()

            find_model = DEPLOY["find_existing_model"]
            self.assertEqual(find_model(local_model.name, models, cache), cached_model)
            local_model.write_bytes(b"installed")
            self.assertEqual(find_model(local_model.name, models, cache), local_model)
            self.assertIsNone(find_model("absent.gguf", models, cache))

    def test_deploy_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "present.gguf").write_bytes(b"installed")
            plan = DEPLOY["build_deploy_plan"](
                "tower", "alice", "ai-dev", repo, repo, repo / "hub", "7",
                ("present.gguf", "absent.gguf", "present.gguf"),
            )
            self.assertEqual(plan["sudo_calls_count"], 1)
            self.assertEqual(plan["hm_target"], "alice-tower")
            self.assertEqual(plan["nixos_target"], f"{repo.resolve()}#tower")
            self.assertFalse(plan["isMobile"])
            self.assertEqual(
                [(action["filename"], action["action"]) for action in plan["model_actions"]],
                [("absent.gguf", "download"), ("present.gguf", "reuse")],
            )

    def test_dry_run_json(self):
        result = subprocess.run(
            [
                sys.executable, str(CLI), "--host", "tower", "--user", "alice",
                "--profile", "minimal", "--repo", str(ROOT), "--dry-run", "--json",
            ],
            check=True, capture_output=True, text=True,
        )
        plan = json.loads(result.stdout)
        self.assertEqual(plan["hm_target"], "alice-tower")
        self.assertEqual(plan["sudo_calls_count"], 1)
        self.assertEqual(plan["profile"], "minimal")

    @unittest.skipUnless(shutil.which("nix-instantiate"), "nix-instantiate unavailable")
    def test_iso_module_parses(self):
        subprocess.run(
            ["nix-instantiate", "--parse", str(ROOT / "nix/iso/aqos-cosmic-iso.nix")],
            check=True, stdout=subprocess.DEVNULL,
        )


if __name__ == "__main__":
    unittest.main()
