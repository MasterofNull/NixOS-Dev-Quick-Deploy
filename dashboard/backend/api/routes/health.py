"""
AI Service Health Monitoring API Routes
Provides real-time health status and metrics for all AI stack services.
"""

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from typing import List, Optional, Any, Dict
import logging
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from api.services.ai_service_health import get_health_monitor
from api.services.qa_runner import run_phase_json
from api.config.service_endpoints import HYBRID_URL

logger = logging.getLogger(__name__)

router = APIRouter()

# scripts/ai/lib sits outside the backend package tree (same pattern as approvals.py).
_LIB_DIR = Path(__file__).resolve().parents[4] / "scripts" / "ai" / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

# WebSocket connections for real-time health updates
health_connections: List[WebSocket] = []
health_lock = asyncio.Lock()

# Background task for broadcasting health updates
_broadcast_task: Optional[asyncio.Task] = None


def _load_hybrid_api_key() -> str:
    direct = os.getenv("HYBRID_API_KEY", "").strip()
    if direct:
        return direct
    key_file = os.getenv("HYBRID_API_KEY_FILE", "").strip()
    if not key_file:
        return ""
    try:
        return Path(key_file).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        logger.warning("Hybrid API key file not found: %s", key_file)
        return ""
    except OSError as exc:
        logger.warning("Failed reading hybrid API key file %s: %s", key_file, exc)
        return ""


def _hybrid_request(path: str, *, method: str = "GET", payload: Optional[dict] = None, query: Optional[dict] = None) -> dict:
    base = HYBRID_URL.rstrip("/")
    url = f"{base}{path}"
    if query:
        encoded = urlencode({key: value for key, value in query.items() if value not in {None, ""}})
        if encoded:
            url = f"{url}?{encoded}"
    headers = {"Accept": "application/json"}
    api_key = _load_hybrid_api_key()
    if api_key:
        headers["X-API-Key"] = api_key
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    request = Request(url, data=data, method=method.upper(), headers=headers)
    with urlopen(request, timeout=10.0) as response:
        return json.loads(response.read().decode("utf-8"))


# ============================================================================
# HTTP API Endpoints
# ============================================================================

@router.get("/services/all")
async def get_all_services_health():
    """Get health status for all AI services."""
    try:
        monitor = await get_health_monitor()
        health = await monitor.check_all_services()
        return health
    except Exception as e:
        logger.error(f"Failed to get all services health: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/services/{service_id}")
