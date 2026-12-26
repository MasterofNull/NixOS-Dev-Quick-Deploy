#!/usr/bin/env python3
"""
NixOS System Dashboard - FastAPI Backend
Main application entry point with WebSocket support
"""

from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
import asyncio
from datetime import datetime, timezone
import json
import logging
import os
import re
import secrets
import time
from typing import Dict, List
from pathlib import Path

from api.routes import metrics, services, containers, config, websockets, actions, aistack, adk, audit, deployments, health, insights, workflows, collaboration, firewall, testing, models as models_mod, security_settings
from api.services.metrics_collector import MetricsCollector
from api.services.ai_insights import get_insights_service
from api.services.runtime_controls import get_dashboard_rate_limiter, get_operator_audit_log

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Global state
active_connections: List[WebSocket] = []
connections_lock = asyncio.Lock()  # Protect against race conditions
metrics_collector: MetricsCollector = None
METRICS_BROADCAST_INTERVAL_SECONDS = float(os.getenv("DASHBOARD_METRICS_INTERVAL_SECONDS", "1.0"))
rate_limiter = get_dashboard_rate_limiter()
operator_audit = get_operator_audit_log()


def _default_content_security_policy() -> str:
    """Default CSP for the single-origin dashboard surface."""
    grafana_port = os.getenv("GRAFANA_PORT", "3000")
    temporal_port = os.getenv("TEMPORAL_UI_PORT", "8233")
    tempo_port = os.getenv("TEMPO_PORT", "3200")
    frame_sources = " ".join(
        [
            "'self'",
            f"http://127.0.0.1:{grafana_port}",
            f"http://localhost:{grafana_port}",
            f"http://127.0.0.1:{temporal_port}",
            f"http://localhost:{temporal_port}",
            f"http://127.0.0.1:{tempo_port}",
            f"http://localhost:{tempo_port}",
        ]
    )
    return "; ".join(
        [
            "default-src 'self'",
            "base-uri 'self'",
            "object-src 'none'",
            "frame-ancestors 'none'",
            f"frame-src {frame_sources}",
            "form-action 'self'",
            "img-src 'self' data:",
            "font-src 'self' data: https://fonts.gstatic.com",
            "connect-src 'self' ws: wss:",
            "script-src 'self' 'unsafe-inline' https://unpkg.com https://d3js.org https://cdn.jsdelivr.net",
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        ]
    )


def _build_security_headers() -> Dict[str, str]:
    """Security headers for HTTP routes served by the dashboard API."""
    headers = {
        "Content-Security-Policy": os.getenv("DASHBOARD_CSP", _default_content_security_policy()),
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": os.getenv("DASHBOARD_REFERRER_POLICY", "no-referrer"),
        "Permissions-Policy": os.getenv(
            "DASHBOARD_PERMISSIONS_POLICY",
            "camera=(), microphone=(), geolocation=()",
        ),
        "Cross-Origin-Opener-Policy": os.getenv("DASHBOARD_COOP", "same-origin"),
        "Cross-Origin-Resource-Policy": os.getenv("DASHBOARD_CORP", "same-origin"),
    }
    if os.getenv("DASHBOARD_ENABLE_HSTS", "false").strip().lower() in {"1", "true", "yes", "on"}:
        headers["Strict-Transport-Security"] = os.getenv(
            "DASHBOARD_HSTS_POLICY",
            "max-age=31536000; includeSubDomains",
        )
    return headers


