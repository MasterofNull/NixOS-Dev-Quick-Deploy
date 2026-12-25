#!/usr/bin/env python3
"""Tests for Wave H1 4-tier hardware-adaptive compute auto-sizer (aq-hw-profile)
and reusable host-class modules.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "deploy" / "aq-hw-profile"
HOST_CLASSES_DIR = REPO_ROOT / "nix" / "modules" / "host-classes"
BRANDING_NIX = REPO_ROOT / "nix" / "modules" / "core" / "ouros-branding.nix"
ACTIVATION_MANIFEST = REPO_ROOT / "config" / "activation-manifest.json"


def _load_hw_profile_module() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("aq_hw_profile_mod", str(SCRIPT_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestHwProfileTiers(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_hw_profile_module()

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT_PATH), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def _run_facter_fixture(self, payload: dict[str, object]) -> tuple[dict[str, object], str]:
        with tempfile.TemporaryDirectory() as tmp:
            facter_path = Path(tmp) / "facter.json"
            facter_path.write_text(json.dumps(payload), encoding="utf-8")
            proc_json = self._run_cli("--facter", str(facter_path), "--json")
            self.assertEqual(proc_json.returncode, 0, proc_json.stderr)
            proc_nix = self._run_cli("--facter", str(facter_path), "--nix")
            self.assertEqual(proc_nix.returncode, 0, proc_nix.stderr)
            return json.loads(proc_json.stdout), proc_nix.stdout

    def test_tier0_vm_headless_low_ram(self) -> None:
        fixture = {
            "system": "x86_64-linux",
            "virtualisation": "kvm",
            "hardware": {
                "memory": [{"size": 4 * 1024**3}],
                "cpu": [{"vendor_name": "GenuineIntel", "model_name": "QEMU Virtual CPU", "siblings": 4}],
                "graphics_card": [
                    {"vendor": {"name": "Red Hat, Inc."}, "device": {"name": "Virtio 1.0 GPU"}}
                ],
            },
        }
        data, nix_out = self._run_facter_fixture(fixture)
        self.assertEqual(data["tier"], 0)
        self.assertEqual(data["tier_name"], "vm-headless")
        rec = data["recommendations"]
        assert isinstance(rec, dict)
        self.assertFalse(rec["llama_cpp_enable"])
        self.assertTrue(rec["temporal_enable"])
        self.assertTrue(rec["litellm_enable"])
        self.assertIn("enable = false;", nix_out)
        self.assertIn("temporal.enable = true;", nix_out)

    def test_tier0_no_gpu_under_12gib(self) -> None:
        fixture = {
            "system": "x86_64-linux",
            "virtualisation": "none",
            "hardware": {
                "memory": [{"size": 10 * 1024**3}],
                "cpu": [{"vendor_name": "AuthenticAMD", "model_name": "AMD EPYC 7313", "siblings": 8}],
                "graphics_card": [],
            },
        }
        data, _ = self._run_facter_fixture(fixture)
        self.assertEqual(data["tier"], 0)
        self.assertEqual(data["tier_name"], "vm-headless")

    def test_tier1_ultrabook_sbc(self) -> None:
        fixture = {
            "system": "x86_64-linux",
            "virtualisation": "none",
            "hardware": {
                "memory": [{"size": 16 * 1024**3}],
                "cpu": [{"vendor_name": "GenuineIntel", "model_name": "Intel Core i7-1260P", "siblings": 16}],
                "graphics_card": [
                    {"vendor": {"name": "Intel Corporation"}, "device": {"name": "Alder Lake-P Iris Xe Graphics"}}
                ],
            },
        }
        data, nix_out = self._run_facter_fixture(fixture)
        self.assertEqual(data["tier"], 1)
        self.assertEqual(data["tier_name"], "ultrabook-sbc")
        rec = data["recommendations"]
        assert isinstance(rec, dict)
        self.assertFalse(rec["llama_cpp_enable"])
        self.assertTrue(rec["small_resident_enable"])
        self.assertTrue(rec["litellm_enable"])
        self.assertIn("smallResident.enable = true;", nix_out)

    def test_tier2_ai_workstation_apu(self) -> None:
        fixture = {
            "system": "x86_64-linux",
            "virtualisation": "none",
            "hardware": {
                "memory": [{"size": 28 * 1024**3}],
                "cpu": [{"vendor_name": "AuthenticAMD", "model_name": "AMD Ryzen 7 PRO 5850U", "siblings": 16}],
                "graphics_card": [
                    {
                        "vendor": {"name": "Advanced Micro Devices, Inc. [AMD/ATI]"},
                        "device": {"name": "Cezanne [Radeon Vega Series / Radeon Vega Mobile Series]"},
                        "vram_gib": 4.0,
                    }
                ],
            },
        }
        data, nix_out = self._run_facter_fixture(fixture)
        self.assertEqual(data["tier"], 2)
        self.assertEqual(data["tier_name"], "ai-workstation")
        rec = data["recommendations"]
        assert isinstance(rec, dict)
        self.assertTrue(rec["llama_cpp_enable"])
        self.assertEqual(rec["gpu_layers"], 99)
        self.assertTrue(rec["cpu_moe"])
        self.assertEqual(rec["spec_type"], "draft-mtp")
        self.assertTrue(rec["small_resident_enable"])
        self.assertTrue(rec["embedding_server_enable"])
        self.assertIn("--cpu-moe", nix_out)
        self.assertIn('specType = "draft-mtp";', nix_out)

    def test_tier2_ai_workstation_16gib_dgpu(self) -> None:
        fixture = {
            "system": "x86_64-linux",
            "virtualisation": "none",
            "hardware": {
                "memory": [{"size": 32 * 1024**3}],
                "cpu": [{"vendor_name": "AuthenticAMD", "model_name": "AMD Ryzen 9 7950X", "siblings": 32}],
                "graphics_card": [
                    {
                        "vendor": {"name": "NVIDIA Corporation"},
                        "device": {"name": "GeForce RTX 4080"},
                        "vram_gib": 16.0,
                        "dedicated": True,
                    }
                ],
            },
        }
        data, _ = self._run_facter_fixture(fixture)
        self.assertEqual(data["tier"], 2)
        self.assertEqual(data["tier_name"], "ai-workstation")

    def test_tier3_gpu_server_nvidia(self) -> None:
        fixture = {
            "system": "x86_64-linux",
            "virtualisation": "none",
            "hardware": {
                "memory": [{"size": 64 * 1024**3}],
                "cpu": [{"vendor_name": "AuthenticAMD", "model_name": "AMD EPYC 9354", "siblings": 64}],
                "graphics_card": [
                    {
                        "vendor": {"name": "NVIDIA Corporation"},
                        "device": {"name": "GeForce RTX 4090"},
                        "vram_gib": 24.0,
                        "dedicated": True,
                    }
                ],
            },
        }
        data, nix_out = self._run_facter_fixture(fixture)
        self.assertEqual(data["tier"], 3)
        self.assertEqual(data["tier_name"], "gpu-server")
        rec = data["recommendations"]
        assert isinstance(rec, dict)
        self.assertTrue(rec["llama_cpp_enable"])
        self.assertEqual(rec["gpu_layers"], 99)
        self.assertFalse(rec["cpu_moe"])
        self.assertIsNone(rec["cpu_moe_layers"])
        self.assertTrue(rec["litellm_mesh_advertise"])
        nix_body = "\n".join(line for line in nix_out.splitlines() if not line.lstrip().startswith("#"))
        self.assertNotIn("--cpu-moe", nix_body)
        self.assertIn("-ngl", nix_body)

    def test_live_probe_parsers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            card_dev = Path(tmp) / "card1" / "device"
            card_dev.mkdir(parents=True)
            (card_dev / "mem_info_vram_total").write_text(str(24 * 1024**3), encoding="utf-8")
            hw = self.mod.probe_live_hardware(
                meminfo_text="MemTotal:       67108864 kB\n",
                cpuinfo_text="processor\t: 0\nvendor_id\t: AuthenticAMD\nmodel name\t: AMD Ryzen 9 7900X\n",
                drm_root=Path(tmp),
                lspci_output="03:00.0 VGA compatible controller: Advanced Micro Devices, Inc. [AMD/ATI] Navi 31 [Radeon RX 7900 XTX]\n",
                virt_output="none",
                nvidia_smi_output="",
            )
            profile = self.mod.classify_hardware(hw)
            self.assertEqual(profile["tier"], 3)
            self.assertEqual(profile["tier_name"], "gpu-server")
            self.assertEqual(profile["hardware"]["vram_gib"], 24.0)

    def test_live_cli_and_hyperd_classification(self) -> None:
        proc = self._run_cli("--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn(data["tier"], (0, 1, 2, 3))
        if socket.gethostname() == "hyperd":
            self.assertEqual(data["tier"], 2, f"Expected hyperd to classify as Tier 2, got: {data}")
            self.assertEqual(data["tier_name"], "ai-workstation")

    def test_packaging_and_manifest_registration(self) -> None:
        self.assertTrue(os.access(SCRIPT_PATH, os.X_OK), "aq-hw-profile must be executable (0755)")
        script_text = SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertIn("# aq-usage-hook", script_text)

        branding_text = BRANDING_NIX.read_text(encoding="utf-8")
        self.assertIn("aq-hw-profile", branding_text)

        manifest = json.loads(ACTIVATION_MANIFEST.read_text(encoding="utf-8"))
        entrypoints = {entry.get("entrypoint") for entry in manifest.get("features", [])}
        self.assertIn("scripts/deploy/aq-hw-profile", entrypoints)

    def test_host_class_nix_modules_and_alejandra(self) -> None:
        nix_files = [
            HOST_CLASSES_DIR / "server-headless-worker.nix",
            HOST_CLASSES_DIR / "workstation-gpu-tier3.nix",
        ]
        for path in nix_files:
            self.assertTrue(path.is_file(), f"Missing host-class module: {path}")

        server_text = nix_files[0].read_text(encoding="utf-8")
        self.assertIn("llamaCpp.enable = lib.mkDefault false;", server_text)
        self.assertIn("temporal.enable = lib.mkDefault true;", server_text)
        self.assertIn("litellm.enable = lib.mkDefault true;", server_text)
        self.assertNotIn("mySystem.roles.desktop.enable = lib.mkDefault false;", server_text)

        tier3_text = nix_files[1].read_text(encoding="utf-8")
        self.assertIn("gpuLayers = 99;", tier3_text)
        self.assertIn("cpuMoeLayers = null;", tier3_text)

        alejandra = shutil.which("alejandra")
        if alejandra is not None:
            proc = subprocess.run(
                [alejandra, "--check", *(str(p) for p in nix_files)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"alejandra --check failed:\n{proc.stdout}\n{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
