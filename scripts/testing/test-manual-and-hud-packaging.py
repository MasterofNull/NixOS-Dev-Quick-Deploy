#!/usr/bin/env python3
# Verify owner manual navigation, Home Manager packages and ledger retry settings.
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    base = (ROOT / "nix/home/base.nix").read_text()
    packages = base.split("home.packages = with pkgs; [", 1)[1].split("\n  ];", 1)[0]
    roles = (ROOT / "nix/modules/roles/ai-stack.nix").read_text()
    service = roles.split("systemd.services.aq-ledger-sync = {", 1)[1].split("\n      };", 1)[0]
    config = service.split("serviceConfig = {", 1)[1].split("\n        };", 1)[0]
    checks = {
        name: re.search(rf"^\s*{name}\s*(?:#.*)?$", packages, re.M)
        for name in ("zensical", "eww")
    }
    checks.update({
        "ledger start limit interval": re.search(r"^        startLimitIntervalSec = 300;", service, re.M),
        "ledger start limit burst": re.search(r"^        startLimitBurst = 3;", service, re.M),
        "ledger maximum runtime": re.search(r'^\s*RuntimeMaxSec = "1h";', config, re.M),
        "ledger service type": re.search(r'^\s*Type = "(exec|simple)";', config, re.M),
        "ledger restart policy": re.search(r'^\s*Restart = "on-failure";', config, re.M),
        "ledger retry delay": re.search(r'^\s*RestartSec = "30s";', config, re.M),
    })
    failures = [label for label, ok in checks.items() if not ok]
    if failures:
        raise SystemExit("Missing or incorrect: " + ", ".join(failures))

    manual = ROOT / "docs/manual"
    manual_config = (manual / "zensical.toml").read_text(encoding="utf-8")
    if "!!python/" in manual_config:
        raise SystemExit("Invalid !!python/ YAML tag in zensical.toml")
    project = tomllib.loads(manual_config)["project"]
    expected = [{"Owner User Manual": "index.md"},
                {"System, Language & CLI Cheat Sheet": "cheat-sheet.md"}]
    assert project["nav"] == expected, "manual navigation changed"
    for entry in project["nav"]:
        for page in entry.values():
            assert (manual / project["docs_dir"] / page).is_file(), page
    print("PASS: packages, ledger retry settings and manual navigation")


if __name__ == "__main__":
    main()
