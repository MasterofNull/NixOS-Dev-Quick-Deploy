#!/usr/bin/env python3
"""Activation manifest gate (Rules 15/23, P5.2).

Validates config/activation-manifest.json and requires every NEW runtime
entrypoint (relative to a base ref, or the index with --staged) to be named in it.

Per-entry checks: entrypoint exists; live_caller exists and references the
entrypoint's basename/stem; health_signal "<path>:<symbol>" file exists and holds
the symbol; a non-null `enable` option is set to true somewhere under nix/ (never in
options.nix or the declaring module). A valid dated `deferral` excuses the
live_caller-reference and enable checks only; a deferral older than 90 days is a
WARN (time-based signals never block commits, Rule 19 corollary).

Enable-on-merge (owner directive 2026-12-03): a NEW `mkEnableOption` added by the change must
be set to true under nix/ in the same change, or be covered by a manifest entry whose `enable`
names it and whose `deferral` carries date, reason and review_by (YYYY-MM-DD).

Nix comments and string bodies are ignored. With --staged, all checked files
are read from the index.

Enable matching checks complete dotted or nested attribute paths in module
config, including simple `mkIf` attrset wrappers and literal `true` values with
an optional `mkDefault` or `mkForce`. Conditional truth, computed values and
merge precedence require Nix evaluation.

Consumer guard (Rules 15/23): every entry carries `consumers`, a list of
{path, kind[, ref]} with kind in caller|unit|timer|route|test-only. Each path must be a file whose code
(excluding comment lines and shell echo/printf messages) names the entrypoint basename/stem, or the explicit `ref` token.
An entry with no production consumer (caller|unit|timer|route) must carry a non-empty
`unfinished_reason`, `owner_next_step` (wire|archive) and a `review_by` date, and is
counted in the printed "unfinished" summary; test-only never counts as a consumer.
A past review_by is a WARN only.
"""
import argparse
import json
import re
import subprocess
import sys
from bisect import bisect_right
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from clean_git_env import clean_git_env  # noqa: E402

TAG = "[activation-manifest]"
STALE_DAYS = 90
PROD_KINDS = {"caller", "unit", "timer", "route"}
CONSUMER_KINDS = PROD_KINDS | {"test-only"}
NEXT_STEPS = {"wire", "archive"}
MANIFEST_REL = "config/activation-manifest.json"
SYSTEMD_RE = re.compile(r'systemd\.(?:user\.)?services\.("?)([A-Za-z0-9_@-]+)\1')

fails = []
warns = []


def fail(msg):
    fails.append(msg)
    print(f"{TAG} FAIL: {msg}")


def warn(msg):
    warns.append(msg)
    print(f"{TAG} WARN: {msg}")


def git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                       env=clean_git_env())
    if check and r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"git {' '.join(args)} failed")
    return r.stdout


def read(repo, rel):
    path = repo / rel
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None
    except OSError:
        return None


def valid_deferral(d):
    if not isinstance(d, dict):
        return None
    try:
        when = datetime.strptime(str(d.get("date", "")), "%Y-%m-%d").date()
    except ValueError:
        return None
    if not str(d.get("reason", "")).strip():
        return None
    return when


_STRIP_RE = re.compile(r"""/\*.*?\*/|"(?:\\.|[^"\\])*"|''(?:'''|''\$|''\\.|'(?!')|[^'])*''|#[^\n]*""", re.S)


def strip_nix(text):
    """Blank comments and string bodies, keeping line numbers, so textual matches only see code."""
    def repl(m):
        tok = m.group(0)
        return ('""' if tok[0] in "\"'" else " ") + "\n" * tok.count("\n")
    return _STRIP_RE.sub(repl, text)


def git_show(repo, ref, rel):
    r = subprocess.run(["git", "-C", str(repo), "show", f"{ref}:{rel}"], capture_output=True,
                       text=True, env=clean_git_env())
    return r.stdout if r.returncode == 0 else None


def snapshot_read(repo, rel, staged):
    return git_show(repo, "", rel) if staged else read(repo, rel)


def nix_texts(repo, staged):
    """rel -> comment-stripped text of every nix/*.nix; the index when staged, else the tree."""
    out = {}
    if staged:
        for rel in git(repo, "ls-files", "--cached", "--", "nix").split():
            if rel.endswith(".nix"):
                out[rel] = strip_nix(git_show(repo, "", rel) or "")
        return out
    for p in sorted((repo / "nix").rglob("*.nix")):
        out[p.relative_to(repo).as_posix()] = strip_nix(p.read_text(encoding="utf-8", errors="replace"))
    return out


