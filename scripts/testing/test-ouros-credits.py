#!/usr/bin/env python3
"""Check Ouros citation metadata and attribution coverage."""

import json
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def credits(*flags: str) -> str:
    return subprocess.check_output([ROOT / "scripts/system/ouros-credits", *flags], text=True)


def main() -> None:
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text())
    assert citation["cff-version"] == "1.2.0"
    assert citation["license"] == "AGPL-3.0-or-later"
    assert citation["title"].startswith("Ouros (")
    assert all(word in citation["message"] for word in ("cite", "credit", "NOTICE", "ouros-credits"))
    print("PASS CITATION.cff")
    ledger = json.loads(credits("--json"))
    markdown = credits("--markdown")
    plain = credits()
    assert "Inputs (" in plain and "Pins (" in plain and "Core (" in plain
    print("PASS default plain-text & auto repo-root")
    branding = (ROOT / "nix/modules/core/ouros-branding.nix").read_text()
    assert "ouros-credits" in branding and "share/ouros/credits/flake.lock" in branding
    print("PASS ouros-branding.nix packaging")
    with tempfile.TemporaryDirectory() as tmp:
        pkg = Path(tmp)
        (pkg / "bin").mkdir()
        (pkg / "share/ouros/credits").mkdir(parents=True)
        shutil.copy2(ROOT / "scripts/system/ouros-credits", pkg / "bin/ouros-credits")
        shutil.copy2(ROOT / "flake.lock", pkg / "share/ouros/credits/flake.lock")
        shutil.copy2(ROOT / "nix/pins/nvfetcher.toml", pkg / "share/ouros/credits/nvfetcher.toml")
        packaged = json.loads(subprocess.check_output([pkg / "bin/ouros-credits", "--json"], text=True))
        assert packaged["counts"] == ledger["counts"]
    print("PASS packaged share/ouros/credits fallback")
    nodes = json.loads((ROOT / "flake.lock").read_text())["nodes"]
    expected = {
        "inputs": {key for key, node in nodes.items()
                   if node.get("locked", {}).get("type") in ("github", "gitlab", "git", "tarball")},
        "pins": set(tomllib.loads((ROOT / "nix/pins/nvfetcher.toml").read_text())),
        "core": {"NixOS/nixpkgs", "Linux kernel", "System76 COSMIC", "llama.cpp", "Qdrant",
                 "PostgreSQL", "Redis", "Bubblewrap", "Open Policy Agent", "Rust", "Python", "Ruff"},
    }
    for group, names in expected.items():
        entries = ledger[group]
        assert names and len(names) == len(entries) == ledger["counts"][group]
        assert {entry["name"] for entry in entries} == names
        for entry in entries:
            assert entry["url"]
            assert f'| {entry["name"]} | [Upstream]({entry["url"]}) |' in markdown
            if group == "core":
                assert entry["support"].startswith("https://")
                assert f'[Support]({entry["support"]})' in markdown
        print(f"PASS {group} {len(entries)}")


if __name__ == "__main__":
    main()
