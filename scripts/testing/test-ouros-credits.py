#!/usr/bin/env python3
"""Check Ouros citation metadata and attribution coverage."""

import json
import subprocess
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def credits(flag: str) -> str:
    return subprocess.check_output([ROOT / "scripts/system/ouros-credits", flag,
                                    "--repo-root", ROOT], text=True)


def main() -> None:
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text())
    assert citation["cff-version"] == "1.2.0"
    assert citation["license"] == "AGPL-3.0-or-later"
    assert citation["title"].startswith("Ouros (")
    assert all(word in citation["message"] for word in ("cite", "credit", "NOTICE", "CREDITS"))
    print("PASS CITATION.cff")
    ledger = json.loads(credits("--json"))
    markdown = credits("--markdown")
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
