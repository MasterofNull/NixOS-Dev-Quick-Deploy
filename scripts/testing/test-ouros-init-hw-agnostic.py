#!/usr/bin/env python3
"""Verify ouros-host-init hardware-agnostic host generation across Tiers 0-3 and GPU vendors."""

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
    ("tier0-8g", 0, 8, [], "ai-dev", None, 0, "none"),
    ("tier1-amd-apu", 1, 16, [{"model": "AMD Radeon Graphics (Phoenix)", "vendor": "AMD"}], "ai-dev", "qwen3-4b", 0, "none"),
    ("tier1-intel-igpu", 1, 16, [{"model": "Intel Iris Xe Graphics", "vendor": "Intel"}], "ai-dev", "qwen3-4b", 0, "none"),
    ("tier1-arm-mali", 1, 16, [{"model": "ARM Mali-G610", "vendor": "ARM"}], "ai-dev", "qwen3-4b", 0, "none"),
    ("tier2-24g", 2, 24, [{"model": "AMD Radeon Graphics (Phoenix)", "vendor": "AMD"}], "ai-dev", "qwen3-4b", 0, "none"),
    ("tier3-nvidia-64g", 3, 64, [{"model": "RTX 4090", "vendor": "NVIDIA", "vram_gib": 24}], "ai-dev", "qwen3-4b", 12, "none"),
    ("minimal-profile", 2, 24, [], "minimal", None, 0, "none"),
    ("gaming-profile", 3, 32, [{"model": "RTX 4090", "vendor": "NVIDIA", "vram_gib": 24}], "gaming", None, 0, "none"),
]


def main() -> None:
    branding = (ROOT / "nix/modules/core/ouros-branding.nix").read_text(encoding="utf-8")
    assert "ouros-host-init" in branding, "ouros-host-init not packaged in ouros-branding.nix"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for label, tier, ram, gpus, profile, want_model, want_layers, want_igpu in SCENARIOS:
            fixture = root / f"{label}.json"
            target = root / label
            fixture.write_text(json.dumps({
                "hardware": {
                    "cpu": [{"vendor_name": "AMD", "model_name": "Ryzen", "cores": 8}],
                    "memory": [{"size": ram * 1024**3}],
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
            assert "extraArgs = lib.mkForce" not in default_nix
            if ram < 12 and profile == "ai-dev":
                assert "mySystem.roles.aiStack.enable = lib.mkForce false;" in default_nix
                assert "mySystem.mcpServers.enable = lib.mkForce false;" in default_nix
            if want_model:
                assert f"mySystem.aiStack.llamaCpp.gpuLayers = lib.mkForce {want_layers};" in default_nix
                assert 'mySystem.aiStack.llamaCpp.modelArchitecture = lib.mkForce "dense";' in default_nix
                assert 'mySystem.aiStack.llamaCpp.specType = lib.mkForce "none";' in default_nix
            print(f"PASS {label} (tier={tier}, nix_parse={bool(PARSE)})")

        for bad in (["--host", "../bad", "--user", "dev"], ["--host", "node", "--user", "Bad"]):
            assert subprocess.run([sys.executable, CLI, *bad], check=False, capture_output=True).returncode != 0
        # Overwrite protection without --force
        existing_fixture = root / "tier0-8g.json"
        existing_target = root / "tier0-8g"
        assert subprocess.run(
            [sys.executable, CLI, "--host", "node", "--user", "_dev", "--facter", str(existing_fixture), "--output-dir", str(existing_target)],
            check=False,
            capture_output=True,
        ).returncode != 0
        print("PASS invalid names and overwrite protection")


if __name__ == "__main__":
    main()
