#!/usr/bin/env python3
# Check a delegation brief locally before allocating a worktree or model tokens.
import argparse
import os
import re
import sys
from pathlib import Path


def validate(prompt: str, mode: str, root: Path) -> None:
    if not prompt.strip():
        raise ValueError("provide a non-empty brief")
    if mode != "plan":
        limit = int(os.environ.get("AQ_BRIEF_MAX_CHARS", "32000"))
        if len(prompt) > limit:
            raise ValueError(f"shorten brief to {limit} characters")

    owned = False
    fence = 0
    for number, line in enumerate(prompt.splitlines(), 1):
        if mode == "safe":
            for clause in re.split(r"[;.!?]|\b(?:but|then)\b", line, flags=re.I):
                for command in re.finditer(r"\bgit\s+(merge|fetch|pull|push)\b", clause, re.I):
                    prefix = clause[:command.start()]
                    negated = (r"\b(do not|don't|never)\s+(?:(?:run|use|execute)\s+)?`*"
                               r"(?:git\s+\w+`*\s*(?:,|\bor\b|\band\b|\bnor\b)\s*`*)*$")
                    if not re.search(negated, prefix, re.I):
                        raise ValueError(f"line {number}: remove git mutation from safe brief")
        stripped = line.strip()
        if fence:
            if re.fullmatch(rf" {{0,3}}`{{{fence},}}\s*", line):
                fence = 0
            continue
        opening = re.match(r"^ {0,3}(`{3,})[^`]*$", line)
        if opening:
            fence = len(opening.group(1))
            continue
        if re.match(r"^#{1,2}\s", stripped):
            owned = stripped == "## Owned Paths"
            continue
        entry = re.match(r"^\s*-\s+`([^`]+)`", line) if owned else None
        if entry:
            path = Path(entry[1])
            if path.is_absolute() or ".." in path.parts:
                raise ValueError(f"line {number}: use a repository-relative path without '..'")
            literal = re.split(r"[*?\[]", entry[1], maxsplit=1)[0]
            if mode == "safe" and (path.is_relative_to(".agents/plans") or (
                    # aq-land matches owned globs with fnmatchcase, where * also spans "/".
                    literal != entry[1] and ".agents/plans/".startswith(literal))):
                raise ValueError(f"line {number}: remove protected plan path {path}")
            if ("*" not in entry[1] and not re.match(r"^\s*(?:\(NEW\)|NEW\b)", line[entry.end():])
                    and not (root / path).exists()):
                raise ValueError(f"line {number}: {path} is missing; mark new paths (NEW)")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True, choices=("safe", "full-auto", "plan"))
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--prompt-file", type=Path)
    args = parser.parse_args()
    try:
        prompt = args.prompt_file.read_text(encoding="utf-8") if args.prompt_file else sys.stdin.read()
        validate(prompt, args.mode, args.repo_root)
    except (ValueError, OSError) as error:
        print(f"brief lint: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
