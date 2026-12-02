#!/usr/bin/env python3
"""Focused CI guard for new ai-stack logical orphan candidates."""

import importlib.util
import json
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
SCANNER = REPO_ROOT / "scripts" / "ai" / "aq-integrity-scan"
BASELINE = REPO_ROOT / "config" / "aq-integrity-logical-orphans.json"


def _load_scanner_module() -> Any:
    loader = SourceFileLoader("aq_integrity_scan_baseline_helper", str(SCANNER))
    spec = importlib.util.spec_from_loader("aq_integrity_scan_baseline_helper", loader)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load integrity scanner module: {SCANNER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_baseline_metadata() -> int:
    try:
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"failed to read logical orphan baseline: {exc}", file=sys.stderr)
        return 2

    failures: list[str] = []
    for entry in baseline.get("entries", []):
        path = entry.get("path")
        if not path:
            failures.append("baseline entry missing path")
            continue
        if not (REPO_ROOT / path).exists():
            failures.append(f"baseline path no longer exists: {path}")

        classification = entry.get("classification")
        action = entry.get("action")
        rationale = entry.get("rationale", "")
        if classification == "referenced_entrypoint_candidate" and action == "keep":
            failures.append(
                f"referenced entrypoint cannot be blanket keep without coverage proof: {path}"
            )
        if rationale == "Verified entrypoint referenced externally in baseline rationale.":
            failures.append(f"generic baseline rationale hides required evidence: {path}")

    if failures:
        for failure in failures[:20]:
            print(f"LOGICAL BASELINE: {failure}", file=sys.stderr)
        if len(failures) > 20:
            print(f"... {len(failures) - 20} more logical baseline failures", file=sys.stderr)
        return 2
    return 0


def main() -> int:
    baseline_status = validate_baseline_metadata()
    if baseline_status != 0:
        return baseline_status

    scanner_mod = _load_scanner_module()
    try:
        file_count = scanner_mod.estimate_target_file_count(REPO_ROOT, include_logical=True)
    except TimeoutError as exc:
        print(
            f"FAIL: aq-integrity logical baseline file count timed out: {exc}",
            file=sys.stderr,
        )
        return 1
    derived = scanner_mod.derive_scan_timeout(file_count=file_count)
    scan_timeout = float(derived["timeout_seconds"])
    subprocess_timeout = scan_timeout + 15.0

    try:
        proc = subprocess.run(
            [
                str(SCANNER),
                "--json",
                "--timeout-seconds",
                str(scan_timeout),
                "--max-files",
                "5000",
                "--max-logical-files",
                "1500",
                "--fail-on-new-logical",
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=subprocess_timeout,
        )
    except subprocess.TimeoutExpired:
        print(
            "FAIL: aq-integrity logical baseline scan timed out after "
            f"{subprocess_timeout:.1f}s subprocess budget (derived scan budget={scan_timeout}s, "
            f"load_1m={derived['load_1m']}, cpus={derived['cpu_count']}, "
            f"target_files={derived['file_count']})",
            file=sys.stderr,
        )
        return 3
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        return proc.returncode or 1

    meta = payload.get("meta", {})
    counts = meta.get("finding_counts", {})
    if meta.get("timed_out") or meta.get("truncated"):
        reason = meta.get("timeout_reason") or ", ".join(meta.get("warnings", []))
        print(f"FAIL: aq-integrity logical baseline scan timed out/truncated: {reason}", file=sys.stderr)
        return 3

    new_items = payload.get("findings", {}).get("new_logical_orphans", [])
    print(
        "aq-integrity logical baseline: "
        f"{counts.get('logical_orphans', 0)} known, "
        f"{counts.get('new_logical_orphans', 0)} new"
    )
    if new_items:
        for item in new_items[:20]:
            print(f"NEW logical orphan: {item.get('path')} ({item.get('classification')})", file=sys.stderr)
        if len(new_items) > 20:
            print(f"... {len(new_items) - 20} more new logical orphan candidates", file=sys.stderr)
    if proc.stderr:
        sys.stderr.write(proc.stderr)
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
