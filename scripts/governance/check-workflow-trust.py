#!/usr/bin/env python3
"""Fail when a `pull_request_target` workflow can run pull-request code with its privileges.

`pull_request_target` runs the BASE branch's workflow with a token. Checking out or building the PR
head there hands that token to untrusted code (control-plane consolidation N8). Rules, per job of a
workflow that triggers on `pull_request_target`:

  R1  an `actions/checkout` step whose `ref:`/`repository:` names the PR head or merge commit;
  R2  a step at or after the first step that materialises the PR head (a `refs/pull` fetch,
      `pull_request.head`, `head_ref`, `merge_commit_sha`, also via workflow- or job-level `env:`)
      is ALLOWLIST-ONLY: read-only git, shell builtins that cannot execute files, and the prebuilt
      base checker invoked by an exact path (or `$BIN` assigned such a path in the same step). Anything
      else (an interpreter, a script by relative, absolute or variable path, `eval`, `.`/`source`, a
      `shell:` override, `uses:` other than checkout/artifact actions, `${{ }}` interpolation into the
      script) fails. Shell substitution (`$(...)`, backticks, process substitution) is rejected
      everywhere there, except the single read-only form `$(git rev-parse ...)` outside the checker call.

Candidate content may be read as data (`git fetch`, `git show`, `git worktree add`); it is never
built, tested or run. Comment lines are ignored. Failure masks live in check-workflow-masks.py.
"""
from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

