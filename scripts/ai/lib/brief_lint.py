#!/usr/bin/env python3
# Check a delegation brief locally before allocating a worktree or model tokens.
import argparse
import fnmatch
import glob
import os
import re
import subprocess
import sys
from pathlib import Path

# Atomic matching keeps the engine from retrying a consumed option as a bare flag.
GIT_OPTS = (r"(?:\s+(?>-[Cc]\s+\S+|--(?:git-dir|work-tree|namespace|super-prefix|config-env)(?:=|\s+)\S+"
            r"|--[\w-]+(?:=\S+)?|-\w))*")
PROTECTED_PLAN_PREFIX = ".agents/plans/"
UNITS = re.compile(r"\[!?\]?[^\]]*\]|[*?]|.", re.S)


def could_match_under(pattern: str, prefix: str) -> bool:
    """True if the fnmatch pattern can match some string beginning with prefix."""
    units = UNITS.findall(pattern)
    for index, char in enumerate(prefix):
        if index >= len(units):
            return False
        unit = units[index]
        if unit == "*":
            return True
        if not fnmatch.fnmatchcase(char, unit):
            return False
    return True


def exists_in_base(root: Path, base: str, pattern: str, globbed: bool) -> bool:
    """Existence of a path (or glob) in the commit the worktree is created from."""
    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    if not globbed:
        return git("cat-file", "-e", f"{base}:{pattern}").returncode == 0
    names = git("ls-tree", "-r", "--name-only", base).stdout.splitlines()
    return any(fnmatch.fnmatchcase(name, pattern) for name in names)


def validate(prompt: str, mode: str, root: Path, base: str = "") -> None:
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
            for clause in re.split(
                    r"[;!?]|\.(?=\s|$)|\b(?:but|then)\b", re.sub(r"(-C\s+)\.(?=\s)", r"\1_", line), flags=re.I):
                for command in re.finditer(r"\bgit" + GIT_OPTS + r"\s+(merge|fetch|pull|push)\b", clause, re.I):
                    prefix = clause[:command.start()]
                    # A prohibition ("do not", "never", ...) covers the rest of its clause, so every
                    # item of a comma/or list is prohibited unless the list restarts with "and run".
                    negated = (r"\b(?:do not|don't|never|must not)\b"
                               r"(?!.*\b(?:and|but)\s+(?:then\s+)?(?:run|execute)\b)[^.;!?]*$")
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
        entry = re.match(r"^\s*-\s+`([^`]*)`", line) if owned else None
        if entry:
            raw_path = entry[1]
            if not raw_path and mode != "safe":
                continue
            path = Path(raw_path)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError(f"line {number}: use a repository-relative path without '..'")
            literal = re.split(r"[*?\[]", raw_path, maxsplit=1)[0]
            directory_prefix = "" if path == Path(".") else f"{path.as_posix()}/"
            if mode == "safe" and (path.is_relative_to(PROTECTED_PLAN_PREFIX) or (
                    (raw_path.endswith("/") or not directory_prefix)
                    and PROTECTED_PLAN_PREFIX.startswith(directory_prefix)) or (
                    # aq-land matches owned globs with fnmatchcase, where * also spans "/".
                    literal != raw_path and could_match_under(raw_path, PROTECTED_PLAN_PREFIX))):
                raise ValueError(f"line {number}: remove protected plan path {path}")
            is_new = re.match(r"^\s*(?:\(NEW\)|NEW\b)", line[entry.end():])
            if "*" in raw_path or is_new:
                exists = True
            elif base:
                exists = exists_in_base(root, base, raw_path, literal != raw_path)
            elif literal != raw_path:
                exists = bool(glob.glob(raw_path, root_dir=root))
            else:
                exists = (root / path).exists()
            if not exists:
                raise ValueError(f"line {number}: {path} is missing; mark new paths (NEW)")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True, choices=("safe", "full-auto", "plan"))
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--base-ref", default="", help="commit the dispatch worktree is created from")
    parser.add_argument("--prompt-file", type=Path)
    args = parser.parse_args()
    try:
        prompt = args.prompt_file.read_text(encoding="utf-8") if args.prompt_file else sys.stdin.read()
        validate(prompt, args.mode, args.repo_root, args.base_ref)
    except (ValueError, OSError) as error:
        print(f"brief lint: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
