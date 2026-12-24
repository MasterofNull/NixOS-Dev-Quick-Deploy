"""Privileged mutating/action sub-router extracted from aistack.py.

Separates state-changing control, remediation, PRSI approval/execution, and
model-optimization mutation endpoints from read-only telemetry in aistack.py.
Every mutating route emits a structured audit log entry recording the route,
action, outcome, and sanitized metadata.
"""

from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import aiohttp
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter()
logger = logging.getLogger(__name__)
audit_logger = logging.getLogger("dashboard.aistack.actions.audit")


def _aistack():
    """Late-bind sibling aistack module to avoid circular imports at import time."""
    from . import aistack

    return aistack


def _audit_action(
    *,
    route: str,
    action: str,
    outcome: str,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    """Emit a structured JSON audit record for every mutating action call."""
    record: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": "aistack_mutating_action",
        "route": route,
        "action": action,
        "outcome": outcome,
    }
    if details:
        record["details"] = details
    audit_logger.info("aistack_action_audit %s", json.dumps(record, sort_keys=True, default=str))


# ---------------------------------------------------------------------------
# Request Payload Models
# ---------------------------------------------------------------------------


class HarnessMaintenancePayload(BaseModel):
    action: str = Field(
        ...,
        pattern="^(phase_plan|research_sync|catalog_sync|acceptance_checks|improvement_pass)$",
    )


class PRSIApprovalPayload(BaseModel):
    action_id: str = Field(..., min_length=4)
    decision: str = Field(..., pattern="^(approve|reject)$")
    by: str = Field(default="dashboard")
    note: Optional[str] = None


class PRSIExecutePayload(BaseModel):
    limit: int = Field(default=5, ge=1, le=50)
    dry_run: bool = False
    auto_sync: bool = True


class CreateFinetuningJobRequest(BaseModel):
    """Request body for creating a fine-tuning job."""

    base_model: str = Field(..., description="Base model to fine-tune")
    task_type: str = Field("general", description="Task type for specialization")
    training_data_path: Optional[str] = Field(None, description="Path to training data")


# ---------------------------------------------------------------------------
# Revocation Kill-Switch Rate Limiter & Endpoint
# ---------------------------------------------------------------------------

_REVOCATION_FIRE_LOCK = threading.Lock()
_REVOCATION_FIRE_ATTEMPT_TIMESTAMPS: List[float] = []
_REVOCATION_FIRE_MAX_PER_WINDOW = 5
_REVOCATION_FIRE_WINDOW_SECONDS = 60.0


def _revocation_fire_check_rate_limit() -> Optional[int]:
    """Dedicated, tight in-process cap for the kill-switch fire button."""
    now = time.monotonic()
    with _REVOCATION_FIRE_LOCK:
        cutoff = now - _REVOCATION_FIRE_WINDOW_SECONDS
        while _REVOCATION_FIRE_ATTEMPT_TIMESTAMPS and _REVOCATION_FIRE_ATTEMPT_TIMESTAMPS[0] <= cutoff:
            _REVOCATION_FIRE_ATTEMPT_TIMESTAMPS.pop(0)
        if len(_REVOCATION_FIRE_ATTEMPT_TIMESTAMPS) >= _REVOCATION_FIRE_MAX_PER_WINDOW:
            return max(1, int(_REVOCATION_FIRE_WINDOW_SECONDS - (now - _REVOCATION_FIRE_ATTEMPT_TIMESTAMPS[0])))
        _REVOCATION_FIRE_ATTEMPT_TIMESTAMPS.append(now)
        return None


@router.post("/revocation/fire")
def fire_revocation_kill_switch() -> Dict[str, Any]:
    """Owner-facing front door for the C6c revocation-epoch kill switch (fail-closed)."""
    retry_after = _revocation_fire_check_rate_limit()
    if retry_after is not None:
        _audit_action(
            route="/revocation/fire",
            action="revocation_kill_switch",
            outcome="rate_limited",
            details={"retry_after_seconds": retry_after},
        )
        raise HTTPException(
            status_code=429,
            detail={
                "fired": False,
                "reason": "too many presses — slow down",
                "retry_after_seconds": retry_after,
            },
        )

    enforcement = _aistack().get_capability_enforcement()
    lever = enforcement.get("owner_epoch_bump_lever") if isinstance(enforcement, dict) else None
    lever = lever if isinstance(lever, dict) else {}
    active_owner_keys = lever.get("active_owner_keys")
    authority_reachable = bool(lever.get("authority_reachable"))
    armed = bool(active_owner_keys) and authority_reachable

    if not armed:
        reason = (
            "lever not armed (authority unreachable)"
            if active_owner_keys and not authority_reachable
            else f"lever not armed ({active_owner_keys or 0} active signers)"
        )
        _audit_action(
            route="/revocation/fire",
            action="revocation_kill_switch",
            outcome="refused_disarmed",
            details={"active_owner_keys": int(active_owner_keys or 0), "authority_reachable": authority_reachable},
        )
        raise HTTPException(status_code=409, detail={"fired": False, "reason": reason})

    _audit_action(
        route="/revocation/fire",
        action="revocation_kill_switch",
        outcome="refused_signing_unprovisioned",
        details={"active_owner_keys": int(active_owner_keys or 0), "authority_reachable": authority_reachable},
    )
    raise HTTPException(
        status_code=409,
        detail={"fired": False, "reason": "signing not provisioned (deferred slice)"},
    )


