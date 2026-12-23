"""Verify review citations and check blocking finding resolutions offline."""

import re
import tokenize
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import unquote


PROBE_SPECS = {
    "Simurg@probe-security": "Review defensive controls and report concrete defects.",
    "Simurg@probe-nixos": "Review NixOS configuration and activation correctness.",
    "Simurg@probe-logic": "Review behavioral correctness and failure handling.",
    "Simurg@probe-tests": "Review test coverage for concrete regressions.",
}
SEVERITIES = {"critical", "high", "medium", "low", "info"}
BLOCKING = {"critical", "high"}


@dataclass(frozen=True)
class ProbeFinding:
    probe_id: str
    severity: str
    file: str
    line: int
    evidence_trace: list[str]
    claim: str
    confidence: float
    schema_version: str = field(default="probe.finding.v1", init=False)


def _sarif_findings(sarif):
    if isinstance(sarif, list):
        yield from sarif
        return
    for run in (sarif or {}).get("runs", []):
        for result in run.get("results", []):
            severity = result.get("properties", {}).get("severity")
            if severity is None:
                severity = {"error": "high", "warning": "medium", "note": "low"}.get(
                    result.get("level", "warning"), "info"
                )
            for location in result.get("locations", []):
                physical = location.get("physicalLocation", {})
                region = physical.get("region", {})
                yield {
                    "schema_version": "probe.finding.v1",
                    "probe_id": "tier0-sarif",
                    "severity": severity,
                    "file": unquote(physical.get("artifactLocation", {}).get("uri", "")),
                    "line": region.get("startLine"),
                    "evidence_trace": [region.get("snippet", {}).get("text", "")],
                    "claim": result.get("message", {}).get("text", ""),
                    "confidence": 1.0,
                }


def _citation(finding, root, trusted_sarif):
    file = finding.get("file")
    if not isinstance(file, str) or not file:
        raise ValueError("missing citation file")
    supplied = Path(file)
    if ".." in supplied.parts:
        raise ValueError("citation path traversal")
    path = (root / supplied).resolve()
    if not path.is_relative_to(root):
        raise ValueError("citation path escapes repository")
    if not path.is_file():
        raise ValueError("citation file does not exist or is not a regular file")
    if path.suffix == ".py":
        with tokenize.open(path) as source:
            lines = source.read().splitlines()
    else:
        lines = path.read_text(encoding="utf-8").splitlines()
    line = finding.get("line")
    if type(line) is not int or not 1 <= line <= len(lines):
        raise ValueError("citation line is outside the file")
    if not trusted_sarif:
        trace = finding.get("evidence_trace")
        if isinstance(trace, str):
            trace = [trace]
        context = "\n".join(lines[max(0, line - 4):line + 3])
        if not isinstance(trace, (list, tuple)) or not any(
            isinstance(token, str) and token.strip() and token.strip() in context
            for token in trace
        ):
            raise ValueError("no evidence_trace token matches the citation context")
    return path.relative_to(root).as_posix()


def _key(finding):
    return finding.get("file"), finding.get("line"), finding.get("severity")


def verify_findings(findings, repo_root, sarif_alerts=None) -> dict:
    """Verify probe evidence and merge supplied Tier-0 alerts by citation."""
    root = Path(repo_root).resolve()
    verified = {}
    rejected = []
    for records, trusted_sarif in ((findings, False), (_sarif_findings(sarif_alerts), True)):
        for record in records:
            if isinstance(record, ProbeFinding):
                record = asdict(record)
            if not isinstance(record, dict):
                rejected.append({"finding": record, "reason": "finding must be an object"})
                continue
            try:
                severity = record.get("severity")
                if not isinstance(severity, str) or severity.lower() not in SEVERITIES:
                    raise ValueError("invalid severity")
                normalized = {
                    **record,
                    "severity": severity.lower(),
                    "file": _citation(record, root, trusted_sarif),
                }
            except (OSError, ValueError, RuntimeError, SyntaxError) as error:
                rejected.append({**record, "reason": str(error)})
                continue
            verified.setdefault(_key(normalized), normalized)
    severities = {finding["severity"] for finding in verified.values()}
    verdict = "PASS"
    if severities & (BLOCKING | {"medium"}):
        verdict = "REQUEST_CHANGES"
    elif "low" in severities:
        verdict = "PASS_WITH_FOLLOWUPS"
    return {
        "schema_version": "judge.verdict.v1",
        "verdict": verdict,
        "verified_findings": list(verified.values()),
        "rejected_findings": rejected,
        "commit_sha": None,
    }


def verify_thread_resolutions(findings, resolutions, head_sha) -> tuple[bool, list[str]]:
    """Require a commit reference and test ID on each blocking citation."""
    problems = []
    for finding in findings:
        if finding["severity"] not in BLOCKING:
            continue
        for resolution in resolutions or []:
            if _key(resolution) != _key(finding):
                continue
            sha = resolution.get("commit_sha")
            test_id = resolution.get("test_id")
            if (
                isinstance(sha, str) and sha
                and (sha == head_sha or re.fullmatch(r"[0-9a-fA-F]{40}", sha))
                and isinstance(test_id, str) and test_id.strip()
            ):
                break
        else:
            file, line, severity = _key(finding)
            problems.append(f"{file}:{line} ({severity}) requires commit_sha and test_id")
    return not problems, problems
