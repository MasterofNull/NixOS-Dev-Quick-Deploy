#!/usr/bin/env python3
"""Check the Ouros document skills and their supporting files."""

from pathlib import Path

import yaml


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    errors = []
    for tree in (".agent", "ai-stack/agents"):
        for name in ("pdf", "pptx", "xlsx", "brand-guidelines"):
            directory = root / tree / "skills" / name
            skill = directory / "SKILL.md"
            try:
                opening, header, body = skill.read_text().split("---\n", 2)
                metadata = yaml.safe_load(header)
                if (
                    opening
                    or not isinstance(metadata, dict)
                    or metadata.get("name") != name
                    or not isinstance(metadata.get("description"), str)
                    or not metadata["description"].strip()
                    or metadata.get("license") != "AGPL-3.0-or-later"
                    or "MasterofNull" not in body
                ):
                    errors.append(f"{skill}: invalid metadata or ownership")
            except (ValueError, OSError, yaml.YAMLError) as exc:
                errors.append(f"{skill}: {exc}")
            for path in directory.rglob("*"):
                if path.is_file():
                    content = path.read_bytes()
                    if b"Anthropic, PBC" in content or b"All rights reserved" in content:
                        errors.append(f"{path}: prohibited notice")
    if errors:
        raise SystemExit("\n".join(errors))
    print("All eight document skills passed.")


if __name__ == "__main__":
    main()
