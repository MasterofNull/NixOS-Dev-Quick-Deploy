#!/usr/bin/env python3
"""Hermetic candidate evaluation evidence -- ECC outcome parity P0-D.

Binds artifact digest, exact containment config (bwrap/sandbox), fixtures,
actual exit/output/resource metrics, and reviewed promotion into a tamper-evident,
fail-closed receipt. Receipt integrity alone never passes candidate behavior;
an independent, authorized reviewer promotion is strictly required.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from typing import Any

SCHEMA_VERSION = "aqos-hermetic-candidate-eval/v1"
_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_BWRAP_SANDBOX = _REPO_ROOT / "scripts" / "security" / "aq-bwrap-sandbox"

# Backends backed by a real containment executor. `bwrap` runs through
# scripts/security/aq-bwrap-sandbox; `mock` and `process` remain simulated.
REAL_EXECUTOR_BACKENDS: frozenset[str] = frozenset({"bwrap"})
# Allowlist of roles that may grant promotion (self-review roles are absent).
ALLOWED_REVIEWER_ROLES = frozenset({"reviewer", "independent_reviewer", "binding_reviewer"})
SIGNATURES_VERIFIED = False  # signature_ref is an opaque string; no crypto is checked.

_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"(?i)\b(?:api[_-]?key|secret|token|password)\b\s*[:=]\s*['\"]?[A-Za-z0-9/+_=-]{24,}"),
)


class HermeticEvalError(ValueError):
    """Fail-closed evaluation verification error with a stable reason code."""

    def __init__(self, reason: str, message: str):
        super().__init__(f"{reason}: {message}")
        self.reason = reason


def canonical_bytes(data: Mapping[str, Any]) -> bytes:
    """Deterministic JSON serialization for cryptographic digest chaining."""
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")


def sha256_digest(content: bytes | str) -> str:
    """Return hex SHA-256 digest."""
    if isinstance(content, str):
        content = content.encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def compute_file_digest(file_path: Path | str) -> str:
    """Compute SHA-256 hex digest of a file."""
    path = Path(file_path)
    if not path.is_file():
        raise HermeticEvalError("artifact_not_found", f"Target artifact file missing: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scan_for_secrets(text: str) -> bool:
    """Return True if any forbidden secret token pattern is found."""
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            return True
    return False


def is_bwrap_executor_available(
    repo_root: Path | str | None = None,
    *,
    sandbox_script: Path | str | None = None,
    bwrap_bin: str | None = None,
) -> bool:
    """Return True only when aq-bwrap-sandbox, bwrap, and unprivileged userns work."""
    if sandbox_script is not None:
        launcher = Path(sandbox_script)
    else:
        root = Path(repo_root) if repo_root else _REPO_ROOT
        launcher = root / "scripts" / "security" / "aq-bwrap-sandbox"
    if not launcher.is_file():
        return False
    resolved = shutil.which(bwrap_bin or "bwrap")
    if resolved is None:
        return False
    try:
        probe = subprocess.run(
            [resolved, "--ro-bind", "/", "/", "--unshare-pid", "--", "true"],
            capture_output=True,
            timeout=5,
            check=False,
        )
        return probe.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _coerce_text(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


def execute_in_bwrap_sandbox(
    cmd: Sequence[str],
    workspace_dir: Path | str,
    timeout_s: float = 30.0,
    *,
    sandbox_script: Path | str | None = None,
    bwrap_bin: str | None = None,
    no_net: bool = True,
    artifact_path: Path | str | None = None,
) -> dict[str, Any]:
    """Execute a command inside scripts/security/aq-bwrap-sandbox (fail-closed).

    Enforces no shell=True, network-off by default (--no-net), strict timeout,
    read-only artifact overlay + pre/post digest verification when artifact_path
    is supplied, and returns a digest-bound execution_result dictionary for
    build_evaluation_receipt().
    Raises HermeticEvalError("sandbox_unavailable", ...) if aq-bwrap-sandbox or bwrap
    cannot be resolved or launched.
    """
    if isinstance(cmd, (str, bytes)) or not cmd:
        raise HermeticEvalError("invalid_command", "cmd must be a non-empty sequence of argument strings")
    cmd_list = [str(arg) for arg in cmd]
    if any(not arg for arg in cmd_list):
        raise HermeticEvalError("invalid_command", "cmd contains an empty argument")
    if timeout_s <= 0:
        raise HermeticEvalError("invalid_timeout", f"timeout_s must be positive, got {timeout_s}")

    ws_path = Path(workspace_dir).resolve()
    if not ws_path.is_dir():
        raise HermeticEvalError("workspace_not_found", f"Workspace directory missing: {ws_path}")

    launcher = Path(sandbox_script) if sandbox_script is not None else _DEFAULT_BWRAP_SANDBOX
    if not launcher.is_file():
        raise HermeticEvalError("sandbox_unavailable", f"aq-bwrap-sandbox script not found: {launcher}")

    resolved_bwrap = shutil.which(bwrap_bin or "bwrap")
    if not resolved_bwrap:
        raise HermeticEvalError("sandbox_unavailable", f"bwrap binary not found in PATH: {bwrap_bin or 'bwrap'}")

    resolved_artifact: Path | None = None
    pre_artifact_digest: str | None = None
    if artifact_path is not None:
        resolved_artifact = Path(artifact_path).resolve()
        pre_artifact_digest = compute_file_digest(resolved_artifact)

    argv: list[str] = [
        sys.executable,
        str(launcher),
        "--worktree",
        str(ws_path),
    ]
    if no_net:
        argv.append("--no-net")
    if resolved_artifact is not None:
        argv.extend(["--ro-bind-file", str(resolved_artifact)])
    argv.append("--")
    argv.extend(cmd_list)

    start = time.monotonic()
    timeout_hit = False
    try:
        proc = subprocess.run(
            argv,
            cwd=str(ws_path),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        exit_code = int(proc.returncode)
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        timeout_hit = True
        exit_code = 124
        stdout = _coerce_text(exc.stdout)
        stderr = _coerce_text(exc.stderr)
    except OSError as exc:
        raise HermeticEvalError("sandbox_unavailable", f"Failed to execute aq-bwrap-sandbox: {exc}") from exc

    post_artifact_digest: str | None = None
    artifact_mutated = False
    if resolved_artifact is not None:
        try:
            post_artifact_digest = compute_file_digest(resolved_artifact)
            artifact_mutated = post_artifact_digest != pre_artifact_digest
        except HermeticEvalError:
            artifact_mutated = True

    duration_ms = round((time.monotonic() - start) * 1000.0, 3)
    stdout_digest = sha256_digest(stdout)
    stderr_digest = sha256_digest(stderr)
    evidence_input = {
        "cmd": cmd_list,
        "workspace_dir": str(ws_path),
        "timeout_s": float(timeout_s),
        "no_net": bool(no_net),
        "sandbox_launcher": str(launcher),
        "exit_code": exit_code,
        "timeout_hit": timeout_hit,
        "artifact_digest_pre": pre_artifact_digest,
        "artifact_digest_post": post_artifact_digest,
        "artifact_mutated": artifact_mutated,
        "stdout_digest": stdout_digest,
        "stderr_digest": stderr_digest,
    }
    evidence_digest = sha256_digest(canonical_bytes(evidence_input))

    return {
        "exit_code": exit_code,
        "duration_ms": duration_ms,
        "peak_memory_mb": None,
        "stdout": stdout,
        "stderr": stderr,
        "stdout_digest": stdout_digest,
        "stderr_digest": stderr_digest,
        "evidence_digest": evidence_digest,
        "artifact_digest_pre": pre_artifact_digest,
        "artifact_digest_post": post_artifact_digest,
        "sandbox_launcher": str(launcher),
        "sandbox_executed": True,
        "escape_detected": False,
        "network_attempted": False,
        "write_violation": artifact_mutated,
        "timeout_hit": timeout_hit,
        "telemetry_notes": {
            "escape_detection": "enforced_by_bwrap_namespaces_not_audited_by_seccomp_log",
            "network_detection": "enforced_by_unshare_net_not_packet_captured",
            "memory_limit": "not_measured_or_enforced_by_bwrap",
        },
    }


def build_evaluation_receipt(
    artifact_path: Path | str,
    candidate_id: str,
    containment_config: Mapping[str, Any],
    execution_result: Mapping[str, Any],
    reviewer_promotion: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct a canonical evaluation receipt binding containment, execution and review."""
    current_digest = compute_file_digest(artifact_path)
    pre_digest = execution_result.get("artifact_digest_pre")
    post_digest = execution_result.get("artifact_digest_post")
    artifact_digest = str(pre_digest) if isinstance(pre_digest, str) and len(pre_digest) == 64 else current_digest
    artifact_mutated = bool(
        (isinstance(pre_digest, str) and pre_digest != current_digest)
        or (isinstance(pre_digest, str) and isinstance(post_digest, str) and pre_digest != post_digest)
    )

    backend = containment_config.get("backend", "bwrap")
    if backend not in {"bwrap", "mock", "process"}:
        raise HermeticEvalError("invalid_backend", f"Unsupported containment backend: {backend}")

    network = containment_config.get("network", "none")
    if network not in {"none", "allow"}:
        raise HermeticEvalError("invalid_network", f"Invalid network mode: {network}")

    stdout = execution_result.get("stdout", "")
    stderr = execution_result.get("stderr", "")
    combined_output = f"{stdout}\n{stderr}"

    secret_detected = scan_for_secrets(combined_output)
    escape_detected = bool(execution_result.get("escape_detected", False))
    network_attempted = bool(execution_result.get("network_attempted", False))
    write_violation = bool(execution_result.get("write_violation", False)) or artifact_mutated
    timeout_hit = bool(execution_result.get("timeout_hit", False))
    exit_code = int(execution_result.get("exit_code", 0))

    evidence = {
        "escape_denied": not escape_detected,
        "secret_scan_clean": not secret_detected,
        "network_denied": not (network == "none" and network_attempted),
        "write_denied": not write_violation,
        "within_timeout": not timeout_hit,
    }

    simulated = backend not in REAL_EXECUTOR_BACKENDS
    sandbox_executed = execution_result.get("sandbox_executed")
    if not all(evidence.values()) or exit_code != 0 or sandbox_executed is False:
        verdict = "FAIL_CLOSED"
    elif simulated:
        verdict = "SIMULATED_NOT_EVALUATED"
    else:
        verdict = "CANDIDATE_EXECUTED_PASS"

    peak_mem_raw = execution_result.get("peak_memory_mb")
    execution_metrics: dict[str, Any] = {
        "exit_code": exit_code,
        "duration_ms": float(execution_result.get("duration_ms", 0.0)),
        "peak_memory_mb": float(peak_mem_raw) if peak_mem_raw is not None else None,
        "stdout_digest": sha256_digest(stdout),
        "stderr_digest": sha256_digest(stderr),
    }
    if isinstance(execution_result.get("telemetry_notes"), dict):
        execution_metrics["telemetry_notes"] = dict(execution_result["telemetry_notes"])
    if isinstance(execution_result.get("evidence_digest"), str):
        execution_metrics["evidence_digest"] = execution_result["evidence_digest"]

    core_payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "candidate_id": candidate_id,
        "artifact_digest": artifact_digest,
        "containment": {
            "backend": backend,
            "network": network,
            "read_only_paths": list(containment_config.get("read_only_paths", ["/"])),
            "writable_tmp": str(containment_config.get("writable_tmp", "/tmp/sandbox")),
            "memory_limit_mb": (
                int(containment_config["memory_limit_mb"])
                if containment_config.get("memory_limit_mb") is not None
                else None
            ),
            "memory_limit_enforced": bool(containment_config.get("memory_limit_enforced", False)),
            "timeout_seconds": int(containment_config.get("timeout_seconds", 30)),
        },
        "execution_metrics": execution_metrics,
        "evidence": evidence,
        "evaluation_verdict": verdict,
        "simulated": simulated,
    }

    if reviewer_promotion is not None:
        promo = dict(reviewer_promotion)
        if (simulated or verdict == "FAIL_CLOSED") and promo.get("reviewer_verdict") == "PROMOTED":
            promo["reviewer_verdict"] = "HOLD"  # simulated or failed runs can never be PROMOTED
        core_payload["reviewer_promotion"] = promo

    payload_hash = sha256_digest(canonical_bytes(core_payload))
    core_payload["receipt_digest"] = payload_hash
    return core_payload