HEAD_REF = re.compile(
    r"refs/pull/|pull_request\.head|github\.head_ref|merge_commit_sha|pull_request\.merge", re.I
)
CHECKER_PATH = re.compile(
    r"^(?:\./|\$PWD/|\$\{PWD\}/|\$GITHUB_WORKSPACE/|\$\{GITHUB_WORKSPACE\}/)?target/release/harness-contracts$"
)
BIN_VAR = re.compile(r"^\$\{?BIN\}?$")
SAFE_ARG = re.compile(r"^(?:[\w./=:@,+\-]|\$\w+|\$\{\w+\})+$")
SAFE_REVPARSE = re.compile(r'\$\(git rev-parse [\w./:^{}~$" \-]*\)')
BLOCK_SCALAR = re.compile(r"^[|>][+-]?\d*[+-]?$")
REDIRECT_OK = re.compile(r"\s*\d?>\s*/dev/null|\s*2>&1")
BUILTINS = {"set", "echo", "printf", "true", "false", "cd", "mkdir", "test", "[[", "[", ":", "exit", "return"}
GIT_SUBCMDS = {"fetch", "show", "rev-parse", "cat-file", "ls-tree", "ls-files", "merge-base", "show-ref", "diff", "log", "status", "worktree"}
GIT_C_KEYS = re.compile(r"^(core\.hooksPath|filter\.lfs\.(smudge|process|required)|advice\.detachedHead)=")
GIT_BAD_ARG = re.compile(r"^--(upload-pack|receive-pack|exec|ext-diff|textconv|open-files-in-pager)")
FORBIDDEN_ASSIGN = re.compile(r"^(PATH|IFS|BASH_ENV|ENV|SHELLOPTS|PROMPT_COMMAND|LD_\w*|GIT_\w*)$")
ALLOWED_USES = re.compile(r"actions/(checkout|upload-artifact|download-artifact)@")
KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{"}


def strip_comments(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def split_blocks(lines: list[str], start: int, key_indent: int) -> list[list[str]]:
    """Child blocks one level below `start`, split at lines of the first child's indent."""
    out: list[list[str]] = []
    child = None
    for line in lines[start + 1 :]:
        if line.strip() and _indent(line) <= key_indent:
            break
        if not line.strip():
            continue
        if child is None:
            child = _indent(line)
        if _indent(line) == child:
            out.append([line])
        elif out:
            out[-1].append(line)
    return out


def triggers_on_prt(text: str) -> bool:
    lines = strip_comments(text).splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^['\"]?on['\"]?\s*:", line):
            if "pull_request_target" in line:
                return True
            for blk in split_blocks(lines, i, 0):
                if "pull_request_target" in "\n".join(blk):
                    return True
    return False


def jobs_of(text: str) -> list[tuple[str, str, list[str]]]:
    """(job name, job-level text outside steps, step chunks) per job, found by indentation (no YAML dependency)."""
    lines = strip_comments(text).splitlines()
    result = []
    for i, line in enumerate(lines):
        if line.rstrip() != "jobs:":
            continue
        for blk in split_blocks(lines, i, 0):
            name = blk[0].strip().rstrip(":")
            steps: list[str] = []
            head = list(blk)
            for j, jl in enumerate(blk):
                if jl.strip() == "steps:":
                    steps = ["\n".join(s) for s in split_blocks(blk, j, _indent(jl))]
                    head = blk[:j]
            result.append((name, "\n".join(head), steps))
    return result


def scan_text(text: str) -> list[str]:
    """Human-readable violations for one workflow file's text."""
    if not triggers_on_prt(text):
        return []
    code = strip_comments(text)
    jobs_at = code.find("\njobs:")
    workflow_env = code[:jobs_at] if jobs_at >= 0 else code
    bad = []
    for job, job_head, steps in jobs_of(text):
        # A head ref routed through workflow- or job-level env taints every step of the job.
        candidate_seen = bool(HEAD_REF.search(workflow_env) or HEAD_REF.search(job_head))
        for n, step in enumerate(steps, 1):
            where = f"job '{job}' step {n}"
            if "actions/checkout" in step:
                refs = [
                    ln for ln in step.splitlines() if re.match(r"\s*(ref|repository)\s*:", ln.lstrip("- "))
                ]
                if any(HEAD_REF.search(r) for r in refs):
                    bad.append(f"{where}: checks out the pull-request head under pull_request_target")
                elif any("${{" in r and not re.search(r"pull_request\.base\.|github\.base_ref|github\.sha", r) for r in refs) and (
                    candidate_seen or any("env." in r for r in refs)
                ):
                    bad.append(f"{where}: checks out a dynamic ref under pull_request_target (may name the pull-request head)")
            if HEAD_REF.search(step):
                candidate_seen = True
            if candidate_seen:
                bad.extend(f"{where}: {m}" for m in _step_violations(step))
    return bad


def _step_violations(step: str) -> list[str]:
    """Allowlist check of one step that runs at or after the pull-request head is materialised."""
    out: list[str] = []
    for ln in step.splitlines():
        body = ln.lstrip("- ").strip()
        m = re.match(r"uses\s*:\s*(\S+)", body)
        if m and not ALLOWED_USES.match(m.group(1).strip("'\"")):
            out.append(f"`uses: {m.group(1)[:50]}` runs an action after the pull-request head is materialised")
        if re.match(r"['\"]?shell['\"]?\s*:", body):
            out.append("a `shell:` override after the pull-request head is materialised")
    bin_ok = {"v": False}
    for cmd in _commands(step):
        if "${{" in cmd:
            out.append(f"`{cmd.strip()[:60]}` interpolates a `${{{{ }}}}` expression into the script (use env:)")
            continue
        for seg in _segments(REDIRECT_OK.sub(" ", cmd)):
            msg = _segment_violation(seg, bin_ok)
            if msg:
                out.append(
                    f"runs `{seg.strip()[:60]}` after the pull-request head is materialised ({msg}; candidate code must be data only)"
                )
    return out


def _segments(cmd: str) -> list[str]:
    """Split one logical line at shell control operators that are outside quotes."""
    segs, cur, quote, i = [], "", None, 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            cur += c
            if c == "\\" and quote == '"' and i + 1 < len(cmd):
                cur += cmd[i + 1]
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'":
            quote = c
            cur += c
        elif c in ";|&\n":
            segs.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    segs.append(cur)
    return [s for s in segs if s.strip()]


def _unquoted_single(seg: str) -> str:
    return re.sub(r"'[^']*'", "''", seg)


def _segment_violation(seg: str, bin_ok: dict) -> str:
    plain = _unquoted_single(seg)
    toks_src = seg.strip()
    while True:
        first = toks_src.split(None, 1)
        if first and first[0] in KEYWORDS:
            toks_src = first[1] if len(first) > 1 else ""
            continue
        break
    toks_src = re.sub(r"\s+(then|do)$", "", toks_src).strip()
    if toks_src in ("", "fi", "done", "}", "then", "do", "else"):
        return ""
    try:
        toks = shlex.split(toks_src)
    except ValueError:
        return "unparseable quoting"
    if not toks:
        return ""
    stripped = SAFE_REVPARSE.sub("", plain)
    if "$(" in stripped or "`" in plain or "<(" in plain or ">(" in plain:
        return "shell substitution"
    if re.search(r"\$\{(?!\w+\})", stripped):
        return "complex parameter expansion"
    if re.search(r"[<>]", stripped.replace("[[", "").replace("]]", "")) and toks[0] not in ("[[", "["):
        return "redirection"
    name = toks[0]
    # Variable assignments (and assignment prefixes).
    am = re.match(r"^([A-Za-z_]\w*)=(.*)$", name)
    if am:
        var, val = am.groups()
        if FORBIDDEN_ASSIGN.match(var):
            return f"assigns {var}"
        if var == "BIN":
            if not CHECKER_PATH.match(val):
                return "BIN must name the prebuilt base checker"
            bin_ok["v"] = True
        elif "$(" in val or "`" in val:
            return "substitution in assignment"
        if len(toks) == 1:
            return ""
        toks = toks[1:]
        name = toks[0]
    if BIN_VAR.match(name) or CHECKER_PATH.match(name) or name == "harness-contracts":
        if BIN_VAR.match(name) and not bin_ok["v"]:
            return "$BIN is not assigned the prebuilt base checker in this step"
        if "$(" in plain or "`" in plain:
            return "substitution in a checker argument"
        for arg in toks[1:]:
            if not SAFE_ARG.match(arg):
                return f"unsafe checker argument {arg[:30]!r}"
        return ""
    if name == "git":
        i, sub = 1, None
        while i < len(toks):
            if toks[i] == "-c" and i + 1 < len(toks):
                if not GIT_C_KEYS.match(toks[i + 1]):
                    return f"git -c {toks[i + 1][:30]} is not allowlisted"
                i += 2
            elif toks[i] == "-C" and i + 1 < len(toks):
                i += 2
            else:
                sub = toks[i]
                break
        if sub not in GIT_SUBCMDS:
            return f"git {sub} is not a read-only subcommand"
        if sub == "worktree" and (i + 1 >= len(toks) or toks[i + 1] != "add"):
            return "only `git worktree add` is allowed"
        if any(GIT_BAD_ARG.match(t) for t in toks[i + 1 :]):
            return "git option that runs a program"
        return ""
    if name in BUILTINS:
        return ""
    return f"`{name}` is not an allowlisted command"


def _commands(step: str) -> list[str]:
    """Logical `run:` lines of a step (single-line or block scalar, backslash-continued, `>` folded)."""
    cmds: list[str] = []
    lines = step.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"\s*-?\s*['\"]?run['\"]?\s*:\s*(.*)$", line)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest and not BLOCK_SCALAR.match(rest):
            cmds.append(rest.strip("'\""))
            continue
        base = _indent(line)
        body_lines = []
        for body in lines[i + 1 :]:
            if body.strip() and _indent(body) <= base:
                break
            body_lines.append(body.strip())
        if rest.startswith(">"):
            cmds.append(" ".join(b for b in body_lines if b))
            continue
        cur = ""
        for b in body_lines:
            if b.endswith("\\"):
                cur += b[:-1] + " "
                continue
            cmds.append(cur + b)
            cur = ""
        if cur:
            cmds.append(cur)
    return [c for c in cmds if c.strip()]


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2]
    failures = 0
    for path in sorted((root / ".github" / "workflows").glob("*.y*ml")):
        for msg in scan_text(path.read_text()):
            print(f"{path.relative_to(root)}: {msg}", file=sys.stderr)
            failures += 1
    if failures:
        print(f"check-workflow-trust: FAIL ({failures} privileged-context violation(s))", file=sys.stderr)
        return 1
    print("check-workflow-trust: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