def _tracker_content_security_policy(policy: str) -> str:
    """Allow only the canonical tracker asset to be framed by this origin."""
    directives = [part.strip() for part in policy.split(";") if part.strip()]
    filtered = [part for part in directives if not part.lower().startswith("frame-ancestors ")]
    filtered.append("frame-ancestors 'self'")
    return "; ".join(filtered)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events"""
    global metrics_collector
    
    # Startup
    logger.info("Starting NixOS Dashboard API...")
    metrics_collector = MetricsCollector()
    insights_service = get_insights_service()
    
    # Start background metrics collection
    asyncio.create_task(broadcast_metrics())
    
    logger.info("Dashboard API started successfully")
    yield
    
    # Shutdown
    logger.info("Shutting down Dashboard API...")
    async with connections_lock:
        for connection in active_connections:
            await connection.close()
        active_connections.clear()
    await insights_service.shutdown()
    await testing.shutdown_testing_runner()
    # Close aistack HTTP session
    from api.routes import aistack
    await aistack.close_http_session()


# Create FastAPI app
app = FastAPI(
    title="NixOS System Dashboard API",
    description="Real-time system monitoring and control API",
    version="2.0.0",
    lifespan=lifespan
)

# CORS middleware
service_host = os.getenv("SERVICE_HOST", "localhost")
cors_env = os.getenv("DASHBOARD_CORS_ORIGINS", "")
if cors_env:
    cors_origins = [origin.strip() for origin in cors_env.split(",") if origin.strip()]
else:
    cors_hosts = [service_host, "127.0.0.1"]
    cors_ports = [8888, 8889, 8890, 5173]
    cors_origins = [f"http://{host}:{port}" for host in cors_hosts for port in cors_ports]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


_W3C_TRACEPARENT_RE = re.compile(
    r"^([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$",
    re.IGNORECASE,
)


@app.middleware("http")
async def trace_propagation_middleware(request: Request, call_next):
    """Propagate or mint W3C traceparent and X-Trace-Id headers on every HTTP response."""
    incoming = (request.headers.get("traceparent") or "").strip()
    match = _W3C_TRACEPARENT_RE.match(incoming) if incoming else None
    if match and match.group(2) != "0" * 32 and match.group(3) != "0" * 16:
        trace_id = match.group(2).lower()
        flags = match.group(4).lower()
    else:
        trace_id = secrets.token_hex(16)
        flags = "01"
    span_id = secrets.token_hex(8)
    traceparent = f"00-{trace_id}-{span_id}-{flags}"
    request.state.trace_id = trace_id
    request.state.traceparent = traceparent

    response = await call_next(request)
    response.headers["X-Trace-Id"] = trace_id
    response.headers["traceparent"] = traceparent
    return response


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """Apply baseline security headers to dashboard HTTP responses."""
    response = await call_next(request)
    headers = _build_security_headers()
    if request.url.path == "/assets/aqos-progress-tracker.html":
        headers["X-Frame-Options"] = "SAMEORIGIN"
        headers["Content-Security-Policy"] = _tracker_content_security_policy(
            headers["Content-Security-Policy"]
        )
    for name, value in headers.items():
        if request.url.path == "/assets/aqos-progress-tracker.html":
            response.headers[name] = value
        else:
            response.headers.setdefault(name, value)
    return response


@app.middleware("http")
async def runtime_controls_middleware(request: Request, call_next):
    """Apply rate limiting and audit logging to dashboard API traffic."""
    client_ip = getattr(request.client, "host", None) or "unknown"
    # Loopback clients (browser served from 127.0.0.1:8889) are exempt from the rate
    # limiter — they represent the legitimate local dashboard, not external callers.
    _is_loopback = client_ip in {"127.0.0.1", "::1", "localhost"}
    if rate_limiter.enabled() and not _is_loopback:
        decision = rate_limiter.check(client_ip, request.url.path, request.method)
        if not decision["allowed"]:
            response = JSONResponse(
                {
                    "detail": "rate limit exceeded",
                    "category": decision["category"],
                    "retry_after_seconds": decision["retry_after"],
                },
                status_code=429,
            )
            response.headers["Retry-After"] = str(decision["retry_after"])
            response.headers["X-RateLimit-Limit"] = str(decision["limit"])
            response.headers["X-RateLimit-Remaining"] = str(decision["remaining"])
            response.headers["X-RateLimit-Category"] = decision["category"]
            operator_audit.append(
                path=request.url.path,
                method=request.method,
                status_code=429,
                client_ip=client_ip,
                user_agent=request.headers.get("user-agent", ""),
                query_keys=list(request.query_params.keys()),
                category=decision["category"],
            )
            return response
    else:
        decision = {"category": "disabled", "limit": 0, "remaining": 0}

    response = await call_next(request)
    response.headers.setdefault("X-RateLimit-Category", str(decision["category"]))
    if decision["limit"]:
        response.headers.setdefault("X-RateLimit-Limit", str(decision["limit"]))
        response.headers.setdefault("X-RateLimit-Remaining", str(decision["remaining"]))
    operator_audit.append(
        path=request.url.path,
        method=request.method,
        status_code=response.status_code,
        client_ip=client_ip,
        user_agent=request.headers.get("user-agent", ""),
        query_keys=list(request.query_params.keys()),
        category=str(decision["category"]),
    )
    return response

# Include routers
app.include_router(metrics.router, prefix="/api/metrics", tags=["metrics"])
app.include_router(services.router, prefix="/api/services", tags=["services"])
app.include_router(containers.router, prefix="/api/containers", tags=["containers"])
app.include_router(config.router, prefix="/api/config", tags=["config"])
app.include_router(actions.router, prefix="/api/actions", tags=["actions"])
app.include_router(aistack.router, prefix="/api", tags=["aistack"])
# Preserve the legacy /api/aistack/* route family used by the static dashboard
# and older tests while the normalized /api/* endpoints remain primary.
app.include_router(aistack.router, prefix="/api/aistack", tags=["aistack-legacy"])
app.include_router(audit.router, prefix="/api", tags=["audit"])
app.include_router(deployments.router, prefix="/api", tags=["deployments"])
app.include_router(health.router, prefix="/api/health", tags=["health"])
app.include_router(insights.router, prefix="/api/insights", tags=["insights"])
app.include_router(workflows.router, prefix="/api", tags=["workflows"])
app.include_router(collaboration.router, prefix="/api", tags=["collaboration"])
app.include_router(firewall.router, prefix="/api/firewall", tags=["firewall"])
app.include_router(adk.router, prefix="/api/adk", tags=["adk"])
app.include_router(testing.router, prefix="/api/testing", tags=["testing"])
app.include_router(security_settings.router, prefix="/api", tags=["security-settings"])
from .routes import topology as topology_mod  # noqa: E402
app.include_router(topology_mod.router, prefix="/api", tags=["topology"])
app.include_router(models_mod.router, prefix="/api", tags=["models"])
# MAEAH AM-C1: canonical admin namespace aliases for model lifecycle.
# Dashboard-internal `/api/models/*` remains as a compatibility alias.
app.include_router(models_mod.router, prefix="/admin/v1", tags=["admin-models"])
# ACP deployment (dev-mode, crypto-deferred): the approval surface uses the
# route module's Fixture store/signer defaults — real WebAuthn signing + a live
# request store are the deferred hardening step (owner-directed 2026-08-17:
# deploy UI/UX functioning now, lock down crypto/human-in-the-loop later). Real
# runbook effects stay STUBBED, so the dev-mode surface performs nothing unsafe.
from .routes import approvals as approvals_mod  # noqa: E402
app.include_router(approvals_mod.router, prefix="/api", tags=["approvals"])
app.include_router(approvals_mod.view_router, tags=["approvals-view"])

# PM progress dashboard: live git-projected rollup for the Program tab
# (assets/aqos-progress-tracker.html) — GET /api/pm/progress. See
# dashboard/backend/api/routes/pm.py module docstring for why it shells out
# to `scripts/ai/aq-pm-tracker --all-json` instead of importing it.
from .routes import pm as pm_mod  # noqa: E402
app.include_router(pm_mod.router, prefix="/api", tags=["pm"])

# Understand-Anything graph summary (assets/modules/understand-anything.html + dashboard tile dot)
from .routes import understand as understand_mod  # noqa: E402
app.include_router(understand_mod.router, prefix="/api", tags=["understand"])

from .routes import approval_inbox as approval_inbox_mod  # noqa: E402
app.include_router(approval_inbox_mod.router, prefix="/api", tags=["approval-inbox"])

from .routes import factory_scorecard as factory_scorecard_mod  # noqa: E402
app.include_router(factory_scorecard_mod.router, prefix="/api", tags=["factory-scorecard"])

from .routes import observability as observability_mod  # noqa: E402
app.include_router(observability_mod.router, prefix="/api", tags=["observability"])

from .routes import momentum as momentum_mod  # noqa: E402
app.include_router(momentum_mod.router, prefix="/api", tags=["momentum"])


# ── Direct routes — must be registered BEFORE the StaticFiles mount ──────────
# app.mount("/", StaticFiles(...)) is a catch-all that shadows any route
# registered after it.  Register /api/health and /metrics here so they are
# evaluated first when Starlette iterates the route list.

@app.get("/api/health")
async def health_check():
    """Detailed health check"""
    return {
        "status": "healthy",
        "websocket_connections": len(active_connections),
        "metrics_collector": "running"
    }


@app.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics():
    """Prometheus exposition endpoint for dashboard-level probe gauges."""
    return aistack.render_prometheus_metrics()


# WebSocket endpoint for real-time metrics
@app.websocket("/ws/metrics")
async def websocket_metrics(websocket: WebSocket):
    """WebSocket endpoint for streaming real-time metrics"""
    await websocket.accept()
    async with connections_lock:
        active_connections.append(websocket)

    try:
        while True:
            # Keep connection alive and wait for client messages
            data = await websocket.receive_text()

            if data == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        async with connections_lock:
            if websocket in active_connections:
                active_connections.remove(websocket)
        logger.info(f"Client disconnected. Active connections: {len(active_connections)}")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        async with connections_lock:
            if websocket in active_connections:
                active_connections.remove(websocket)


# Phase 69.1 — AG-UI agent-state WebSocket
# Subscribes to coordinator /api/agent-events (JSON polling) and converts
# each new event to an AG-UI delta patch pushed to connected clients.
# Clients receive: {"type": "state_delta", "path": "agent_events[-1]", "value": <event>}
# Client reconnect is handled by the JS client (badge "live" / "reconnecting").

_AGENT_STATE_CONNECTIONS: List[WebSocket] = []
_AGENT_STATE_LOCK = asyncio.Lock()
_AGENT_STATE_POLL_INTERVAL = 2.0  # seconds


def _parse_event_ts(value: object) -> float:
    """Parse ISO-8601 or epoch event timestamps without external deps."""
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str) or not value.strip():
        return 0.0
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


async def _fetch_agent_events(since_ts: float, limit: int = 20) -> list:
    """Poll coordinator /api/agent-events and return events newer than since_ts."""
    try:
        from api.routes.aistack import SERVICES, _hybrid_auth_headers, REQUEST_TIMEOUT, get_http_session
        session = await get_http_session()
        url = f"{SERVICES['hybrid']}/api/agent-events?limit={limit}"
        async with session.get(url, headers=_hybrid_auth_headers(), timeout=REQUEST_TIMEOUT) as resp:
            if resp.status != 200:
                return []
            data = await resp.json()
            events = data.get("events", []) if isinstance(data, dict) else []
            # Filter to events strictly newer than since_ts
            if since_ts > 0:
                return [ev for ev in events if _parse_event_ts(ev.get("timestamp")) > since_ts]
            return events
    except Exception as exc:
        logger.debug("agent-state poll error: %s", exc)
        return []


@app.websocket("/ws/agent-state")
async def websocket_agent_state(websocket: WebSocket):
    """Phase 69.1 — AG-UI WebSocket: streams coordinator agent events as state deltas."""
    await websocket.accept()
    async with _AGENT_STATE_LOCK:
        _AGENT_STATE_CONNECTIONS.append(websocket)
    logger.info("ws/agent-state: client connected (%d total)", len(_AGENT_STATE_CONNECTIONS))

    # Send initial batch (last 20 events) immediately on connect
    last_ts: float = 0.0
    try:
        initial = await _fetch_agent_events(since_ts=0, limit=20)
        if initial:
            for ev in initial:
                await websocket.send_json({"type": "state_delta", "path": "agent_events[-1]", "value": ev})
                last_ts = max(last_ts, _parse_event_ts(ev.get("timestamp")))
        await websocket.send_json({"type": "status", "status": "live", "buffered": len(initial)})
    except Exception as exc:
        logger.debug("ws/agent-state initial fetch error: %s", exc)

    try:
        while True:
            # Non-blocking receive with timeout — lets us poll while waiting for client msgs
            try:
                msg = await asyncio.wait_for(websocket.receive_text(), timeout=_AGENT_STATE_POLL_INTERVAL)
                if msg == "ping":
                    await websocket.send_json({"type": "pong"})
            except asyncio.TimeoutError:
                pass  # no client message — proceed to poll

            # Poll for new events
            try:
                new_events = await _fetch_agent_events(since_ts=last_ts, limit=50)
                for ev in new_events:
                    await websocket.send_json({"type": "state_delta", "path": "agent_events[-1]", "value": ev})
                    last_ts = max(last_ts, _parse_event_ts(ev.get("timestamp")))
            except Exception as exc:
                logger.debug("ws/agent-state poll error: %s", exc)

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.debug("ws/agent-state closed: %s", exc)
    finally:
        async with _AGENT_STATE_LOCK:
            if websocket in _AGENT_STATE_CONNECTIONS:
                _AGENT_STATE_CONNECTIONS.remove(websocket)
        logger.info("ws/agent-state: client disconnected (%d remaining)", len(_AGENT_STATE_CONNECTIONS))


@app.get("/api/agent-state/stream")
async def stream_agent_state(
    limit: int = Query(20, ge=1, le=100),
    max_duration_seconds: int = Query(120, ge=10, le=300),
) -> StreamingResponse:
    """SSE fallback for /ws/agent-state, emitting identical state_delta payloads."""
    async def event_generator():
        last_ts: float = 0.0
        initial = await _fetch_agent_events(since_ts=0, limit=limit)
        for ev in initial:
            last_ts = max(last_ts, _parse_event_ts(ev.get("timestamp")))
            pkt = {"type": "state_delta", "path": "agent_events[-1]", "value": ev}
            yield f"event: state_delta\ndata: {json.dumps(pkt)}\n\n"
        status_pkt = {"type": "status", "status": "live-sse", "buffered": len(initial)}
        yield f"event: status\ndata: {json.dumps(status_pkt)}\n\n"

        started = time.monotonic()
        while time.monotonic() - started < max_duration_seconds:
            await asyncio.sleep(_AGENT_STATE_POLL_INTERVAL)
            new_events = await _fetch_agent_events(since_ts=last_ts, limit=50)
            if new_events:
                for ev in new_events:
                    last_ts = max(last_ts, _parse_event_ts(ev.get("timestamp")))
                    pkt = {"type": "state_delta", "path": "agent_events[-1]", "value": ev}
                    yield f"event: state_delta\ndata: {json.dumps(pkt)}\n\n"
            else:
                yield ": keep-alive\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── Frontend static file serving ────────────────────────────────────────────
# Serve Command Center dashboard (at repo root)
_COMMAND_CENTER_PATH = Path(__file__).parent.parent.parent.parent / "dashboard.html"
_ASSETS_PATH = Path(__file__).parent.parent.parent.parent / "assets"

# Mount assets directory for Chart.js and other static files
if _ASSETS_PATH.is_dir():
    app.mount("/assets", StaticFiles(directory=str(_ASSETS_PATH)), name="assets")
    logger.info("Assets directory mounted from %s", _ASSETS_PATH)
else:
    logger.warning("Assets directory not found at %s", _ASSETS_PATH)

@app.get("/favicon.ico")
async def favicon() -> Response:
    """Avoid noisy browser 404s when no dashboard favicon asset is packaged."""
    return Response(status_code=204)


@app.get("/")
async def root():
    """Serve the Command Center dashboard"""
    if _COMMAND_CENTER_PATH.exists():
        return FileResponse(
            _COMMAND_CENTER_PATH,
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"}
        )
    else:
        return JSONResponse(
            {"status": "online", "service": "NixOS Dashboard API", "version": "2.0.0",
             "note": "Command Center dashboard not found"},
            status_code=200,
        )


@app.get("/index.html")
async def root_index():
    """Serve the dashboard entrypoint for health checks and static clients."""
    if _COMMAND_CENTER_PATH.exists():
        return FileResponse(
            _COMMAND_CENTER_PATH,
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"}
        )
    else:
        return JSONResponse(
            {"status": "online", "service": "NixOS Dashboard API", "version": "2.0.0",
             "note": "Command Center dashboard not found"},
            status_code=200,
        )


async def broadcast_metrics():
    """Background task to broadcast metrics to all connected clients"""
    while True:
        # Create snapshot under lock
        async with connections_lock:
            if not active_connections:
                await asyncio.sleep(METRICS_BROADCAST_INTERVAL_SECONDS)
                continue
            connections_snapshot = list(active_connections)

        # Broadcast without holding lock
        try:
            metrics = await metrics_collector.get_current_metrics()

            # Broadcast to all connected clients
            disconnected = []
            for connection in connections_snapshot:
                try:
                    await connection.send_json({
                        "type": "metrics_update",
                        "data": metrics
                    })
                except Exception as e:
                    logger.error(f"Error sending to client: {e}")
                    disconnected.append(connection)

            # Remove disconnected clients under lock
            if disconnected:
                async with connections_lock:
                    for conn in disconnected:
                        if conn in active_connections:
                            active_connections.remove(conn)

        except Exception as e:
            logger.error(f"Error broadcasting metrics: {e}")

        await asyncio.sleep(METRICS_BROADCAST_INTERVAL_SECONDS)


if __name__ == "__main__":
    import uvicorn
    bind_address = os.getenv("DASHBOARD_API_BIND_ADDRESS", "127.0.0.1")
    port = int(os.getenv("DASHBOARD_API_PORT", "8889"))
    uvicorn.run(
        "main:app",
        host=bind_address,
        port=port,
        reload=True,
        log_level="info"
    )