ATTR = r"[A-Za-z_][A-Za-z0-9_'-]*"
TOKEN_RE = re.compile(
    rf"(?P<path>(?<![\w'.-]){ATTR}(?:\s*\.\s*{ATTR})*)\s*=\s*(?:"
    r"(?P<open>(?:(?:lib\.)?mkIf\s+(?:\([^{};]*\)|[^\s{};]+)\s+)?\{)"
    r"|(?P<enable>(?:(?:lib\.)?(?:mkDefault|mkForce)\s+)?true\s*;)"
    r"|(?P<declare>(?:lib\.)?mkEnableOption\b))"
    r"|(?P<brace>[{}])|(?P<unresolved>\bmkEnableOption\b)"
)


def option_bindings(text):
    stack = []
    for match in TOKEN_RE.finditer(text):
        kind = match.lastgroup
        if kind == "open":
            stack.append(re.sub(r"\s+", "", match["path"]))
        elif kind == "brace":
            if match[0] == "{":
                stack.append(None)
            elif stack:
                stack.pop()
        else:
            path = match["path"]
            full = ".".join(filter(None, [*stack, re.sub(r"\s+", "", path)])) if path else None
            yield match, full


def enable_paths(texts):
    enabled = set()
    for rel, text in texts.items():
        if rel == "nix/modules/core/options.nix":
            continue
        declared_here, configured_here = set(), set()
        for match, path in option_bindings(text):
            if path is None:
                continue
            if match.lastgroup == "declare" and path.startswith("options."):
                declared_here.add(path.removeprefix("options."))
            elif match.lastgroup == "enable" and not path.startswith("options."):
                configured_here.add(path.removeprefix("config."))
        enabled.update(configured_here - declared_here)
    return enabled


def declared_options(stripped):
    """Yield each declaration's line span and its option path, if resolvable."""
    newlines = [m.start() for m in re.finditer("\n", stripped)]
    for match, path in option_bindings(stripped):
        if match.lastgroup in ("declare", "unresolved"):
            first = bisect_right(newlines, match.start()) + 1
            last = bisect_right(newlines, match.end() - 1) + 1
            opt = path.removeprefix("options.") if path and path.startswith("options.") else None
            yield first, last, opt


def deferral_with_review(features, opt):
    for f in features:
        d = f.get("deferral")
        if f.get("enable") == opt and valid_deferral(d):
            try:
                datetime.strptime(str(d.get("review_by", "")), "%Y-%m-%d")
                return True
            except ValueError:
                return False
    return False


def check_entries(repo, features, enabled, staged):
    for i, f in enumerate(features):
        name = f.get("feature") or f"#{i}"
        ep, lc, hs = f.get("entrypoint"), f.get("live_caller"), f.get("health_signal")
        if not (ep and lc and hs):
            fail(f"{name}: entrypoint, live_caller and health_signal are required")
            continue
        deferral = f.get("deferral")
        when = valid_deferral(deferral) if deferral else None
        if deferral and when is None:
            fail(f"{name}: deferral needs a valid YYYY-MM-DD date and non-empty reason")
        if when and (date.today() - when).days > STALE_DAYS:
            warn(f"{name}: deferral from {when} is older than {STALE_DAYS} days "
                 f"(tracking: {deferral.get('tracking', 'none')})")
        if snapshot_read(repo, ep, staged) is None:
            fail(f"{name}: entrypoint {ep} does not exist")
        lc_text = snapshot_read(repo, lc, staged)
        if lc_text is None:
            fail(f"{name}: live_caller {lc} does not exist")
        elif not when:
            base = Path(ep).name
            if base not in lc_text and Path(ep).stem not in lc_text:
                fail(f"{name}: live_caller {lc} does not reference {base}")
        path, _, symbol = hs.partition(":")
        hs_text = snapshot_read(repo, path, staged)
        if hs_text is None:
            fail(f"{name}: health_signal file {path} does not exist")
        elif not symbol or symbol not in hs_text:
            fail(f"{name}: health_signal symbol '{symbol}' not found in {path}")
        enable = f.get("enable")
        if enable and not when and enable not in enabled:
            fail(f"{name}: option {enable} is set to true nowhere under nix/ and no deferral")
        if when:
            print(f"{TAG} deferred: {name} ({when})")


SHELL_DIAGNOSTIC_RE = re.compile(
    r"""^[ \t]*(?:(?:builtin|command)[ \t]+)?(?:echo|printf)(?=[ \t]|$)"""
    r"""(?:[^;&|"'`\n]+|"(?:\\.|[^"\\])*"|'[^']*'|`[^`]*`)*""",
    re.M,
)
SHELL_SUBSTITUTION = r"\$\([^)]*\)|`[^`]*`"
SHELL_ARGUMENT_RE = re.compile(
    rf"""\\.|(?<=\s)\#[^\n]*|'[^']*'|(?P<quoted>"(?:\\.|[^"\\])*")|(?P<command>{SHELL_SUBSTITUTION})"""
)
SHELL_QUOTED_SUBSTITUTION_RE = re.compile(rf"\\.|(?P<command>{SHELL_SUBSTITUTION})")


