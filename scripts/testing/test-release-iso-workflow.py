#!/usr/bin/env python3
"""Check the ISO release workflow and its flake package."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/release-iso.yml").read_text())
    triggers = workflow.get("on", workflow.get(True))
    assert "v*" in triggers["push"]["tags"]
    assert "workflow_dispatch" in triggers
    assert workflow["permissions"] == {"contents": "read"}
    commands: list[str] = []
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"[^@]+@[a-fA-F0-9]{40}", step["uses"])
            if "run" in step:
                commands.append(step["run"])
    shell = "\n".join(commands)
    assert not re.search(r"\$\{\{\s*(github\.event|inputs\.)", shell)
    assert "nix build .#packages.x86_64-linux.aqos-cosmic-iso" in shell
    assert "sha256sum" in shell and "SHA256SUMS" in shell
    assert "ouros-iso-manifest.json" in shell
    assert re.search(r"\baqos-cosmic-iso\s*=", (ROOT / "flake.nix").read_text())
    print("PASS: ISO workflow and flake package")


if __name__ == "__main__":
    main()
