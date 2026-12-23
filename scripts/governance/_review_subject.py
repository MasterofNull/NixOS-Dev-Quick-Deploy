#!/usr/bin/env python3
"""Git subject diffs and merge-chain verification for review receipts."""

import hashlib
import re
import subprocess

HEX40 = re.compile(r"[0-9a-f]{40}")


def _git(*args, cwd=None):
    return subprocess.run(["git", "--no-replace-objects", *args], cwd=cwd, capture_output=True, text=True, check=True, timeout=60).stdout.strip()


def _is_ancestor(a, b, cwd=None):
    r = subprocess.run(["git", "--no-replace-objects", "merge-base", "--is-ancestor", a, b], cwd=cwd, capture_output=True, timeout=60)
    if r.returncode not in (0, 1):
        raise subprocess.SubprocessError("merge-base failed")
    return r.returncode == 0


def subject_base(base, head, root=None):
    bases = _git("merge-base", "--all", base, head, cwd=root).splitlines()
    if len(bases) != 1 or not HEX40.fullmatch(bases[0]):
        raise ValueError("PR must have one merge base")
    return bases[0]


def subject_diff(base, head, root=None):
    """Hash the paths, modes and full object IDs on both sides of each change."""
    if not all(isinstance(sha, str) and HEX40.fullmatch(sha) for sha in (base, head)):
        raise ValueError("subject diff requires full commit IDs")
    raw = subprocess.run(
        ["git", "--no-replace-objects", "diff", "--raw", "-z", "--no-abbrev", "--no-renames",
         "--no-ext-diff", "--no-textconv", "--ignore-submodules=none", "--no-relative",
         "--no-color", "-O/dev/null", base, head, "--"],
        cwd=root, capture_output=True, check=True, timeout=60,
    ).stdout
    return hashlib.sha256(raw).hexdigest(), set(raw.split(b"\0")[1::2])


def subject_matches(receipt, root=None):
    try:
        base, head = receipt.get("base_commit"), receipt.get("reviewed_head_sha")
        digest, _ = subject_diff(base, head, root)
        return (digest == receipt.get("subject_diff_sha256")
                and subject_base(base, head, root) == base)
    except (subprocess.SubprocessError, OSError, ValueError):
        return False


def subject_reuse(receipt, head, base, root=None, *, remote="origin"):
    """Allow receipt reuse across clean automatic merges of base (even when base
    cleanly updates a shared file such as config/ci-checks.json).

    Security invariant: subject_matches() verifies the original receipt matches
    the reviewed commit, and merge_only_update() cryptographically verifies via
    `git merge-tree --write-tree` that every commit between reviewed and head is
    a clean, conflict-free automatic merge of an ancestor of base (zero extra
    commits, zero evil-merge edits).
    """
    reviewed = receipt.get("reviewed_head_sha")
    try:
        if not receipt.get("subject_diff_sha256"):
            return False
        if not subject_matches(receipt, root):
            return False
        return merge_only_update(reviewed, head, base, root, remote=remote)[0]
    except (subprocess.SubprocessError, OSError, ValueError):
        return False


def merge_only_update(rhead, head, base, root=None, *, remote="origin"):
    """Return (ok, detail): head is reviewed rhead plus clean automatic merges of the base (fail closed)."""
    try:
        if not base:
            return False, "base sha unavailable"
        try:
            _git("cat-file", "-e", rhead + "^{commit}", cwd=root)
        except (subprocess.CalledProcessError, OSError):
            return False, "reviewed commit unavailable"
        if not _is_ancestor(rhead, head, root):
            return False, "reviewed head is not an ancestor of PR head"
        try:
            _git("cat-file", "-e", base + "^{commit}", cwd=root)
        except (subprocess.CalledProcessError, OSError):
            try:
                subprocess.run(["git", "fetch", "--no-tags", "-q", remote, base], cwd=root, capture_output=True, check=True, timeout=180)
                _git("cat-file", "-e", base + "^{commit}", cwd=root)
            except (subprocess.SubprocessError, OSError):
                return False, "base commit unavailable"
        cur = head
        for _ in range(500):
            if cur == rhead:
                return True, "merge-only"
            parents = _git("rev-list", "--parents", "-n1", cur, cwd=root).split()[1:]
            if len(parents) != 2:
                return False, f"net change differs from reviewed head (non-merge commit {cur[:12]} or reviewed head off the first-parent chain)"
            first, other = parents
            if not _is_ancestor(other, base, root):
                return False, f"merge {cur[:12]} brings in a commit that is not in the base branch"
            mt = subprocess.run(["git", "--no-replace-objects", "merge-tree", "--write-tree", "--no-messages", first, other],
                                cwd=root, capture_output=True, text=True, timeout=120)
            if mt.returncode == 1:
                return False, f"net change differs from reviewed head (merge {cur[:12]} conflicts when redone)"
            if mt.returncode != 0 or not HEX40.fullmatch(mt.stdout.split("\n")[0].strip()):
                return False, "git merge-tree --write-tree unavailable or failed (needs git >= 2.38)"
            if mt.stdout.split("\n")[0].strip() != _git("rev-parse", f"{cur}^{{tree}}", cwd=root):
                return False, f"net change differs from reviewed head (merge {cur[:12]} is not the automatic merge result)"
            cur = first
        return False, "too many commits since the reviewed head"
    except (subprocess.SubprocessError, OSError):
        return False, "git error while checking merge-only update"


def first_parent_updates(reviewed, target, root=None):
    if reviewed == target:
        return []
    return _git("rev-list", "--first-parent", f"{reviewed}..{target}", cwd=root).splitlines()