def diagnostic_commands(match):
    commands = []
    for arg in SHELL_ARGUMENT_RE.finditer(match[0]):
        if arg["quoted"]:
            commands.extend(m["command"] for m in SHELL_QUOTED_SUBSTITUTION_RE.finditer(arg["quoted"])
                            if m["command"])
        elif arg["command"]:
            commands.append(arg["command"])
    return "\n".join(commands)


def consumer_code(path, text):
    """Ignore full-line comments and standalone shell diagnostic text."""
    is_shell = Path(path).suffix in (".sh", ".bash") or re.match(r"#![^\n]*\b(?:ba|da|z|k)?sh\b", text)
    if is_shell:
        text = SHELL_DIAGNOSTIC_RE.sub(diagnostic_commands, text.replace("\\\n", ""))
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(("#", "//")))


def check_consumers(repo, features, staged):
    """Return names of entries with no production consumer (unfinished)."""
    unfinished = []
    for i, f in enumerate(features):
        name = f.get("feature") or f"#{i}"
        cons = f.get("consumers")
        if not isinstance(cons, list):
            fail(f"{name}: `consumers` list is required (use [] when there is none)")
            continue
        ep = str(f.get("entrypoint") or "")
        prod = False
        for c in cons:
            path = c.get("path") if isinstance(c, dict) else None
            kind = c.get("kind") if isinstance(c, dict) else None
            if not path or kind not in CONSUMER_KINDS:
                fail(f"{name}: consumer {c!r} needs a path and kind in {sorted(CONSUMER_KINDS)}")
                continue
            body = snapshot_read(repo, path, staged)
            if body is None:
                fail(f"{name}: consumer path {path} is not an existing file")
                continue
            # A consumer must actually reference the capability: its entrypoint basename/stem, or an
            # explicit `ref` token (a route path, unit name, ...) that appears in the file's code.
            ref = c.get("ref")
            tokens = [ref] if ref else [Path(ep).name, Path(ep).stem]
            body = consumer_code(path, body)
            if not any(t and t in body for t in tokens):
                fail(f"{name}: consumer {path} does not reference {tokens[0]!r}"
                     + ("" if ref else " (add a `ref` token if it reaches the capability another way)"))
                continue
            prod = prod or kind in PROD_KINDS
        reason = f.get("unfinished_reason")
        if "unfinished_reason" in f and not (isinstance(reason, str) and reason.strip()):
            fail(f"{name}: unfinished_reason must be a non-blank string when present")
            continue
        if prod and reason is None:
            continue
        if not prod:
            unfinished.append(name)
            if reason is None:
                fail(f"{name}: no production consumer and no unfinished_reason (Rules 15/23)")
                continue
        if f.get("owner_next_step") not in NEXT_STEPS:
            fail(f"{name}: unfinished entry needs owner_next_step in {sorted(NEXT_STEPS)}")
        try:
            due = datetime.strptime(str(f.get("review_by", "")), "%Y-%m-%d").date()
        except ValueError:
            fail(f"{name}: unfinished entry needs a YYYY-MM-DD review_by")
            continue
        if due < date.today():
            warn(f"{name}: unfinished review_by {due} has passed")
    return unfinished


def resolve_base(repo, base):
    if base:
        return base
    for ref in ("origin/main", "origin/master", "main"):
        out = git(repo, "merge-base", "HEAD", ref, check=False).strip()
        if out:
            return out
    return None


def added_lines_nix(repo, diff_args):
    """Map nix file -> set of added 1-based line numbers (diff vs base/index)."""
    result = {}
    cur = None
    n = 0
    for line in git(repo, "diff", "-U0", "--no-color", *diff_args, "--", "*.nix").splitlines():
        if line.startswith("+++ b/"):
            cur = line[6:]
            # nix/tests/ holds NixOS VM-test fixtures: their node units run only inside the
            # test VM and never deploy to the host, so they are not activation entrypoints.
            if cur.startswith("nix/tests/"):
                cur = None
                continue
            result.setdefault(cur, set())
        elif line.startswith("@@") and cur:
            hunk = re.search(r"\+(\d+)", line)
            n = int(hunk.group(1)) if hunk else n
        elif line.startswith("+") and not line.startswith("+++") and cur:
            result[cur].add(n)
            n += 1
    return result


