#!/usr/bin/env python3
"""Verify ouros-host-init hardware-agnostic host generation across Tiers 0-3 and GPU vendors."""

import importlib.machinery
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = str(ROOT / "scripts/deploy/ouros-host-init")
PARSE = shutil.which("nix-instantiate")

SCENARIOS = [
    ("tier0-8g", 0, 8.0, [], "ai-dev", None, 0, "none"),
    ("tier1-16g-nominal", 1, 15.4, [{"model": "Intel Iris Xe Graphics", "vendor": "Intel"}], "ai-dev", "qwen3-4b", 0, "none"),
    ("tier1-amd-apu", 1, 16.0, [{"model": "AMD Radeon Graphics (Phoenix)", "vendor": "AMD"}], "ai-dev", "qwen3-4b", 0, "none"),
    ("tier1-intel-igpu", 1, 16.0, [{"model": "Intel Iris Xe Graphics", "vendor": "Intel"}], "ai-dev", "qwen3-4b", 0, "none"),
    ("tier1-arm-mali", 1, 16.0, [{"model": "ARM Mali-G610", "vendor": "ARM"}], "ai-dev", "qwen3-4b", 0, "none"),
    ("tier3-hybrid-nv-intel", 3, 64.0, [{"model": "RTX 4090", "vendor": "NVIDIA", "vram_gib": 24}, {"model": "Intel Iris Xe Graphics", "vendor": "Intel"}], "ai-dev", "qwen3-4b", 12, "intel"),
    ("tier3-dual-dgpu-nv-amd", 3, 64.0, [{"model": "RTX 4090", "vendor": "NVIDIA", "vram_gib": 24}, {"model": "Radeon RX 7900 XTX", "vendor": "AMD", "vram_gib": 24, "dedicated": True}], "ai-dev", "qwen3-4b", 12, "none"),
    ("tier2-24g", 2, 24.0, [{"model": "AMD Radeon Graphics (Phoenix)", "vendor": "AMD"}], "ai-dev", "qwen3-4b", 0, "none"),
    ("tier3-nvidia-64g", 3, 64.0, [{"model": "RTX 4090", "vendor": "NVIDIA", "vram_gib": 24}], "ai-dev", "qwen3-4b", 12, "none"),
    ("minimal-profile", 2, 24.0, [], "minimal", None, 0, "none"),
    ("gaming-profile", 3, 32.0, [{"model": "RTX 4090", "vendor": "NVIDIA", "vram_gib": 24}], "gaming", None, 0, "none"),
]


