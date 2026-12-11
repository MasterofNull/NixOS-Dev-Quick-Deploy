#!/usr/bin/env python3
"""Enforce the deny.toml advisories.ignore expiry policy.

Each entry must be a table with `id` and a `reason` containing
`expires: YYYY-MM-DD`; the date must be today or later and at most 90 days out.
"""
from __future__ import annotations

import re
import sys
import tomllib
from datetime import date, timedelta
from pathlib import Path

MAX_DAYS = 90
MIN_JUSTIFICATION = 10
EXPIRES = re.compile(r"expires:\s*(\d{4}-\d{2}-\d{2})")


def check(path: Path, today: date) -> list[str]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    errors: list[str] = []
    for i, entry in enumerate(data.get("advisories", {}).get("ignore", [])):
        if not isinstance(entry, dict) or not entry.get("id") or not entry.get("reason"):
            errors.append(f"ignore[{i}]: must be a table with `id` and `reason`")
            continue
        name = entry["id"]
        m = EXPIRES.search(entry["reason"])
        if not m:
            errors.append(f"{name}: reason lacks `expires: YYYY-MM-DD`")
            continue
        if len(re.sub(r"\s", "", EXPIRES.sub("", entry["reason"]))) < MIN_JUSTIFICATION:
            errors.append(f"{name}: reason needs justification text besides the expiry marker")
            continue
        try:
            exp = date.fromisoformat(m.group(1))
        except ValueError:
            errors.append(f"{name}: invalid expiry date {m.group(1)}")
            continue
        if exp < today:
            errors.append(f"{name}: expired {exp}")
        elif exp > today + timedelta(days=MAX_DAYS):
            errors.append(f"{name}: expiry {exp} is more than {MAX_DAYS} days out")
    return errors


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "deny.toml")
    errors = check(path, date.today())
    for e in errors:
        print(f"FAIL {path}: {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
