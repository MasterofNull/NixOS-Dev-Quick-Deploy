#!/usr/bin/env python3
"""Flag repo paths named in commit bodies that the commit range does not change.

Output JSON {claims, unmatched, commits}; exit 1 when unmatched is non-empty.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys

TRAILER = re.compile(r"^(co-authored-by|signed-off-by|reviewed-by|reviewed-head-sha|review-disposition|"
                     r"reviewed-subject-sha256|acked-by|tested-by|reported-by)\s*:", re.I)
CONTEXT = re.compile(r"^\s*(root cause|file:|ref:|see\b)", re.I)
TOKEN = re.compile(r"[A-Za-z0-9_@+][A-Za-z0-9_@+./-]*")


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def tree(repo, ref):
    return set(filter(None, git(repo, "ls-tree", "-r", "--name-only", ref).split("\n")))


def candidates(body):
    for line in body.splitlines():
        if TRAILER.match(line) or CONTEXT.match(line):
            continue
        for tok in TOKEN.findall(line):
            tok = tok.rstrip(".,;:-")
            if tok:
                yield tok


DECL = r'systemd\.services\."?[A-Za-z0-9_@-]+'


def unit_map(repo, refs):
    """Map declared systemd service name -> .nix files declaring it, across refs."""
    units = {}
    for ref in refs:
        r = subprocess.run(["git", "-C", repo, "grep", "-oE", "-e", DECL, ref, "--", "*.nix"], capture_output=True, text=True)
        for line in r.stdout.splitlines():
            _, path, decl = line.split(":", 2)
            name = decl.split("systemd.services.", 1)[1].strip('"')
            units.setdefault(name, set()).add(path)
    return units


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--repo", default=".")
    a = ap.parse_args()
    files = tree(a.repo, a.head) | tree(a.repo, a.base)
    by_name = {}
    for f in files:
        by_name.setdefault(f.rsplit("/", 1)[-1], []).append(f)
    changed = set(filter(None, git(a.repo, "diff", "--name-only", f"{a.base}...{a.head}").split("\n")))
    shas = [s for s in git(a.repo, "rev-list", f"{a.base}..{a.head}").split() if s]
    claims = {}
    units = unit_map(a.repo, (a.head, a.base))
    for sha in shas:
        for tok in candidates(git(a.repo, "log", "-1", "--format=%B", sha)):
            for path in units.get(tok[:-8] if tok.endswith(".service") else tok, ()):
                claims.setdefault(path, []).append(sha[:9])
            if tok in files:
                path = tok
            elif "/" not in tok and len(by_name.get(tok, [])) == 1 and by_name[tok][0].startswith("scripts/"):
                path = by_name[tok][0]
            else:
                continue
            claims.setdefault(path, []).append(sha[:9])
    unmatched = sorted(p for p in claims if p not in changed)
    print(json.dumps({"claims": sorted(claims), "unmatched": unmatched, "commits": len(shas)}, indent=2))
    return 1 if unmatched else 0


if __name__ == "__main__":
    sys.exit(main())