async def get_service_health(service_id: str):
    """Get health status for a specific service."""
    try:
        monitor = await get_health_monitor()
        health = await monitor.get_service_metrics(service_id)

        if health is None:
            raise HTTPException(status_code=404, detail=f"Service {service_id} not found")

        return health
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get service health for {service_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/categories/{category}")
async def get_category_health(category: str):
    """Get aggregated health for services in a category."""
    try:
        monitor = await get_health_monitor()
        health = await monitor.get_category_health(category)

        if "error" in health:
            raise HTTPException(status_code=404, detail=health["error"])

        return health
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get category health for {category}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/categories")
async def list_categories():
    """List all service categories."""
    from api.services.ai_service_health import AI_SERVICES

    categories = set(config["category"] for config in AI_SERVICES.values())
    return {
        "categories": sorted(categories),
        "count": len(categories),
    }


@router.get("/auto-update")
async def get_auto_update_status():
    """Unattended update pipeline state (aq-auto-update status.json); unknown != healthy."""
    import auto_update_status
    return auto_update_status.read_status()


@router.get("/aggregate")
async def get_aggregate_health():
    """Get high-level aggregate health status."""
    try:
        monitor = await get_health_monitor()
        health = await monitor.check_all_services()
        return health["aggregate"]
    except Exception as e:
        logger.error(f"Failed to get aggregate health: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# OSI Layer Health — fed by aq-qa layers{} JSON (Phase 34.1)
# ============================================================================

# In-process TTL cache + background-runner state (same pattern as aistack.py fetchQaStatus fix)
_layered_cache: Dict[str, Any] = {"result": None, "expires_at": 0.0}
_layered_running: bool = False
_LAYERED_CACHE_TTL = 900  # 15 min — aq-qa takes 300-600s on Renoir APU (includes aq-report Qwen inference)
_LAYERED_BACKGROUND_ENABLED = os.getenv("DASHBOARD_AQ_QA_BACKGROUND", "1").strip().lower() in {"1", "true", "yes", "on"}


async def _run_aq_qa_layered() -> Dict[str, Any]:
    """Run aq-qa 0 through the shared single-flight service."""
    return await run_phase_json("0", timeout_s=600.0, normalize_dashboard_confined=True)


async def _run_aq_qa_layered_background() -> None:
    """Run aq-qa --json in background and populate _layered_cache. Never raises."""
    global _layered_running
    try:
        data = await _run_aq_qa_layered()
        _layered_cache["result"] = data
        _layered_cache["expires_at"] = time.monotonic() + _LAYERED_CACHE_TTL
        logger.info("OSI layer health cache populated: %s passed, %s failed",
                    data.get("passed", "?"), data.get("failed", "?"))
    except Exception as exc:
        logger.error("OSI layer background aq-qa failed: %s", exc)
    finally:
        _layered_running = False


def _load_persisted_qa_results() -> Optional[Dict[str, Any]]:
    """Load latest verified QA evidence from disk into dashboard cache format."""
    try:
        from qa_evidence_store import QAEvidenceStore
        store = QAEvidenceStore.production()
        latest = store.read_latest(max_age_seconds=86400 * 7)
        results = latest.payload.get("results")
        if isinstance(results, dict) and results.get("tests"):
            from api.services.qa_runner import _normalize_dashboard_confined_phase0, _recount
            data = dict(results)
            _recount(data)
            _normalize_dashboard_confined_phase0(data)
            return data
    except Exception as exc:
        logger.debug("Could not read persisted QA evidence: %s", exc)
    return None


@router.get("/layered")
async def get_layered_health():
    """
    OSI Layer Health — returns aq-qa phase-0 results grouped by layer.
    Non-blocking: returns {pending:true} on cold cache while background task runs.

    Response shape:
      {
        "phase": "0",
        "passed": N, "failed": N, "skipped": N, "duration_s": N,
        "degraded_confidence": false,
        "layers": {
          "1": [{"layer": 1, "id": "...", "status": "PASS", "description": "..."}],
          ...
        },
        "cached": bool,
        "pending": bool,
        "cache_expires_in_s": N
      }
    """
    global _layered_running
    now = time.monotonic()

    # Check authoritative persisted QA evidence first (from host QA runs).
    # Host QA is the source of truth and prevents sandboxed execution failures
    # (such as AppArmor DAC/confinement limits) from poisoning the dashboard card.
    persisted = _load_persisted_qa_results()
    if persisted:
        _layered_cache["result"] = persisted
        _layered_cache["expires_at"] = now + _LAYERED_CACHE_TTL
        result = dict(persisted)
        result["cached"] = True
        result["pending"] = False
        result["cache_expires_in_s"] = int(_LAYERED_CACHE_TTL)
        return result

    # Cache hit for existing in-memory result
    if _layered_cache["result"] is not None and now < _layered_cache["expires_at"]:
        result = dict(_layered_cache["result"])
        result["cached"] = True
        result["pending"] = False
        result["cache_expires_in_s"] = int(_layered_cache["expires_at"] - now)
        return result

    # Cold cache — return a cheap pending response by default. aq-qa phase 0 is
    # heavy on this host and includes report-backed checks unless explicitly
    # disabled by the caller. Frequent dashboard polling must not spawn it.
    if not _LAYERED_BACKGROUND_ENABLED:
        return {
            "phase": "0",
            "pending": True,
            "running": False,
            "cached": False,
            "passed": 0, "failed": 0, "skipped": 0, "duration_s": 0,
            "layers": {},
            "message": "No cached OSI layer health result. Run aq-qa manually or set DASHBOARD_AQ_QA_BACKGROUND=1 to allow dashboard background refresh.",
        }

    # Cold cache — kick off background run if explicitly enabled and not already running
    if not _layered_running:
        _layered_running = True
        asyncio.create_task(_run_aq_qa_layered_background())

    return {
        "phase": "0",
        "pending": True,
        "running": True,
        "cached": False,
        "passed": 0, "failed": 0, "skipped": 0, "duration_s": 0,
        "layers": {},
        "message": "OSI layer health check running in background; refresh in ~60s",
    }


# ============================================================================
# WebSocket Endpoint for Real-Time Health Updates
# ============================================================================

@router.websocket("/ws")
async def health_websocket(websocket: WebSocket):
    """WebSocket endpoint for real-time health monitoring."""
    await websocket.accept()

    async with health_lock:
        health_connections.append(websocket)

    logger.info(f"Health monitoring WebSocket client connected. Active: {len(health_connections)}")

    # Start broadcast task if not running
    global _broadcast_task
    if _broadcast_task is None or _broadcast_task.done():
        _broadcast_task = asyncio.create_task(_health_broadcast_loop())

    try:
        while True:
            # Keep connection alive and handle client messages
            data = await websocket.receive_text()

            if data == "ping":
                await websocket.send_json({"type": "pong"})
            elif data == "get_health":
                # Send current health status
                monitor = await get_health_monitor()
                health = await monitor.check_all_services()
                await websocket.send_json({
                    "type": "health_update",
                    "data": health,
                })

    except WebSocketDisconnect:
        async with health_lock:
            if websocket in health_connections:
                health_connections.remove(websocket)
        logger.info(f"Health monitoring WebSocket client disconnected. Active: {len(health_connections)}")

    except Exception as e:
        logger.error(f"Health monitoring WebSocket error: {e}")
        async with health_lock:
            if websocket in health_connections:
                health_connections.remove(websocket)


async def _health_broadcast_loop():
    """Background task to broadcast health updates every 10 seconds."""
    while True:
        try:
            # Wait for 10 seconds
            await asyncio.sleep(10)

            # Only broadcast if there are active connections
            if not health_connections:
                continue

            # Get current health
            monitor = await get_health_monitor()
            health = await monitor.check_all_services()

            # Broadcast to all connected clients
            message = {
                "type": "health_update",
                "data": health,
            }

            disconnected = []
            async with health_lock:
                for connection in health_connections:
                    try:
                        await connection.send_json(message)
                    except Exception as e:
                        logger.error(f"Failed to send health update to client: {e}")
                        disconnected.append(connection)

                # Remove disconnected clients
                for conn in disconnected:
                    if conn in health_connections:
                        health_connections.remove(conn)

        except asyncio.CancelledError:
            logger.info("Health broadcast loop cancelled")
            break
        except Exception as e:
            logger.error(f"Error in health broadcast loop: {e}")
            await asyncio.sleep(5)  # Wait before retrying on error


# ============================================================================
# Alert Endpoints (Phase 4.1 - Deployment -> Monitoring -> Alerting)
# ============================================================================

@router.get("/alerts")
async def get_alerts():
    """Get current system alerts merged with live .agents/attention pending alerts."""
    hybrid_alerts: List[Dict[str, Any]] = []
    hybrid_ok = False
    try:
        result = await asyncio.to_thread(_hybrid_request, "/alerts")
        hybrid_alerts = list(result.get("alerts") or [])
        hybrid_ok = True
    except Exception as e:
        logger.warning(f"Hybrid /alerts unavailable, falling back to attention queue: {e}")

    attention_alerts: List[Dict[str, Any]] = []
    try:
        from api.routes.aistack import read_pending_attention_alerts
        pending, _ = await asyncio.to_thread(read_pending_attention_alerts)
        seen_ids = {a.get("id") for a in hybrid_alerts if isinstance(a, dict) and a.get("id")}
        for item in pending:
            aid = item.get("id")
            if aid and aid in seen_ids:
                continue
            raw_sev = str(item.get("severity") or "medium").lower()
            norm_sev = "critical" if raw_sev == "critical" else "warning" if raw_sev in ("high", "medium", "warn", "warning") else "info"
            attention_alerts.append({
                "id": aid,
                "severity": norm_sev,
                "message": item.get("title") or item.get("detail") or "Pending attention alert",
                "source": item.get("source") or "attention-queue",
                "status": item.get("status") or "pending",
                "acknowledged": False,
                "created_at": item.get("created_at"),
            })
    except Exception as exc:
        logger.debug("Attention queue merge skipped: %s", exc)

    if not hybrid_ok and not attention_alerts:
        raise HTTPException(status_code=502, detail="Failed to fetch alerts from hybrid coordinator and attention queue")

    alerts = hybrid_alerts + attention_alerts
    return {
        "alerts": alerts,
        "summary": {
            "total": len(alerts),
            "by_severity": {
                "critical": len([a for a in alerts if a.get("severity") == "critical"]),
                "warning": len([a for a in alerts if a.get("severity") == "warning"]),
                "info": len([a for a in alerts if a.get("severity") == "info"]),
            },
            "acknowledged": len([a for a in alerts if a.get("acknowledged")]),
        },
        "timestamp": asyncio.get_event_loop().time(),
    }


@router.get("/alerts/history")
async def get_alert_history(limit: int = 100, offset: int = 0):
    """Get alert history with pagination."""
    try:
        result = await asyncio.to_thread(
            _hybrid_request,
            "/alerts/history",
            query={"limit": limit, "offset": offset}
        )
        return result
    except Exception as e:
        logger.warning(f"Alert history unavailable: {e}")
        return {
            "alerts": [],
            "total": 0,
            "limit": limit,
            "offset": offset,
        }


@router.get("/alerts/by-severity/{severity}")
async def get_alerts_by_severity(severity: str):
    """Get alerts filtered by severity level."""
    try:
        all_alerts = await asyncio.to_thread(_hybrid_request, "/alerts")
        filtered = [
            a for a in all_alerts.get("alerts", [])
            if a.get("severity") == severity.lower()
        ]
        return {
            "severity": severity,
            "alerts": filtered,
            "count": len(filtered),
        }
    except Exception as e:
        logger.error(f"Failed to get alerts by severity {severity}: {e}")
        raise HTTPException(status_code=502, detail=f"Failed to fetch alerts: {e}")


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(alert_id: str):
    """Acknowledge an alert and mark as acknowledged."""
    try:
        result = await asyncio.to_thread(
            _hybrid_request,
            f"/alerts/{alert_id}/acknowledge",
            method="POST",
            payload={"acknowledged_at": asyncio.get_event_loop().time()}
        )
        logger.info(f"Alert acknowledged: {alert_id}")
        return {
            "alert_id": alert_id,
            "acknowledged": True,
            "timestamp": asyncio.get_event_loop().time(),
        }
    except Exception as e:
        logger.error(f"Failed to acknowledge alert {alert_id}: {e}")
        raise HTTPException(status_code=502, detail=f"Failed to acknowledge alert: {e}")


@router.post("/alerts/{alert_id}/resolve")
async def resolve_alert(alert_id: str):
    """Resolve an alert and remove from active list."""
    try:
        result = await asyncio.to_thread(
            _hybrid_request,
            f"/alerts/{alert_id}/resolve",
            method="POST",
            payload={"resolved_at": asyncio.get_event_loop().time()}
        )
        logger.info(f"Alert resolved: {alert_id}")
        return {
            "alert_id": alert_id,
            "resolved": True,
            "timestamp": asyncio.get_event_loop().time(),
        }
    except Exception as e:
        logger.error(f"Failed to resolve alert {alert_id}: {e}")
        raise HTTPException(status_code=502, detail=f"Failed to resolve alert: {e}")


@router.post("/alerts/{alert_id}/suppress")
async def suppress_alert(alert_id: str, duration_seconds: int = 300):
    """Suppress an alert temporarily during maintenance or deployment."""
    try:
        result = await asyncio.to_thread(
            _hybrid_request,
            f"/alerts/{alert_id}/suppress",
            method="POST",
            payload={"duration_seconds": duration_seconds}
        )
        logger.info(f"Alert suppressed for {duration_seconds}s: {alert_id}")
        return {
            "alert_id": alert_id,
            "suppressed": True,
            "duration_seconds": duration_seconds,
            "expires_at": asyncio.get_event_loop().time() + duration_seconds,
        }
    except Exception as e:
        logger.warning(f"Could not suppress alert {alert_id}, continuing: {e}")
        return {
            "alert_id": alert_id,
            "suppressed": False,
            "reason": str(e),
        }


@router.get("/alerts/config")
async def get_alert_configuration():
    """Get current alert configuration including rules and thresholds."""
    try:
        config = await asyncio.to_thread(_hybrid_request, "/alerts/config")
        return {
            "rules": config.get("rules", []),
            "thresholds": config.get("thresholds", {}),
            "channels": config.get("notification_channels", []),
            "remediation_enabled": config.get("remediation_enabled", True),
        }
    except Exception as e:
        logger.warning(f"Alert configuration unavailable: {e}")
        return {
            "rules": [],
            "thresholds": {},
            "channels": [],
            "remediation_enabled": True,
        }


@router.post("/alerts/config/threshold")
async def update_threshold(service: str, metric: str, threshold: float, severity: str):
    """Update alert threshold for a service metric."""
    try:
        payload = {
            "service": service,
            "metric": metric,
            "threshold": threshold,
            "severity": severity,
        }
        result = await asyncio.to_thread(
            _hybrid_request,
            "/alerts/config/threshold",
            method="POST",
            payload=payload
        )
        logger.info(f"Threshold updated: {service}.{metric} = {threshold} ({severity})")
        return {
            "updated": True,
            "service": service,
            "metric": metric,
            "threshold": threshold,
            "severity": severity,
        }
    except Exception as e:
        logger.error(f"Failed to update threshold: {e}")
        raise HTTPException(status_code=502, detail=f"Failed to update threshold: {e}")


@router.get("/alerts/remediation-status/{alert_id}")
async def get_remediation_status(alert_id: str):
    """Get remediation status for an alert."""
    try:
        status = await asyncio.to_thread(
            _hybrid_request,
            f"/alerts/{alert_id}/remediation-status"
        )
        return {
            "alert_id": alert_id,
            "remediation_status": status.get("status", "pending"),
            "remediation_details": status.get("details", {}),
            "last_updated": status.get("last_updated"),
        }
    except Exception as e:
        logger.warning(f"Remediation status unavailable for {alert_id}: {e}")
        return {
            "alert_id": alert_id,
            "remediation_status": "unknown",
            "remediation_details": {},
        }


@router.post("/alerts/{alert_id}/remediate")
async def trigger_remediation(alert_id: str, playbook: str = "auto"):
    """Trigger manual or automated remediation for an alert."""
    try:
        result = await asyncio.to_thread(
            _hybrid_request,
            f"/alerts/{alert_id}/remediate",
            method="POST",
            payload={"playbook": playbook}
        )
        logger.info(f"Remediation triggered for alert {alert_id} with playbook: {playbook}")
        return {
            "alert_id": alert_id,
            "remediation_triggered": True,
            "playbook": playbook,
            "started_at": asyncio.get_event_loop().time(),
        }
    except Exception as e:
        logger.error(f"Failed to trigger remediation for alert {alert_id}: {e}")
        raise HTTPException(status_code=502, detail=f"Failed to trigger remediation: {e}")