def detect_new(repo, staged, base):
    if staged:
        # While merging, compare against the incoming side: files main brought in are not
        # new in this change (Rule 19 corollary).
        merging = git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).strip()
        ref = merging or "HEAD"
        diff_args = ["--cached", ref]
        added = git(repo, "diff", *diff_args, "--name-only", "--diff-filter=A").split()
        untracked = []
    else:
        ref = resolve_base(repo, base)
        if not ref:
            warn("no base ref resolvable; new-entrypoint detection skipped")
            return []
        diff_args = [ref]
        added = git(repo, "diff", ref, "--name-only", "--diff-filter=A").split()
        untracked = git(repo, "ls-files", "--others", "--exclude-standard").split()
    new_files = sorted(set(added) | set(untracked))
    found = []
    for p in new_files:
        parts = p.split("/")
        if (len(parts) == 3 and p.startswith("scripts/ai/aq-")
                and Path(p).suffix in ("", ".py")):
            found.append(("file", p))
        elif (len(parts) == 4 and p.startswith("nix/modules/services/")
              and p.endswith(".nix") and parts[-1] != "default.nix"):
            found.append(("file", p))
    nix_adds = added_lines_nix(repo, diff_args)
    for p in untracked:
        if p.endswith(".nix") and not p.startswith("nix/tests/"):
            nix_adds[p] = set(range(1, len((read(repo, p) or "").splitlines()) + 1))
    units = set()
    for p, nos in nix_adds.items():
        text = snapshot_read(repo, p, staged) or ""
        lines = text.splitlines()
        for no in nos:
            if 0 < no <= len(lines):
                for m in SYSTEMD_RE.finditer(lines[no - 1]):
                    units.add(m.group(2))
    found += [("unit", u) for u in sorted(units)]
    for p, nos in sorted(nix_adds.items()):
        text = strip_nix(snapshot_read(repo, p, staged) or "")
        hits = [(first, opt) for first, last, opt in declared_options(text)
                if any(no in nos for no in range(first, last + 1))]
        if not hits:
            continue
        before = strip_nix(git_show(repo, ref, p) or "") if p not in untracked else ""
        existing = {opt for _, _, opt in declared_options(before) if opt}
        for no, opt in hits:
            if opt is None:
                found.append(("option", f"?{p}:{no}"))
            elif opt not in existing:
                found.append(("option", opt))
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", help="base ref (default: merge-base with origin/main)")
    ap.add_argument("--staged", action="store_true", help="compare the index")
    ap.add_argument("--repo-root", default=str(Path(__file__).resolve().parents[2]))
    args = ap.parse_args()
    repo = Path(args.repo_root).resolve()

    raw = snapshot_read(repo, MANIFEST_REL, args.staged)
    if raw is None:
        fail(f"{MANIFEST_REL} missing")
        return 1
    try:
        manifest = json.loads(raw)
        features = manifest["features"]
        assert manifest.get("schema_version") == 1 and isinstance(features, list)
    except (ValueError, KeyError, AssertionError):
        fail(f"{MANIFEST_REL} is not valid (need schema_version 1 and a features list)")
        return 1

    enabled = enable_paths(nix_texts(repo, args.staged))
    check_entries(repo, features, enabled, args.staged)
    unfinished = check_consumers(repo, features, args.staged)

    named = set()
    for f in features:
        named.update(x for x in (f.get("entrypoint"), f.get("live_caller")) if x)
    blob = json.dumps(features)
    try:
        for kind, item in detect_new(repo, args.staged, args.base):
            if kind == "file" and item not in named:
                fail(f"new entrypoint {item} has no entry in {MANIFEST_REL}")
            elif kind == "option":
                if item.startswith("?"):
                    fail(f"new mkEnableOption at {item[1:]} does not resolve to an options.* path; "
                         f"declare it as `options.<path> = {{ ... = mkEnableOption ...}}` so it can be checked")
                elif not (item in enabled or deferral_with_review(features, item)):
                    fail(f"new option {item} is not enabled under nix/ in this change; enable it "
                         f"(profile/host) or add a {MANIFEST_REL} entry with enable '{item}' and a "
                         f"deferral {{date, reason, review_by}} (enable-on-merge)")
            elif kind == "unit" and item not in blob:
                fail(f"new systemd unit '{item}' is not named in any {MANIFEST_REL} entry")
    except RuntimeError as exc:
        warn(f"new-entrypoint detection skipped: {exc}")

    print(f"{TAG} unfinished (no production consumer): {len(unfinished)}")
    for n in unfinished:
        print(f"{TAG}   unfinished: {n}")
    print(f"{TAG} {len(features)} entries, {len(fails)} fail, {len(warns)} warn")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
