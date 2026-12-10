"""Import catalog envelopes and repository-pinned triage evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import cast

from advisory_origins import DEFAULT_ORIGINS, load_origins, unique_object

ROOT = Path(__file__).resolve().parents[3]
TRIAGE_PATH = ".agents/plans/cve-triage-20261002/TRIAGE.md"
GRYPE_PATH = ".grype.yaml"


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def json_entries(path: Path) -> list[dict[str, object]]:
    raw: object = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(raw, list) or any(not isinstance(entry, dict) for entry in raw):
        raise ValueError("catalog input must be a JSON array of objects")
    return cast(list[dict[str, object]], raw)


def _git(root: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True,
    ).stdout


def _triage_decision(
    origin: dict[str, str], package: str, decision: dict[str, object],
    expires_at: str | None = None,
) -> dict[str, object]:
    exposure: dict[str, object] = {
        "origin": origin,
        "subject": {"ecosystem": "nix", "package": package},
        "state": "reported",
        "affected": "unknown",
        "author": "repository triage",
        "evidence": decision,
    }
    if expires_at is not None:
        exposure["expires_at"] = expires_at
    return {
        "assertions": [{"origin": origin, "statement": decision}],
        "exposures": [exposure],
    }


def _markdown_decisions(content: str, origin: dict[str, str]) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    notes: dict[str, str] = {}
    rows: list[tuple[int, list[str]]] = []
    section = ""
    for line_number, line in enumerate(content.splitlines(), 1):
        if line.startswith("## "):
            section = line.removeprefix("## ")
        if section.startswith("Summary table") and line.startswith("|"):
            fields = [field.strip() for field in line.strip("|").split("|")]
            if fields[0] in {"package", "---"}:
                continue
            if len(fields) != 8:
                raise ValueError(f"{TRIAGE_PATH}:{line_number}: malformed triage row")
            rows.append((line_number, fields))
        if section == "Per-package evidence notes" and line.startswith("- "):
            name, separator, note = line[2:].partition(":")
            if separator:
                notes[name.strip()] = note.strip()

    if not rows:
        raise ValueError(f"{TRIAGE_PATH}: no package decisions found")
    for line_number, fields in rows:
        package, _, versions, _, _, _, lever, confidence = fields
        rationale = notes.get(package) or " | ".join(fields)
        row_origin = {
            **origin,
            "locator": f"{origin['locator']}#L{line_number}",
            "native_id": f"{TRIAGE_PATH}:{package}",
        }
        entries.append(_triage_decision(row_origin, package, {
            "revision": origin["locator"].split(":", 1)[0],
            "digest": origin["digest"],
            "package": package,
            "versions": versions,
            "rationale": rationale,
            "lever": lever,
            "confidence": confidence,
            "expiry": None,
            "flags": ["ambiguous", "undated"],
        }))
    return entries


def _grype_decisions(content: str, origin: dict[str, str]) -> list[dict[str, object]]:
    import yaml

    raw: object = yaml.safe_load(content)
    if not isinstance(raw, dict) or not isinstance(raw.get("ignore"), list):
        raise ValueError(f"{GRYPE_PATH}: expected an ignore list")
    entries: list[dict[str, object]] = []
    rules = cast(list[object], raw["ignore"])
    for index, rule in enumerate(rules, 1):
        if not isinstance(rule, dict):
            raise ValueError(f"{GRYPE_PATH}: ignore rule {index} must be a mapping")
        rule = cast(dict[str, object], rule)
        package = rule.get("package")
        rationale = rule.get("reason")
        vulnerability = rule.get("vulnerability")
        if not isinstance(package, dict) or not isinstance(package.get("name"), str):
            raise ValueError(f"{GRYPE_PATH}: ignore rule {index} requires a package name")
        package = cast(dict[str, object], package)
        name = cast(str, package["name"])
        if not name.strip() or not isinstance(rationale, str) or not rationale.strip():
            raise ValueError(f"{GRYPE_PATH}: ignore rule {index} requires a package and reason")
        expiry = None
        expires_at = None
        flags = []
        dates = re.findall(r"\bexpires=([^\s]+)", rationale)
        if len(dates) == 1 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", dates[0]):
            try:
                end = date.fromisoformat(dates[0]) + timedelta(days=1)
                expiry = dates[0]
                expires_at = datetime.combine(end, time.min, timezone.utc).isoformat()
            except (ValueError, OverflowError):
                flags.append("ambiguous")
        elif dates:
            flags.append("ambiguous")
        if expiry is None:
            flags.append("undated")
        if (not vulnerability or not package.get("version")) and "ambiguous" not in flags:
            flags.append("ambiguous")
        selector = {key: value for key, value in rule.items() if key != "reason"}
        selector_digest = digest(json.dumps(selector, sort_keys=True).encode())
        rule_origin = {
            **origin,
            "locator": f"{origin['locator']}#ignore/{index}",
            "native_id": f"{GRYPE_PATH}:{selector_digest}",
        }
        entries.append(_triage_decision(rule_origin, name, {
            "revision": origin["locator"].split(":", 1)[0],
            "digest": origin["digest"],
            "package": selector["package"],
            "selector": selector,
            "rationale": rationale,
            "expiry": expiry,
            "flags": flags,
        }, expires_at))
    return entries


def repository_triage(revision: str, root: Path = ROOT) -> list[dict[str, object]]:
    """Read the immutable revision, including when the working tree has local edits."""
    commit = _git(root, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").decode().strip()
    # The commit timestamp dates the captured repository snapshot and keeps replay stable.
    timestamp = _git(root, "show", "-s", "--format=%cI", commit).decode().strip()
    retrieved_at = datetime.fromisoformat(timestamp).astimezone(timezone.utc).isoformat()
    entries: list[dict[str, object]] = []
    for path, source, parse in (
        (TRIAGE_PATH, "internal-review-finding", _markdown_decisions),
        (GRYPE_PATH, "internal-scan", _grype_decisions),
    ):
        content = _git(root, "cat-file", "blob", f"{commit}:{path}")
        entries.extend(parse(content.decode(), {
            "source": source,
            "locator": f"{commit}:{path}",
            "retrieved_at": retrieved_at,
            "kind": "local-observation",
            "digest": digest(content),
        }))
    return entries


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="aq-triage advisory-catalog", description="Import and export advisory catalog records",
    )
    parser.add_argument("--origins", type=Path, default=DEFAULT_ORIGINS)
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import")
    sources = importer.add_mutually_exclusive_group(required=True)
    sources.add_argument("--input", type=Path, help="Import a JSON array of catalog records")
    sources.add_argument("--triage-revision", help="Import repository triage and Grype ignores from a Git revision")
    importer.add_argument(
        "--dry-run", action="store_true",
        help="Roll back imported rows. AQ ids roll back with the transaction; only the assertion ordinal identity leaves harmless gaps.",
    )
    commands.add_parser("export")
    args = parser.parse_args(argv)

    try:
        from advisory_records import AdvisoryStore, connect
        from psycopg import Error
        from yaml import YAMLError
    except ImportError as exc:
        parser.exit(1, f"{parser.prog}: requires psycopg and PyYAML: {exc}\n")

    try:
        origins = load_origins(args.origins)
        if args.command == "export":
            with connect() as connection:
                output = AdvisoryStore(connection, origins).export()
        else:
            entries = json_entries(args.input) if args.input else repository_triage(args.triage_revision)
            with connect() as connection, connection.transaction(force_rollback=args.dry_run):
                identifiers = AdvisoryStore(connection, origins).import_triage(entries)
            output = {"aq_ids": identifiers, "dry_run": args.dry_run}
        print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
    except Error as exc:
        detail = f" (SQLSTATE {exc.sqlstate})" if exc.sqlstate else ""
        parser.exit(1, f"{parser.prog}: database operation failed: {type(exc).__name__}{detail}\n")
    except (OSError, ValueError, TypeError, YAMLError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    return 0
