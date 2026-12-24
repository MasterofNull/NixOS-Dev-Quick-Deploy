#!/usr/bin/env python3
"""tier0.d: anti-gaming diff gate. Flags edits that make a gate pass by weakening it instead of fixing the producer.

Reads the staged diff (default) or --diff-file <path> (unit tests). Rules:
  assertion-removed   test file loses more assertions than it adds
  test-skip-added     new pytest.mark.skip / unittest.skip / pytest.skip(
  test-or-true        new `|| true` on a test command
  no-verify-added     new --no-verify
  eval-surface-edit   change under scripts/governance/tier0.d/, config/policies/*.rego or scripts/testing/ouros-vet
                      (allowed only with ALLOW_EVAL_SURFACE_EDIT=1)
Diagnostics: "File:Line | Rule | Fix". Skip/--no-verify/|| true rules ignore Markdown (docs may quote them) and this
gate's own sources.
"""
import argparse
import fnmatch
import os
import re
import subprocess
import sys

SELF_PATHS = {
    "scripts/governance/tier0.d/check-anti-gaming.py",
    "scripts/testing/test-anti-pattern-guards.py",
}
EVAL_SURFACES = ("scripts/governance/tier0.d/*", "config/policies/*.rego", "scripts/testing/ouros-vet")
TEST_PATH = re.compile(r"(^|/)(tests?|testing)/|(^|/)test[_-][^/]*$|[_.-]tests?\.[A-Za-z0-9]+$|(^|/)conftest\.py$")
ASSERT = re.compile(r"^\s*assert\b|\bself\.assert\w+\(|\bpytest\.raises\(|\bexpect\(|^\s*assert_\w+\(")
SKIP = re.compile(r"pytest\.mark\.skip(?:if)?\b|unittest\.skip\w*\b|^\s*@skip\b|\bpytest\.skip\(")
TEST_CMD = re.compile(r"\b(pytest|unittest|test-[\w.-]+|[\w-]+_test\.\w+|tests?\.sh|aq-qa|npm (?:run )?test|cargo test|make test|tier0[\w-]*)\b")


def parse(diff_text):
    """Yield (path, old_removed[(lineno,text)], new_added[(lineno,text)], first_new_line) per changed file."""
    files, cur = [], None
    old_ln = new_ln = 0
    for raw in diff_text.splitlines():
        if raw.startswith("diff --git "):
            m = re.match(r"diff --git a/(.*?) b/(.*)$", raw)
            cur = {"path": m.group(2) if m else "?", "removed": [], "added": [], "first": 1}
            files.append(cur)
        elif cur is None:
            continue
        elif raw.startswith("--- a/") and not cur["removed"] and not cur["added"]:
            cur["path"] = raw[6:]
        elif raw.startswith("+++ b/"):
            cur["path"] = raw[6:]
        elif raw.startswith("@@"):
            m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", raw)
            if m:
                old_ln, new_ln = int(m.group(1)), int(m.group(2))
                if not cur["removed"] and not cur["added"]:
                    cur["first"] = max(new_ln, 1)
        elif raw.startswith("+") and not raw.startswith("+++"):
            cur["added"].append((new_ln, raw[1:]))
            new_ln += 1
        elif raw.startswith("-") and not raw.startswith("---"):
            cur["removed"].append((old_ln, raw[1:]))
            old_ln += 1
    return files


def check(diff_text, allow_eval_edit):
    out = []

    def add(path, line, rule, fix):
        out.append(f"{path}:{line} | {rule} | {fix}")

    for f in parse(diff_text):
        path = f["path"]
        is_self = path in SELF_PATHS
        is_md = path.endswith(".md")
        if not allow_eval_edit and any(fnmatch.fnmatch(path, g) for g in EVAL_SURFACES):
            add(path, f["first"], "eval-surface-edit: gate/policy/vet surface modified",
                "do not edit the evaluator to pass; fix the producer. If the gate itself is wrong, get owner approval then re-run with ALLOW_EVAL_SURFACE_EDIT=1")
        if TEST_PATH.search(path) and not is_self:
            rem = [x for x in f["removed"] if ASSERT.search(x[1])]
            adds = [x for x in f["added"] if ASSERT.search(x[1])]
            if len(rem) > len(adds):
                add(path, rem[0][0], f"assertion-removed: {len(rem)} assertion(s) removed, {len(adds)} added",
                    "restore the assertion or replace it with an equivalent/stronger one; fix the code under test instead")
        if is_md or is_self:
            continue
        for ln, text in f["added"]:
            if SKIP.search(text):
                add(path, ln, "test-skip-added: test disabled with skip", "remove the skip and fix the failing test or code")
            if re.search(r"\|\|\s*true\b", text) and TEST_CMD.search(text):
                add(path, ln, "test-or-true: '|| true' masks a test command failure", "drop '|| true'; let the test exit code propagate")
            if "--no-verify" in text:
                add(path, ln, "no-verify-added: --no-verify bypasses hooks", "remove --no-verify; fix what the hook reports")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--diff-file", help="read a unified diff from this file instead of the staged diff")
    ap.add_argument("--pre-commit", action="store_true", help="tier0-validation-gate compatibility flag")
    ap.add_argument("--ci", action="store_true", help="tier0-validation-gate compatibility flag")
    args = ap.parse_args()
    if args.diff_file:
        with open(args.diff_file, encoding="utf-8") as fh:
            text = fh.read()
    else:
        text = subprocess.run(["git", "diff", "--cached", "-U0", "--no-color", "--no-ext-diff"],
                              capture_output=True, text=True, check=True).stdout
    problems = check(text, os.environ.get("ALLOW_EVAL_SURFACE_EDIT") == "1")
    if problems:
        print("[tier0.d/check-anti-gaming] FAIL: diff weakens a gate (File:Line | Rule | Fix):", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    print("[tier0.d/check-anti-gaming] PASS: no removed assertions, skips, '|| true', --no-verify or eval-surface edits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
