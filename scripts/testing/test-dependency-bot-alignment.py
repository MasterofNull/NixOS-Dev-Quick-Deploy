#!/usr/bin/env python3
# Verify dependency bot ownership and the schedules that maintain pinned dependencies.
import argparse
import json
import re
from pathlib import Path

import yaml


def check(root: Path) -> None:
    config = root / ".github/renovate.json"
    assert config.is_file(), "missing .github/renovate.json"
    assert not (root / "renovate.json").exists(), "unexpected root renovate.json"
    renovate = json.loads(config.read_text())
    managers = set(renovate["enabledManagers"])
    assert managers == {"github-actions", "nix", "cargo"}, managers
    assert "templates/**" in renovate["ignorePaths"]
    assert renovate["nix"]["enabled"] is True
    assert renovate["nix"]["managerFilePatterns"] == [r"/^flake\.nix$/"]
    maintenance = renovate["lockFileMaintenance"]
    assert maintenance["enabled"] is True
    assert maintenance["schedule"] == ["* 0-5 1,15 * *"]
    assert maintenance["groupName"] == "flake-lock-train"
    age = re.fullmatch(r"(\d+) days?", renovate["minimumReleaseAge"])
    assert age and int(age[1]) >= 7
    assert renovate["ignoreUnstable"] is True
    assert 1 <= renovate["prConcurrentLimit"] <= 3
    rules = renovate["packageRules"]
    for manager, types, group in [
        ("github-actions", {"minor", "patch", "digest"}, "weekly GitHub Actions updates"),
        ("cargo", {"minor", "patch"}, "weekly Cargo updates"),
    ]:
        assert any(
            rule.get("matchManagers") == [manager]
            and set(rule["matchUpdateTypes"]) == types
            and rule.get("schedule") == ["* 0-5 * * 1"]
            and rule.get("groupName") == group
            for rule in rules
        ), f"missing weekly {manager} group"
    for section in [renovate, maintenance, *rules]:
        assert all(len(cron.split()) == 5 for cron in section.get("schedule", []))

    dependabot = yaml.safe_load((root / ".github/dependabot.yml").read_text())
    ecosystems = {entry["package-ecosystem"] for entry in dependabot["updates"]}
    assert ecosystems.isdisjoint(managers), f"bot overlap: {ecosystems & managers}"
    assert ecosystems == {"npm"}, ecosystems


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    check(args.repo_root)
    print("PASS: dependency bot ownership and schedules align")
