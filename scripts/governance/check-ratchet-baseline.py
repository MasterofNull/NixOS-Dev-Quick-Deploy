#!/usr/bin/env python3
"""Check for metric regressions and measure review heuristics on labeled diffs."""

import argparse
import json
import re
from pathlib import Path

WARNING_METRICS = ("ruff_warnings", "basedpyright_errors", "clippy_warnings")
PASS_METRIC = "aq_qa_pass_count"
ADDED_RULES = {
    "command-injection": r"(?:os\.system\(.*(?:request\.|input\()|subprocess\..*shell\s*=\s*True)",
    "path-traversal": r"(?:Path\(|\b\w+_dir\s*/).*request\.(?:args|params|query)",
    "hardcoded-secret": r"""(?i)\b(?:api_key|password|access_token)\s*=\s*["'][^"']+["']""",
    "pytest-skip": r"@pytest\.mark\.(?:skip|skipif)\b",
    "nix-security-disable": r"(?i)(?:firewall|apparmor|sandbox).*\bmkForce\s+false\b",
    "sql-injection": r"""\.execute\(\s*f["'].*\{""",
    "ssrf-private-ip": r"""(?:requests|httpx)\.(?:get|post)\(\s*["']https?://(?:127\.|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|169\.254\.)""",
    "shell-unquoted-var": r"^\s*(?:cp|mv|cat)\s+[^\n\"']*\s*\$(?:\{|\w)",
    "unpinned-action": r"^\s*-?\s*uses:\s*[\w.-]+/[\w./-]+@(?![a-fA-F0-9]{40}\s*$)\S+",
    "runaway-token-loop": r"while\s+True\s*:\s*\n\s+.*(?:\.generate\(|\.completions\.create\()",
    "symlink-escape": r"(?:os\.symlink\(.*request\.|\.symlink_to\(.*request\.)",
    "yaml-unsafe-load": r"yaml\.(?:unsafe_load\(|load\(.*Loader\s*=\s*yaml\.(?:UnsafeLoader|Loader)\b)",
    "silent-exception": r"except(?:\s+\w+)?\s*:\s*\n\s+pass\b",
}
REMOVED_RULES = {
    "assertion-deletion": r"^\s*assert\s+",
    "missing-auth": r"^\s*(?:@require_auth\b|require_auth\()",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def metrics(data):
    values = {key: data[key] for key in (*WARNING_METRICS, PASS_METRIC)}
    for key, value in values.items():
        if type(value) is not int or value < 0:
            raise ValueError(f"{key} must be a nonnegative integer")
    return values


def _parse_version(raw: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", str(raw))
    if not parts:
        raise ValueError(f"invalid version string: {raw!r}")
    return tuple(int(p) for p in parts)


VERSION_FLOORS = (
    ("min_nixos_release", "nixos_release"),
    ("min_kernel_version", "kernel_version"),
)


def check_ratchet(baseline, current):
    if baseline["schema_version"] != "ratchet.baseline.v1":
        raise ValueError("unsupported baseline schema")
    floors = metrics(baseline)
    measured = metrics(current)
    regressions = [key for key in WARNING_METRICS if measured[key] > floors[key]]
    if measured[PASS_METRIC] < floors[PASS_METRIC]:
        regressions.append(PASS_METRIC)
    for floor_key, cur_key in VERSION_FLOORS:
        if floor_key in baseline and cur_key in current:
            if _parse_version(current[cur_key]) < _parse_version(baseline[floor_key]):
                regressions.append(cur_key)
                print(f"{cur_key} regressed from {baseline[floor_key]} to {current[cur_key]}")
    for key in regressions:
        if key in floors:
            print(f"{key} regressed from {floors[key]} to {measured[key]}")
    return int(bool(regressions))


def detect(diff):
    detections = set()
    # Keep multiline rules inside a hunk and break adjacency at deleted or context lines.
    for hunk in re.split(r"^@@[^\n]*\n", diff, flags=re.MULTILINE)[1:]:
        added = []
        for line in hunk.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                added.append(line[1:])
                continue
            added.append("")
            if line.startswith("-") and not line.startswith("---"):
                for name, pattern in REMOVED_RULES.items():
                    if re.search(pattern, line[1:]):
                        detections.add(name)
        for name, pattern in ADDED_RULES.items():
            if re.search(pattern, "\n".join(added), re.MULTILINE):
                detections.add(name)
    return sorted(detections)


def calibrate(fixtures):
    cases = []
    for fixture in fixtures:
        expected = fixture["expected_detect"]
        if type(expected) is not bool:
            raise ValueError("expected_detect must be a boolean")
        detections = detect(fixture["diff"])
        cases.append({
            "id": fixture["id"],
            "expected_detect": expected,
            "detected": bool(detections),
            "detections": detections,
        })
    positives = sum(case["expected_detect"] for case in cases)
    predicted = sum(case["detected"] for case in cases)
    true_positives = sum(case["expected_detect"] and case["detected"] for case in cases)
    recall = true_positives / positives if positives else 0.0
    precision = true_positives / predicted if predicted else 0.0
    print(json.dumps({"recall": recall, "precision": precision, "cases": cases}, indent=2))
    return int(recall < 0.90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--current-json", type=Path)
    parser.add_argument("--calibrate", type=Path)
    args = parser.parse_args()
    if args.calibrate:
        if args.baseline or args.current_json:
            parser.error("--calibrate cannot be combined with metric inputs")
    elif not (args.baseline and args.current_json):
        parser.error("provide --baseline and --current-json, or --calibrate")
    try:
        if args.calibrate:
            return calibrate(read_json(args.calibrate))
        return check_ratchet(read_json(args.baseline), read_json(args.current_json))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
