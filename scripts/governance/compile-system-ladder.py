#!/usr/bin/env python3
# Compile the modular system ladder and check both published representations.
import argparse
import json
import re
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, ValidationError


def repo_file(root: Path, name: str) -> Path:
    path = (root / name).resolve()
    if Path(name).is_absolute() or not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Missing or invalid repository file: {name!r}")
    return path


def compile_ladder(root: Path) -> dict[str, bytes]:
    config = root / "config"
    schema = json.loads((config / "schemas/system-ladder.schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    manifest = yaml.safe_load((config / "system-ladder.yaml").read_bytes())
    validator.evolve(schema=schema["$defs"]["manifest"]).validate(manifest)
    rungs = []
    seen = set()
    lines = ["# System Ladder", "", "Generated from `config/system-ladder.yaml`."]
    for name in manifest["imports"]:
        module = yaml.safe_load(repo_file(config, name).read_bytes())
        validator.evolve(schema=schema["$defs"]["module"]).validate(module)
        for rung in module["rungs"]:
            rid = rung["rung_id"]
            if not re.fullmatch(r"[a-z][a-z0-9-]*", rid):
                raise ValueError(f"Invalid rung_id: {rid!r}")
            if rid in seen:
                raise ValueError(f"Duplicate rung_id: {rid}")
            seen.add(rid)
            pillar = rung["pillar"]
            if Path(name).stem.split("-", 1)[1] != pillar:
                raise ValueError(f"Unexpected pillar {pillar!r} in {name}")
            coil = rung["coil"]
            for key in ("owner_ssot", "script_path"):
                repo_file(root, coil[key])
            rungs.append(rung)
            lines.extend([
                "", f"## {rid}", "", f"Pillar: {pillar} · Stage: {rung['stage']}", "",
                "Contacts: " + "; ".join(rung["contacts"]), "",
                "Interlocks: " + "; ".join(rung["interlocks"]), "",
                f"Action: {coil['action']}", "", f"Owner SSOT: `{coil['owner_ssot']}`",
                "", f"Script: `{coil['script_path']}`", "", f"On fault: {rung['on_fault']}",
            ])
    ladder = {"version": manifest["version"], "rungs": rungs}
    validator.validate(ladder)
    return {
        "config/generated/system-ladder.json": (json.dumps(ladder, indent=2) + "\n").encode(),
        "docs/architecture/SYSTEM-LADDER.md": ("\n".join(lines) + "\n").encode(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = args.repo_root.resolve()
    try:
        for name, content in compile_ladder(root).items():
            target = root / name
            if args.write:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
            elif target.read_bytes() != content:
                raise ValueError(f"Generated output drift: {name}")
    except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
        print(f"System ladder check failed: {exc}", file=sys.stderr)
        return 1
    print("System ladder outputs written" if args.write else "System ladder check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
