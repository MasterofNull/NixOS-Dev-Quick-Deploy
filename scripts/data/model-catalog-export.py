#!/usr/bin/env python3
"""Emit downloadable models from config/model-catalog.yaml as TSV for nixos-quick-deploy.sh.

Stdlib-only (fresh hosts may lack PyYAML). Reads only single-line scalar fields
at entry level, so folded `notes: >-` blocks are ignored. Entries without a
valid hf_repo are skipped. Every value that later reaches a URL or a path is
validated here; invalid entries are dropped with a warning on stderr.

Columns (pipe-separated; pipes are stripped from free text): kind key tier hf_repo file size specs desc sha256
"""
import json
import re
import sys
from pathlib import Path

KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
SECTIONS = {"chat_models": "chat", "embedding_models": "embed"}
WANT = ("hf_repo", "file", "tier", "size", "specs", "desc", "sha256")


def scalar(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith('"'):
        try:
            return json.loads(raw)
        except ValueError:
            return raw.strip('"')
    return raw.strip("'")


def clean(text: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f|]", " ", text).strip()


def parse(path: Path):
    kind = None
    key = None
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line[0].isspace() and not line.startswith("#"):
            kind = SECTIONS.get(line.split(":", 1)[0].strip())
            key = None
            continue
        if kind is None:
            continue
        m = re.match(r"^  ([^\s:#]+):\s*$", line)
        if m:
            key = {"kind": kind, "key": m.group(1)}
            entries.append(key)
            continue
        m = re.match(r"^    (\w+):\s*(.*)$", line)
        if m and key is not None and m.group(1) in WANT:
            key[m.group(1)] = scalar(m.group(2))
    return entries


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: model-catalog-export.py <model-catalog.yaml>", file=sys.stderr)
        return 2
    for e in parse(Path(sys.argv[1])):
        if "hf_repo" not in e:
            continue
        sha = e.get("sha256", "")
        ok = (
            KEY_RE.match(e["key"])
            and REPO_RE.match(e["hf_repo"])
            and FILE_RE.match(e.get("file", ""))
            and (not sha or SHA_RE.match(sha))
        )
        if not ok:
            print(f"model-catalog-export: skipping invalid entry {e['key']!r}", file=sys.stderr)
            continue
        tier = e.get("tier", "") if e["kind"] == "chat" else "embed"
        print("|".join([e["kind"], e["key"], clean(tier), e["hf_repo"], e["file"],
                         clean(e.get("size", "")), clean(e.get("specs", "")),
                         clean(e.get("desc", e["key"])), sha]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
