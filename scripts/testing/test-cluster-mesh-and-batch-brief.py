#!/usr/bin/env python3
"""Contract and evaluation tests for Wave G1 cluster-mesh Nix module and Wave G2
batch wave sign-off view in `aq-owner-brief --by-wave`.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "nix/modules/services/cluster-mesh.nix"
SERVICES_DEFAULT_PATH = REPO_ROOT / "nix/modules/services/default.nix"
OWNER_BRIEF_CLI = REPO_ROOT / "scripts/ai/aq-owner-brief"
TOUCHED_NIX_FILES = [
    MODULE_PATH,
    SERVICES_DEFAULT_PATH,
]


def _nix_eval_json(expr: str) -> Any:
    proc = subprocess.run(
        ["nix", "eval", "--impure", "--json", "--expr", expr],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[-600:] or f"nix eval rc={proc.returncode}")
    return json.loads(proc.stdout)


class TestClusterMeshAndBatchBrief(unittest.TestCase):
    def test_module_and_import_wired(self) -> None:
        self.assertTrue(MODULE_PATH.is_file(), f"Missing {MODULE_PATH}")
        services_default = SERVICES_DEFAULT_PATH.read_text(encoding="utf-8")
        self.assertIn("./cluster-mesh.nix", services_default)

    def test_nix_eval_cluster_default_disabled_and_enabled_extend_modules(self) -> None:
        if shutil.which("nix") is None:
            if os.environ.get("REQUIRE_NIX_EVAL") == "1":
                self.fail("nix binary not found")
            self.skipTest("nix not available in PATH")

        flake_path = json.dumps(str(REPO_ROOT))
        default_expr = (
            f"let f = builtins.getFlake {flake_path}; "
            "cfg = f.nixosConfigurations.hyperd-ai-dev.config; in {"
            " enable = cfg.mySystem.cluster.enable;"
            " tailscaleOption = cfg.mySystem.cluster.tailscale.enable;"
            " remoteGpuNodes = cfg.mySystem.cluster.remoteGpuNodes;"
            " nixBuildMachines = cfg.mySystem.cluster.nixBuildMachines;"
            " tailscaleService = cfg.services.tailscale.enable;"
            " distributedBuilds = cfg.nix.distributedBuilds;"
            ' hasGpuNodesEtc = builtins.hasAttr "ouros/cluster-gpu-nodes.json" cfg.environment.etc;'
            " }"
        )
        try:
            default_res = _nix_eval_json(default_expr)
        except RuntimeError as exc:
            if os.environ.get("REQUIRE_NIX_EVAL") == "1":
                self.fail(f"nix eval failed: {exc}")
            self.skipTest(f"nix eval unavailable: {exc}")

        self.assertIsInstance(default_res, dict)
        self.assertFalse(default_res["enable"])
        self.assertFalse(default_res["tailscaleOption"])
        self.assertEqual(default_res["remoteGpuNodes"], [])
        self.assertEqual(default_res["nixBuildMachines"], [])
        self.assertFalse(default_res["tailscaleService"])
        self.assertFalse(default_res["distributedBuilds"])
        self.assertFalse(default_res["hasGpuNodesEtc"])

        enabled_expr = (
            f"let f = builtins.getFlake {flake_path}; "
            "ext = f.nixosConfigurations.hyperd-ai-dev.extendModules { "
            "  modules = [{ mySystem.cluster = { "
            "    enable = true; "
            "    tailscale.enable = true; "
            "    remoteGpuNodes = [{ "
            '      name = "desktop-4090"; '
            '      host = "100.64.0.10"; '
            "      port = 8080; "
            '      modelName = "Qwen3.6-72B"; '
            "    }]; "
            "    nixBuildMachines = [{ "
            '      hostName = "builder.tailnet.ts.net"; '
            '      system = "x86_64-linux"; '
            "      maxJobs = 8; "
            "      speedFactor = 2; "
            "    }]; "
            "  }; }]; "
            "}; "
            "cfg = ext.config; in {"
            " enable = cfg.mySystem.cluster.enable;"
            " tailscaleService = cfg.services.tailscale.enable;"
            " distributedBuilds = cfg.nix.distributedBuilds;"
            " buildMachineHosts = map (m: m.hostName) cfg.nix.buildMachines;"
            ' gpuNodesText = cfg.environment.etc."ouros/cluster-gpu-nodes.json".text;'
            " }"
        )
        enabled_res = _nix_eval_json(enabled_expr)
        self.assertIsInstance(enabled_res, dict)
        self.assertTrue(enabled_res["enable"])
        self.assertTrue(enabled_res["tailscaleService"])
        self.assertTrue(enabled_res["distributedBuilds"])
        self.assertIn("builder.tailnet.ts.net", enabled_res["buildMachineHosts"])

        gpu_manifest = json.loads(enabled_res["gpuNodesText"])
        self.assertEqual(gpu_manifest["schema_version"], 1)
        self.assertEqual(gpu_manifest["fallback_local_model"], "Qwen3.6-35B")
        self.assertEqual(len(gpu_manifest["nodes"]), 1)
        node = gpu_manifest["nodes"][0]
        self.assertEqual(node["name"], "desktop-4090")
        self.assertEqual(node["host"], "100.64.0.10")
        self.assertEqual(node["port"], 8080)
        self.assertEqual(node["modelName"], "Qwen3.6-72B")
        self.assertEqual(node["endpoint"], "http://100.64.0.10:8080/v1")

    def test_owner_brief_by_wave_live_repo_and_backcompat(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "ATTENTION_QUEUE_DIR"}

        default_proc = subprocess.run(
            [sys.executable, str(OWNER_BRIEF_CLI), "--local", "--repo-root", str(REPO_ROOT), "--json"],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(default_proc.returncode, 0, default_proc.stderr)
        default_payload = json.loads(default_proc.stdout)
        self.assertNotIn("wave_bundles", default_payload)

        wave_proc = subprocess.run(
            [
                sys.executable,
                str(OWNER_BRIEF_CLI),
                "--by-wave",
                "--local",
                "--repo-root",
                str(REPO_ROOT),
                "--json",
            ],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(wave_proc.returncode, 0, wave_proc.stderr)
        wave_payload = json.loads(wave_proc.stdout)

        # Backward-compatible top-level keys remain intact
        self.assertEqual(wave_payload["summary"]["shipped_count"], default_payload["summary"]["shipped_count"])
        self.assertIn("wave_bundles", wave_payload)
        bundles = wave_payload["wave_bundles"]
        self.assertIsInstance(bundles, list)
        self.assertGreater(len(bundles), 0)

        bundled_items = sum(int(b["item_count"]) for b in bundles)
        self.assertEqual(bundled_items, int(wave_payload["summary"]["shipped_count"]))
        for bundle in bundles:
            self.assertTrue(bundle["wave_id"])
            self.assertTrue(bundle["wave_title"])
            self.assertGreater(bundle["plan_count"], 0)
            self.assertGreater(bundle["item_count"], 0)
            self.assertEqual(len(bundle["tracker_paths"]), bundle["plan_count"])
            cmd = str(bundle["batch_sign_command"])
            self.assertIn("aq-owner-sign sign --payload-file", cmd)

        text_proc = subprocess.run(
            [sys.executable, str(OWNER_BRIEF_CLI), "--by-wave", "--local", "--repo-root", str(REPO_ROOT)],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(text_proc.returncode, 0, text_proc.stderr)
        self.assertIn("Wave Bundles", text_proc.stdout)
        self.assertIn("Batch sign-off:", text_proc.stdout)
        self.assertIn("aq-owner-sign sign --payload-file", text_proc.stdout)

    def test_owner_brief_by_wave_synthetic_fixture(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-wave-brief-") as tmp:
            repo = Path(tmp)
            plans = repo / ".agents" / "plans"
            for plan_id, count in (
                ("wave-g1-cluster-mesh", 2),
                ("wave-g2-batch-signoff", 1),
                ("aqos-tools-inventory", 3),
                ("aqos-services-inventory", 2),
            ):
                pdir = plans / plan_id
                pdir.mkdir(parents=True)
                items = [
                    {"id": f"{plan_id}-{i}", "name": f"Item {i}", "status": "SHIPPED"}
                    for i in range(1, count + 1)
                ]
                (pdir / "tracker.json").write_text(
                    json.dumps({"plan_id": plan_id, "title": plan_id, "items": items}),
                    encoding="utf-8",
                )

            env = {k: v for k, v in os.environ.items() if k != "ATTENTION_QUEUE_DIR"}
            proc = subprocess.run(
                [sys.executable, str(OWNER_BRIEF_CLI), "--by-wave", "--local", "--repo-root", str(repo), "--json"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["summary"]["shipped_count"], 8)
            by_id = {b["wave_id"]: b for b in payload["wave_bundles"]}
            self.assertIn("aqos-inventory", by_id)
            self.assertEqual(by_id["aqos-inventory"]["plan_count"], 2)
            self.assertEqual(by_id["aqos-inventory"]["item_count"], 5)
            self.assertIn("for f in ", by_id["aqos-inventory"]["batch_sign_command"])
            self.assertIn("wave-g1", by_id)
            self.assertEqual(by_id["wave-g1"]["plan_count"], 1)
            self.assertNotIn("for f in ", by_id["wave-g1"]["batch_sign_command"])

    def test_alejandra_check(self) -> None:
        alejandra = shutil.which("alejandra")
        if alejandra is None:
            if os.environ.get("REQUIRE_ALEJANDRA") == "1":
                self.fail("alejandra binary not found")
            self.skipTest("alejandra not available in PATH")

        proc = subprocess.run(
            [alejandra, "--check", *(str(p) for p in TOUCHED_NIX_FILES)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"alejandra --check failed:\n{proc.stdout}\n{proc.stderr}",
        )


if __name__ == "__main__":
    unittest.main()