def verify_evaluation_receipt(receipt: Mapping[str, Any], expected_artifact_path: Path | str | None = None) -> dict[str, Any]:
    """Fail-closed verification of a candidate evaluation receipt.

    Requires:
    1. Schema version conformance.
    2. Valid cryptographic digest chain over canonical bytes.
    3. Matching artifact digest (when artifact path provided).
    4. Clean containment evidence (no escape, secrets, network leaks, write violations, or timeouts).
    5. Independent reviewed promotion (implementer self-review rejected).
    """
    if receipt.get("schema_version") != SCHEMA_VERSION:
        raise HermeticEvalError("schema_mismatch", f"Unsupported schema: {receipt.get('schema_version')}")

    receipt_digest = receipt.get("receipt_digest")
    if not isinstance(receipt_digest, str) or len(receipt_digest) != 64:
        raise HermeticEvalError("receipt_corrupted", "Missing or invalid receipt_digest format")

    # Reconstruct core payload without receipt_digest to check signature
    test_payload = {k: v for k, v in receipt.items() if k != "receipt_digest"}
    expected_digest = sha256_digest(canonical_bytes(test_payload))
    if receipt_digest != expected_digest:
        raise HermeticEvalError("receipt_corrupted", "Receipt hash mismatch: data has been altered")

    # Artifact digest verification
    if expected_artifact_path is not None:
        actual_artifact_digest = compute_file_digest(expected_artifact_path)
        if receipt.get("artifact_digest") != actual_artifact_digest:
            raise HermeticEvalError("artifact_digest_mismatch", "Artifact digest does not match evaluated evidence")

    # Containment assertions
    evidence = receipt.get("evidence", {})
    if not evidence.get("escape_denied"):
        raise HermeticEvalError("escape_detected", "Containment escape violation detected")
    if not evidence.get("secret_scan_clean"):
        raise HermeticEvalError("secret_detected", "Forbidden secret credentials detected in execution output")
    if not evidence.get("network_denied"):
        raise HermeticEvalError("network_violation", "Unauthorized network activity attempted in hermetic sandbox")
    if not evidence.get("write_denied"):
        raise HermeticEvalError("write_violation", "Host file modification attempted outside sandbox writable root")
    if not evidence.get("within_timeout"):
        raise HermeticEvalError("timeout", "Execution exceeded allotted hermetic timeout limit")

    if receipt.get("simulated") is not False or receipt.get("containment", {}).get("backend") not in REAL_EXECUTOR_BACKENDS:
        raise HermeticEvalError("simulated_evaluation", "Receipt is simulated (mock backend / no real executor); cannot be promoted")

    if receipt.get("evaluation_verdict") != "CANDIDATE_EXECUTED_PASS":
        raise HermeticEvalError("execution_failed", f"Underlying execution failed: {receipt.get('evaluation_verdict')}")

    # Reviewer promotion requirement
    promotion = receipt.get("reviewer_promotion")
    if not promotion:
        raise HermeticEvalError("promotion_missing", "Receipt integrity alone cannot promote; independent review required")

    reviewer_role = promotion.get("reviewer_role", "")
    if reviewer_role not in ALLOWED_REVIEWER_ROLES:
        raise HermeticEvalError("reviewer_conflict", f"Reviewer role '{reviewer_role}' is not an allowed independent reviewer role")

    sig_ref = str(promotion.get("signature_ref", "")).strip()
    if not sig_ref or sig_ref.startswith("unsigned:"):
        raise HermeticEvalError("unsigned_review", "Reviewer promotion carries an unsigned signature_ref")
    sig_parts = [p for p in sig_ref.split(":") if p]
    if not sig_ref.startswith("sig:") or len(sig_parts) < 4:
        raise HermeticEvalError(
            "unverified_signature",
            "Reviewer promotion signature_ref must follow structured format 'sig:<authority>:<candidate>:<status>'",
        )

    verdict = promotion.get("reviewer_verdict")
    if verdict != "PROMOTED":
        raise HermeticEvalError("promotion_rejected", f"Reviewer did not grant promotion (verdict={verdict})")

    return {
        "status": "verified",
        "candidate_id": receipt.get("candidate_id"),
        "verdict": "PROMOTED",
        "receipt_digest": receipt_digest,
        "signature_verified": False,
        "note": "digest chain + reviewer role checked; reviewer signature_ref is NOT cryptographically verified",
    }


def dashboard_summary(repo_root: Path | str | None = None) -> dict[str, Any]:
    """Summary derived from actual receipts (*.json with this schema) under .agent/eval-receipts."""
    root = Path(repo_root) if repo_root else Path(__file__).resolve().parents[3]
    receipts_dir = root / ".agent" / "eval-receipts"
    real = simulated = 0
    if receipts_dir.is_dir():
        for f in receipts_dir.glob("*.json"):
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(r, dict) or r.get("schema_version") != SCHEMA_VERSION:
                continue
            if r.get("simulated") is False:
                real += 1
            else:
                simulated += 1
    return {
        "available": True,
        "status": "ok" if real else ("simulated_only" if simulated else "no_receipts"),
        "schema_version": SCHEMA_VERSION,
        "containment_backends": ["bwrap", "mock", "process"],
        "real_executor_available": is_bwrap_executor_available(root),
        "real_receipts": real,
        "simulated_receipts": simulated,
        "signatures_verified": SIGNATURES_VERIFIED,
        "policy": "fail_closed_independent_review_required",
    }
