#!/usr/bin/env python3
# Exercise the real ladder gate in an isolated repository for each mutation.
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
GATE = Path("scripts/governance/tier0.d/check-system-ladder.sh")
DOC = Path("docs/architecture/SYSTEM-LADDER.md")
MODULE = Path("config/ladder.d/01-cicd.yaml")


def fixture(root: Path) -> None:
    paths = [GATE, DOC, Path("scripts/governance/compile-system-ladder.py"),
             Path("config/system-ladder.yaml"), Path("config/schemas/system-ladder.schema.json"),
             Path("config/generated/system-ladder.json")]
    for module in (ROOT / "config/ladder.d").glob("*.yaml"):
        paths.append(module.relative_to(ROOT))
        for rung in yaml.safe_load(module.read_bytes())["rungs"]:
            paths.extend(Path(rung["coil"][key]) for key in ("owner_ssot", "script_path"))
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / path, root / path)


def main() -> None:
    cases = {"clean": "check passed", "drift": "Generated output drift",
             "missing": "Missing or invalid repository file", "duplicate": "Duplicate rung_id",
             "newline": "Invalid rung_id"}
    for case, expected in cases.items():
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            module = yaml.safe_load((root / MODULE).read_bytes())
            rung = module["rungs"][0]
            if case == "drift":
                (root / DOC).write_text("drift\n")
            elif case == "missing":
                rung["coil"]["script_path"] = "missing-script"
            elif case == "duplicate":
                module["rungs"].append(dict(rung))
            elif case == "newline":
                rung["rung_id"] += "\n"
            if case in {"missing", "duplicate", "newline"}:
                (root / MODULE).write_text(yaml.safe_dump(module))
            result = subprocess.run([str(root / GATE)], cwd=root, check=False, text=True,
                                    capture_output=True, env={**os.environ, "REPO_ROOT": tmp})
            output = result.stdout + result.stderr
            if result.returncode != int(case != "clean") or expected not in output:
                raise AssertionError(f"{case}: exit {result.returncode}: {output}")
            print(f"{case}: {GATE} exit {result.returncode}\n{output}", end="")


if __name__ == "__main__":
    main()