def main() -> None:
    branding = (ROOT / "nix/modules/core/ouros-branding.nix").read_text(encoding="utf-8")
    assert "ouros-host-init" in branding and "share/ouros/host-init/aq-hw-profile" in branding, "ouros-host-init share bundle missing"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for label, tier, ram, gpus, profile, want_model, want_layers, want_igpu in SCENARIOS:
            fixture = root / f"{label}.json"
            target = root / label
            fixture.write_text(json.dumps({
                "hardware": {
                    "cpu": [{"vendor_name": "ARM" if "arm" in label else "AMD", "model_name": "Neoverse" if "arm" in label else "Ryzen", "cores": 8}],
                    "memory": [{"size": int(ram * 1024**3)}],
                    "graphics_card": gpus,
                }
            }))
            base = [sys.executable, CLI, "--host", "node", "--user", "_dev", "--profile", profile, "--facter", str(fixture), "--output-dir", str(target), "--json"]
            dry = json.loads(subprocess.check_output([*base, "--dry-run"], text=True))
            assert not target.exists() and dry["tier"] == tier
            assert dry["model"] == want_model and dry["gpu_layers"] == want_layers
            assert dry["igpu_vendor"] == want_igpu

            out = json.loads(subprocess.check_output(base, text=True))
            assert out["tier"] == tier and len(out["files"]) == 3
            default_nix = (target / "default.nix").read_text(encoding="utf-8")
            facts_nix = (target / "facts.nix").read_text(encoding="utf-8")
            for name in ("default.nix", "facts.nix", "home.nix"):
                path = target / name
                text = path.read_text(encoding="utf-8")
                assert "hyperd" not in text
                if PARSE:
                    subprocess.run([PARSE, "--parse", str(path)], check=True, stdout=subprocess.DEVNULL)
            assert re.search(rf'igpuVendor\s*=\s*"{want_igpu}";', facts_nix)
            want_sys = "aarch64-linux" if "arm" in label else "x86_64-linux"
            assert re.search(rf'system\s*=\s*"{want_sys}";', facts_nix)
            assert "extraArgs = lib.mkForce" not in default_nix
            if ram < 12 and profile == "ai-dev":
                assert "mySystem.roles.aiStack.enable = lib.mkForce false;" in default_nix
                assert "mySystem.mcpServers.enable = lib.mkForce false;" in default_nix
            if want_model:
                assert f"mySystem.aiStack.llamaCpp.gpuLayers = lib.mkForce {want_layers};" in default_nix
                assert 'mySystem.aiStack.llamaCpp.modelArchitecture = lib.mkForce "dense";' in default_nix
                assert 'mySystem.aiStack.llamaCpp.specType = lib.mkForce "none";' in default_nix
            print(f"PASS {label} (tier={tier}, nix_parse={bool(PARSE)})")

        existing_fixture = root / "tier0-8g.json"
        for bad, expected_msg in (
            (["--host", "../bad", "--user", "dev", "--facter", str(existing_fixture), "--dry-run"], "invalid host"),
            (["--host", "node", "--user", "Bad", "--facter", str(existing_fixture), "--dry-run"], "invalid user"),
        ):
            res = subprocess.run([sys.executable, CLI, *bad], check=False, capture_output=True, text=True)
            assert res.returncode != 0 and expected_msg in res.stderr, res.stderr
        # Overwrite protection without --force preserves existing contents
        existing_target = root / "tier0-8g"
        before = (existing_target / "default.nix").read_text(encoding="utf-8")
        res = subprocess.run(
            [sys.executable, CLI, "--host", "node", "--user", "_dev", "--facter", str(existing_fixture), "--output-dir", str(existing_target)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert res.returncode != 0 and "refusing to overwrite" in res.stderr, res.stderr
        assert (existing_target / "default.nix").read_text(encoding="utf-8") == before
        # Existing directory with only hardware-configuration.nix succeeds without --force
        hw_only = root / "hw-only-node"
        hw_only.mkdir()
        (hw_only / "hardware-configuration.nix").write_text("{ ... }: {}\n", encoding="utf-8")
        hw_res = json.loads(
            subprocess.check_output(
                [sys.executable, CLI, "--host", "hwonly", "--user", "dev", "--facter", str(existing_fixture), "--output-dir", str(hw_only), "--json"],
                text=True,
            )
        )
        assert hw_res["tier"] == 0 and (hw_only / "hardware-configuration.nix").read_text(encoding="utf-8") == "{ ... }: {}\n"
        # Facter system=aarch64-linux + BIOS/HDD/laptop traits are detected and emitted into facts.nix
        rpi_fixture = root / "rpi5.json"
        rpi_fixture.write_text(json.dumps({
            "system": "aarch64-linux",
            "firmware_type": "bios",
            "is_mobile": True,
            "storage_type": "hdd",
            "hardware": {"cpu": [{"cores": 4}], "memory": [{"size": 8 * 1024**3}], "graphics_card": []},
        }))
        rpi_res = json.loads(
            subprocess.check_output(
                [sys.executable, CLI, "--host", "rpi5", "--user", "dev", "--facter", str(rpi_fixture), "--dry-run", "--json"],
                text=True,
            )
        )
        assert rpi_res["system"] == "aarch64-linux", rpi_res
        assert rpi_res["storage_type"] == "hdd" and rpi_res["is_mobile"] is True and rpi_res["firmware_type"] == "bios", rpi_res
        assert re.search(r'storageType\s*=\s*"hdd";', rpi_res["contents"]["facts.nix"])
        assert re.search(r"isMobile\s*=\s*true;", rpi_res["contents"]["facts.nix"])
        assert re.search(r'firmwareType\s*=\s*"bios";', rpi_res["contents"]["facts.nix"])
        assert rpi_res["warnings"] == [], rpi_res
        # Missing traits in facter report emit explicit warnings rather than silently guessing
        assert len(hw_res["warnings"]) == 3, hw_res["warnings"]
        # Live probe: "Intel Corporation" must not match "ati" substring; hybrid laptop emits secondary_igpu_vendor
        hw_loader = importlib.machinery.SourceFileLoader("aq_hw_profile", str(ROOT / "scripts/deploy/aq-hw-profile"))
        hw_spec = importlib.util.spec_from_loader(hw_loader.name, hw_loader)
        assert hw_spec is not None
        hw_mod = importlib.util.module_from_spec(hw_spec)
        hw_loader.exec_module(hw_mod)
        assert hw_mod._classify_gpu_line("Intel Corporation UHD Graphics 620") == ("intel", True, True)
        live = hw_mod.probe_live_hardware(
            meminfo_text="MemTotal:       16384000 kB\n",
            cpuinfo_text="vendor_id : GenuineIntel\nmodel name : Intel Core i7\nprocessor : 0\n",
            lspci_output=(
                "00:02.0 VGA compatible controller: Intel Corporation Alder Lake-P Integrated Graphics Controller\n"
                "01:00.0 3D controller: NVIDIA Corporation AD107M [GeForce RTX 4060 Max-Q]\n"
            ),
            virt_output="none",
            nvidia_smi_output="NVIDIA GeForce RTX 4060 Laptop GPU, 8192\n",
        )
        assert live["gpu_vendor"] == "nvidia" and live["secondary_igpu_vendor"] == "intel", live
        # Verify packaged Nix-store layout works outside repo checkout
        pkg = root / "pkg"
        (pkg / "bin").mkdir(parents=True)
        (pkg / "share/ouros/host-init/_example").mkdir(parents=True)
        shutil.copy2(ROOT / "scripts/deploy/ouros-host-init", pkg / "bin/ouros-host-init")
        shutil.copy2(ROOT / "scripts/deploy/aq-hw-profile", pkg / "share/ouros/host-init/aq-hw-profile")
        for sample_name in ("default.nix.sample", "facts.nix.sample", "home.nix.sample"):
            shutil.copy2(ROOT / "nix/hosts/_example" / sample_name, pkg / "share/ouros/host-init/_example" / sample_name)
        pkg_out = root / "pkg-node"
        pkg_text = subprocess.check_output(
            [sys.executable, str(pkg / "bin/ouros-host-init"), "--host", "pkgnode", "--user", "dev", "--facter", str(existing_fixture), "--output-dir", str(pkg_out)],
            text=True,
        )
        assert "path:.#pkgnode-ai-dev" in pkg_text and (pkg_out / "default.nix").is_file()
        assert (pkg_out / "default.nix").stat().st_mode & 0o777 == 0o644
        print("PASS invalid names, overwrite protection, and packaged share layout")


if __name__ == "__main__":
    main()