# ---------------------------------------------------------------------------
# Harness Maintenance & System Action Endpoints
# ---------------------------------------------------------------------------


@router.post("/harness/maintenance/run")
async def run_harness_maintenance(payload: HarnessMaintenancePayload) -> Dict[str, Any]:
    """Run allowlisted harness maintenance actions from dashboard."""
    mod = _aistack()
    action_map: Dict[str, tuple[str, List[str], int]] = {
        "phase_plan": ("run-ai-harness-phase-plan.sh", [], 180),
        "research_sync": ("sync-ai-research-knowledge.sh", [], 180),
        "catalog_sync": ("sync-aidb-library-catalog.sh", [], 180),
        "acceptance_checks": ("run-acceptance-checks.sh", [], 240),
        "improvement_pass": ("run-harness-improvement-pass.sh", [], 420),
    }
    script_name, args, timeout_seconds = action_map[payload.action]
    result = await mod._run_harness_script(script_name, args=args, timeout_seconds=timeout_seconds)
    improvement_summary = mod._extract_improvement_summary(result.get("stdout", ""))
    metadata = {
        "action": payload.action,
        "script": script_name,
        "success": bool(result.get("success", False)),
        "exit_code": int(result.get("exit_code", -1)),
        "duration_ms": int(result.get("duration_ms", 0) or 0),
    }
    if improvement_summary:
        metadata.update(improvement_summary)
    _audit_action(
        route="/harness/maintenance/run",
        action=payload.action,
        outcome="ok" if result.get("success") else "failed",
        details={"script": script_name, "exit_code": metadata["exit_code"], "duration_ms": metadata["duration_ms"]},
    )
    await mod._record_telemetry_event(
        event_type="harness_improvement_pass" if payload.action == "improvement_pass" else "harness_maintenance_action",
        event_category="usage",
        severity="info" if result.get("success") else "warning",
        source="command-center-dashboard",
        message=f"Dashboard maintenance action {payload.action} completed (exit={result.get('exit_code')})",
        metadata=metadata,
        duration_ms=int(result.get("duration_ms", 0) or 0),
    )
    return {
        "action": payload.action,
        "improvement_summary": improvement_summary or None,
        **result,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/system/action")
async def run_system_action(action: str = Query(...)) -> Dict[str, Any]:
    """Execute a system-level action (rebuild, switch, rollback)."""
    commands = {
        "rebuild": ["./nixos-quick-deploy.sh", "--build-only"],
        "switch": ["./nixos-quick-deploy.sh"],
        "rollback": ["sudo", "nixos-rebuild", "rollback"],
    }

    if action not in commands:
        _audit_action(
            route="/system/action",
            action=str(action),
            outcome="rejected_invalid_action",
        )
        raise HTTPException(status_code=400, detail=f"Invalid action: {action}")

    try:
        subprocess.Popen(commands[action], cwd=str(_aistack().REPO_ROOT))
        _audit_action(
            route="/system/action",
            action=action,
            outcome="triggered",
        )
        return {
            "status": "triggered",
            "action": action,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:
        _audit_action(
            route="/system/action",
            action=action,
            outcome="error",
            details={"error_type": exc.__class__.__name__},
        )
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# PRSI Queue Sync / Approve / Execute Endpoints
# ---------------------------------------------------------------------------


@router.post("/prsi/sync")
async def sync_prsi_actions(since: str = "1d") -> Dict[str, Any]:
    """Sync PRSI queue from aq-report structured actions."""
    result = await _aistack()._run_prsi_orchestrator(["sync", "--since", since], timeout_seconds=60)
    if not result["ok"]:
        _audit_action(route="/prsi/sync", action="prsi_sync", outcome="failed", details={"since": since})
        raise HTTPException(status_code=503, detail=result["stderr"] or "prsi_sync_failed")
    _audit_action(route="/prsi/sync", action="prsi_sync", outcome="ok", details={"since": since})
    return {
        "status": "ok",
        "result": result.get("payload", {}),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/prsi/approve")
async def approve_prsi_action(payload: PRSIApprovalPayload) -> Dict[str, Any]:
    """Approve or reject a PRSI queued action."""
    args = [payload.decision, "--id", payload.action_id, "--by", payload.by]
    if payload.note:
        args.extend(["--note", payload.note])
    result = await _aistack()._run_prsi_orchestrator(args, timeout_seconds=30)
    if not result["ok"]:
        _audit_action(
            route="/prsi/approve",
            action=f"prsi_{payload.decision}",
            outcome="failed",
            details={"action_id": payload.action_id, "by": payload.by},
        )
        raise HTTPException(status_code=503, detail=result["stderr"] or "prsi_approval_failed")
    _audit_action(
        route="/prsi/approve",
        action=f"prsi_{payload.decision}",
        outcome="ok",
        details={"action_id": payload.action_id, "by": payload.by},
    )
    return {
        "status": "ok",
        "result": result.get("payload", {}),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/prsi/execute")
async def execute_prsi_actions(payload: PRSIExecutePayload) -> Dict[str, Any]:
    """Execute approved PRSI actions (optionally auto-sync first)."""
    mod = _aistack()
    sync_result = None
    if payload.auto_sync:
        sync_result = await mod._run_prsi_orchestrator(["sync", "--since", "1d"], timeout_seconds=60)
        if not sync_result["ok"]:
            _audit_action(
                route="/prsi/execute",
                action="prsi_execute",
                outcome="sync_failed",
                details={"limit": payload.limit, "dry_run": payload.dry_run},
            )
            raise HTTPException(status_code=503, detail=sync_result["stderr"] or "prsi_sync_before_execute_failed")
    args = ["execute", "--limit", str(payload.limit)]
    if payload.dry_run:
        args.append("--dry-run")
    exec_result = await mod._run_prsi_orchestrator(args, timeout_seconds=240)
    if not exec_result["ok"]:
        _audit_action(
            route="/prsi/execute",
            action="prsi_execute",
            outcome="failed",
            details={"limit": payload.limit, "dry_run": payload.dry_run},
        )
        raise HTTPException(status_code=503, detail=exec_result["stderr"] or "prsi_execute_failed")
    _audit_action(
        route="/prsi/execute",
        action="prsi_execute",
        outcome="ok",
        details={"limit": payload.limit, "dry_run": payload.dry_run, "auto_sync": payload.auto_sync},
    )
    await mod._record_telemetry_event(
        event_type="prsi_execute",
        event_category="usage",
        severity="info",
        source="command-center-dashboard",
        message=f"PRSI execute invoked (limit={payload.limit}, dry_run={payload.dry_run})",
        metadata={
            "auto_sync": payload.auto_sync,
            "sync_result": sync_result.get("payload", {}) if isinstance(sync_result, dict) else None,
            "execute_result": exec_result.get("payload", {}),
        },
    )
    return {
        "status": "ok",
        "sync_result": sync_result.get("payload", {}) if isinstance(sync_result, dict) else None,
        "execute_result": exec_result.get("payload", {}),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Model Optimization Mutation Endpoints
# ---------------------------------------------------------------------------


@router.post("/model-optimization/training-data/flush")
async def flush_training_data() -> Dict[str, Any]:
    """Flush pending training examples to disk."""
    mod = _aistack()
    try:
        sess = await mod.get_http_session()
        url = f"{mod.SERVICES['hybrid']}/control/ai-coordinator/model-optimization/training-data/flush"
        async with sess.post(url, headers=mod._hybrid_auth_headers(), timeout=mod.REQUEST_TIMEOUT) as resp:
            resp.raise_for_status()
            body = await resp.json()
        _audit_action(route="/model-optimization/training-data/flush", action="flush_training_data", outcome="ok")
        return body
    except aiohttp.ClientError as e:
        logger.error("Failed to flush training data: %s", e)
        _audit_action(
            route="/model-optimization/training-data/flush",
            action="flush_training_data",
            outcome="upstream_error",
            details={"error_type": e.__class__.__name__},
        )
        raise HTTPException(status_code=502, detail=f"Hybrid coordinator error: {e}")
    except Exception as e:
        logger.error("Failed to flush training data: %s", e)
        _audit_action(
            route="/model-optimization/training-data/flush",
            action="flush_training_data",
            outcome="error",
            details={"error_type": e.__class__.__name__},
        )
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/model-optimization/finetuning/jobs")
async def create_finetuning_job(request: CreateFinetuningJobRequest) -> Dict[str, Any]:
    """Create a new fine-tuning job."""
    mod = _aistack()
    try:
        sess = await mod.get_http_session()
        url = f"{mod.SERVICES['hybrid']}/control/ai-coordinator/model-optimization/finetuning/jobs"
        async with sess.post(
            url,
            headers=mod._hybrid_auth_headers(),
            json=request.dict(),
            timeout=mod.REQUEST_TIMEOUT,
        ) as resp:
            resp.raise_for_status()
            body = await resp.json()
        _audit_action(
            route="/model-optimization/finetuning/jobs",
            action="create_finetuning_job",
            outcome="ok",
            details={"base_model": request.base_model, "task_type": request.task_type},
        )
        return body
    except aiohttp.ClientError as e:
        logger.error("Failed to create finetuning job: %s", e)
        _audit_action(
            route="/model-optimization/finetuning/jobs",
            action="create_finetuning_job",
            outcome="upstream_error",
            details={"base_model": request.base_model, "error_type": e.__class__.__name__},
        )
        raise HTTPException(status_code=502, detail=f"Hybrid coordinator error: {e}")
    except Exception as e:
        logger.error("Failed to create finetuning job: %s", e)
        _audit_action(
            route="/model-optimization/finetuning/jobs",
            action="create_finetuning_job",
            outcome="error",
            details={"base_model": request.base_model, "error_type": e.__class__.__name__},
        )
        raise HTTPException(status_code=500, detail=str(e))
