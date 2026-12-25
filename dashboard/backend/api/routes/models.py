"""models.py — Model lifecycle REST + SSE endpoints for the command-center dashboard.

Endpoints:
  GET  /api/models                      — list all models with state
  GET  /api/models/{id}                 — single model entry
  POST /api/models/{id}/download        — start background download
  GET  /api/models/{id}/download/stream — SSE progress stream
  POST /api/models/{id}/promote         — hot-swap to active
  GET  /api/models/{id}/promote/stream  — SSE swap progress stream
  POST /api/models/{id}/rollback        — rollback archived model to active
  POST /api/models/{id}/cancel          — cancel in-progress download
  GET  /api/models/active               — currently active model entry
  GET  /api/models/recommended          — best catalog model for this host's RAM
  POST /api/models/{id}/reset           — reset a FAILED model so it can be retried

Downloads resume from the partial .tmp via HTTP Range and are SHA256-verified
when the registry entry or config/model-catalog.yaml declares a `sha256`.

Security (Codex AM-C2): dashboard-internal /api/models endpoints allow loopback
for same-node UI use. Canonical /admin/v1/models mutating operations require
X-Dashboard-Internal: 1 or X-API-Key matching HYBRID_COORDINATOR_API_KEY even
from loopback.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hmac
import importlib.util
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, Optional

try:
    import yaml
except ImportError:
    yaml = None
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse

logger = logging.getLogger(__name__)
router = APIRouter()

# ── Coordinator module import ─────────────────────────────────────────────────
# The coordinator modules live at ai-stack/mcp-servers/hybrid-coordinator/.
# The dashboard backend runs from a separate venv, so we inject the path.

def _coordinator_path() -> Path:
    return Path(__file__).resolve().parents[4] / "ai-stack" / "mcp-servers" / "hybrid-coordinator"


_coord_path = str(_coordinator_path())
if _coord_path not in sys.path:
    sys.path.insert(0, _coord_path)

ModelState: Any = None
get_registry: Any = None
get_lifecycle_manager: Any = None
try:
    from model_registry import ModelState, get_registry
    from model_lifecycle_manager import get_lifecycle_manager
    _LIFECYCLE_AVAILABLE = True
except ImportError as _ie:
    logger.warning("models route: lifecycle modules not available: %s", _ie)
    _LIFECYCLE_AVAILABLE = False

# ── Auth helper ───────────────────────────────────────────────────────────────

_API_KEY = os.getenv("HYBRID_COORDINATOR_API_KEY", "")

def _check_auth(request: Request) -> None:
    """Authorize model lifecycle access.

    `/api/models/*` remains dashboard-internal and loopback-friendly for the
    existing single-node UI. Canonical `/admin/v1/models/*` mutating calls are
    stricter per MAEAH AM-C2: loopback alone is not sufficient.
    """
    client_host = (request.client.host if request.client else "") or ""
    provided = request.headers.get("X-API-Key", "")
    internal = request.headers.get("X-Dashboard-Internal", "") == "1"
    is_admin = str(request.url.path).startswith("/admin/v1/")
    is_mutating = request.method.upper() not in {"GET", "HEAD", "OPTIONS"}

    if is_admin and is_mutating:
        if internal:
            return
        if _API_KEY and hmac.compare_digest(provided.encode(), _API_KEY.encode()):
            return
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin lifecycle operation requires API key")

    if client_host in ("127.0.0.1", "::1", "localhost"):
        return
    if _API_KEY and hmac.compare_digest(provided.encode(), _API_KEY.encode()):
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="unauthorized")


# ── SSE helper ────────────────────────────────────────────────────────────────

def _sse_event(event: str, data: Any) -> str:
    payload = json.dumps(data) if not isinstance(data, str) else data
    return f"event: {event}\ndata: {payload}\n\n"


async def _sse_keep_alive(stop_event: asyncio.Event) -> AsyncGenerator[str, None]:
    """Yield SSE comment keep-alives every 15s until stop_event is set."""
    while not stop_event.is_set():
        yield ": keep-alive\n\n"
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=15.0)
        except asyncio.TimeoutError:
            pass


# ── Host-RAM recommendation (config/model-catalog.yaml is the SSOT) ───────────

# (min_ram_gb, preferred ids in order) — first id present in the catalog wins.
_RAM_TIERS = (
    (32.0, ("qwen3.6-35b-mtp",)),
    (16.0, ("gemma4-e4b",)),
    (0.0, ("gemma4-e2b", "qwen3.5-4b")),
)
# Hosts reporting slightly under nominal (kernel/iGPU carve-out) still get the tier.
_RAM_TOLERANCE_GB = 2.0


def _host_ram_gb() -> float | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return round(int(line.split()[1]) / (1024 * 1024), 1)
    except (OSError, ValueError, IndexError):
        logger.warning("models route: could not read /proc/meminfo")
    return None


def _catalog_chat_entries() -> dict[str, Any]:
    if yaml is None or not _MODEL_CATALOG_PATH.exists():
        return {}
    try:
        catalog = yaml.safe_load(_MODEL_CATALOG_PATH.read_text()) or {}
    except Exception as exc:
        logger.warning("models route: failed to load catalog: %s", exc)
        return {}
    section = catalog.get("chat_models", {})
    return section if isinstance(section, dict) else {}


def _recommend_for_ram(ram_gb: float | None, catalog_ids: set) -> str | None:
    # Unknown RAM -> smallest tier: a wrong-small pick is cheap, wrong-large OOMs.
    effective = (ram_gb + _RAM_TOLERANCE_GB) if ram_gb is not None else 0.0
    for min_gb, ids in _RAM_TIERS:
        if effective >= min_gb:
            for mid in ids:
                if mid in catalog_ids:
                    return mid
    return None


async def _apply_catalog_sha256(model_id: str) -> None:
    """Carry an optional `sha256` from the YAML catalog onto the registry entry."""
    declared = (_catalog_chat_entries().get(model_id) or {}).get("sha256")
    if not declared:
        return
    registry = get_registry()
    entry = await registry.get_model(model_id)
    if entry is not None and not entry.get("sha256"):
        await registry.update_fields(model_id, {"sha256": str(declared).lower()})


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/models")
async def list_models(request: Request):
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        return _stub_catalog("lifecycle modules not importable")
    try:
        registry = get_registry()
        models = await registry.list_models()
    except PermissionError:
        logger.exception("models route: permission denied scanning model dir")
        return _stub_catalog("PermissionError scanning model dir")
    except Exception:
        logger.exception("models route: unexpected error listing models")
        return _stub_catalog("unexpected error listing models")
    # Enrich with disk presence — guard against PermissionError on restricted model dirs
    for m in models:
        local = m.get("local_path")
        try:
            m["file_exists"] = bool(local and await asyncio.to_thread(os.path.exists, local))
        except PermissionError:
            m["file_exists"] = None
    return {"models": models, "count": len(models), "freshness": _model_freshness()}


@router.get("/models/active")
async def get_active_model(request: Request):
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")
    registry = get_registry()
    active = await registry.get_active_model()
    if active is None:
        return {"active": None}
    return {"active": active}


@router.get("/models/recommended")
async def get_recommended_model(request: Request):
    """Recommend the best model for this host's RAM, from config/model-catalog.yaml."""
    _check_auth(request)
    entries = _catalog_chat_entries()
    ram_gb = _host_ram_gb()
    model_id = _recommend_for_ram(ram_gb, set(entries))
    if model_id is None:
        return {"recommended": None, "host_ram_gb": ram_gb, "reason": "no catalog model fits"}
    meta = entries[model_id]
    state = None
    downloadable = False
    if _LIFECYCLE_AVAILABLE:
        reg_entry = await get_registry().get_model(model_id)
        downloadable = reg_entry is not None
        state = reg_entry.get("state") if reg_entry else None
    return {
        "recommended": model_id,
        "name": meta.get("name"),
        "file": meta.get("file"),
        "ram_q4": meta.get("ram_q4"),
        "host_ram_gb": ram_gb,
        "state": state,
        "downloadable": downloadable,
    }


def _http_get_json_sync(base_url: str, path: str, timeout: float = 1.5) -> Any:
    """Bounded HTTP/1.1 GET for loopback llama.cpp endpoints (no file:// or shell)."""
    import http.client
    from urllib.parse import urlparse

    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(parsed.hostname, port, timeout=timeout)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)
    finally:
        conn.close()


def _read_cgroup_int(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="utf-8").strip()
        return int(text) if text.isdigit() else None
    except OSError:
        return None


def _probe_llama_lane_sync(base_url: str, unit_name: str, timeout: float = 1.5) -> dict[str, Any]:
    """Read-only probe of a llama.cpp lane (/props, /slots, cgroup memory/swap)."""
    base = base_url.rstrip("/")
    result: dict[str, Any] = {
        "unit": unit_name,
        "base_url": base,
        "reachable": False,
        "model_path": None,
        "total_slots": None,
        "speculative": "none",
        "slots": [],
        "active_state": None,
        "memory_current_bytes": None,
        "memory_swap_current_bytes": None,
    }

    try:
        props = _http_get_json_sync(base, "/props", timeout=timeout)
        if isinstance(props, dict):
            result["reachable"] = True
            result["model_path"] = props.get("model_path")
            result["total_slots"] = props.get("total_slots")
            spec = props.get("speculative")
            if isinstance(spec, dict):
                result["speculative"] = spec.get("types") or spec.get("type") or "active"
            elif isinstance(spec, str) and spec.strip():
                result["speculative"] = spec.strip()
            else:
                result["speculative"] = "none"
    except Exception:
        logger.debug("models.local_perf: /props probe failed for %s", unit_name)

    if result["reachable"]:
        result["active_state"] = "active"
        try:
            slots = _http_get_json_sync(base, "/slots", timeout=timeout)
            if isinstance(slots, list):
                result["slots"] = [
                    {
                        "id": s.get("id"),
                        "is_processing": bool(s.get("is_processing", False)),
                        "n_ctx": s.get("n_ctx"),
                    }
                    for s in slots
                    if isinstance(s, dict)
                ]
        except Exception:
            logger.debug("models.local_perf: /slots probe failed for %s", unit_name)

    cgroup_dir = Path("/sys/fs/cgroup/system.slice") / unit_name
    if cgroup_dir.is_dir():
        result["memory_current_bytes"] = _read_cgroup_int(cgroup_dir / "memory.current")
        result["memory_swap_current_bytes"] = _read_cgroup_int(cgroup_dir / "memory.swap.current")

    return result


def _inspect_kv_cache_sync(kv_dir: Path) -> dict[str, Any]:
    """Safely list KV cache files without leaking filesystem exceptions."""
    out: dict[str, Any] = {
        "dir": str(kv_dir),
        "exists": False,
        "readable": False,
        "file_count": 0,
        "total_bytes": 0,
        "files": [],
    }
    try:
        out["exists"] = kv_dir.is_dir()
        if not out["exists"]:
            return out
        entries = []
        total = 0

        def _collect_files(directory: Path, prefix: str = "") -> None:
            nonlocal total
            try:
                children = sorted(directory.iterdir(), key=lambda p: p.name)
            except OSError:
                return
            for entry in children:
                try:
                    if entry.is_file():
                        st = entry.stat()
                        total += st.st_size
                        entries.append(
                            {
                                "name": f"{prefix}{entry.name}",
                                "size_bytes": st.st_size,
                                "mtime_iso": dt.datetime.fromtimestamp(st.st_mtime, tz=dt.UTC).isoformat(),
                            }
                        )
                    elif entry.is_dir() and not prefix:
                        # Traverse one level into versioned kv-cache/<llamaPkg-basename>/ directories.
                        _collect_files(entry, prefix=f"{entry.name}/")
                except OSError:
                    continue

        _collect_files(kv_dir)
        out["readable"] = True
        out["file_count"] = len(entries)
        out["total_bytes"] = total
        out["files"] = entries
    except Exception:
        logger.debug("models.local_perf: kv cache dir unreadable: %s", kv_dir)
    return out


_CAPABILITY_REGISTRY_STATE: dict[str, Any] = {"mod": None}


def _load_capability_model_registry() -> Any:
    """Load `scripts/ai/lib/model_registry.py` without colliding with coordinator `model_registry`."""
    if _CAPABILITY_REGISTRY_STATE["mod"] is not None:
        return _CAPABILITY_REGISTRY_STATE["mod"]
    # Prefer deployed store bundle (parents[4]) before mutable REPO_ROOT checkout
    # so newly switched dashboard generations work even before main fast-forwards.
    code_lib = Path(__file__).resolve().parents[4] / "scripts" / "ai" / "lib" / "model_registry.py"
    env_root = os.getenv("REPO_ROOT", "").strip()
    repo_lib = Path(env_root) / "scripts" / "ai" / "lib" / "model_registry.py" if env_root else None
    mod_path = next((p for p in (code_lib, repo_lib) if p is not None and p.is_file()), None)
    if mod_path is None:
        return None
    try:
        # contract: D20
        spec = importlib.util.spec_from_file_location("aq_capability_model_registry", str(mod_path))
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as exc:
        logger.warning("models route: failed to load capability model_registry: %s", exc)
        return None
    _CAPABILITY_REGISTRY_STATE["mod"] = mod
    return mod


def _load_registry_and_bench_sync() -> dict[str, Any]:
    """Read-only capability registry slots and latest benchmark receipt."""
    mod = _load_capability_model_registry()
    if mod is None:
        return {"registry_slots": {}, "latest_benchmark": None}
    code_root = Path(__file__).resolve().parents[4]
    repo_root = code_root if (code_root / "config" / "model-registry.json").is_file() else None
    try:
        summary = mod.summarize_registry_for_dashboard(repo_root=repo_root)
        return {
            "registry_slots": summary.get("registry_slots") or {},
            "latest_benchmark": summary.get("latest_benchmark"),
        }
    except Exception as exc:
        logger.debug("models.local_perf: capability registry summary failed: %s", exc)
        return {"registry_slots": {}, "latest_benchmark": None}


@router.get("/models/local-perf")
async def get_local_model_perf(request: Request):
    """Read-only telemetry for primary llama-cpp and fast small-resident lanes."""
    _check_auth(request)
    llama_port = os.getenv("LLAMA_PORT", "8080").strip() or "8080"
    llama_url = (
        os.getenv("LLAMA_URL")
        or os.getenv("LLAMA_CPP_BASE_URL")
        or f"http://127.0.0.1:{llama_port}"
    )
    small_port = os.getenv("SMALL_RESIDENT_PORT", "8083").strip() or "8083"
    small_url = (
        os.getenv("SMALL_RESIDENT_URL")
        or os.getenv("LLAMA_SMALL_RESIDENT_URL")
        or f"http://127.0.0.1:{small_port}"
    )
    kv_dir = Path(os.getenv("LLAMA_KV_CACHE_DIR", "/var/lib/llama-cpp/kv-cache"))

    primary, fast, kv_cache, reg_info = await asyncio.gather(
        asyncio.to_thread(_probe_llama_lane_sync, llama_url, "llama-cpp.service"),
        asyncio.to_thread(_probe_llama_lane_sync, small_url, "llama-cpp-small-resident.service"),
        asyncio.to_thread(_inspect_kv_cache_sync, kv_dir),
        asyncio.to_thread(_load_registry_and_bench_sync),
    )
    return {
        "timestamp": dt.datetime.now(tz=dt.UTC).isoformat(),
        "lanes": {
            "primary": primary,
            "fast": fast,
        },
        "kv_cache": kv_cache,
        "registry_slots": reg_info.get("registry_slots", {}),
        "latest_benchmark": reg_info.get("latest_benchmark"),
    }


@router.get("/models/{model_id}")
async def get_model(model_id: str, request: Request):
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")
    registry = get_registry()
    entry = await registry.get_model(model_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Model {model_id!r} not found")
    local = entry.get("local_path")
    entry["file_exists"] = bool(local and await asyncio.to_thread(os.path.exists, local))
    return entry


@router.get("/models/{model_id}/llama-args")
async def get_model_llama_args(model_id: str, request: Request):
    """Return the llama-server CLI args for a model + a ready-to-run restart script."""
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")

    from model_lifecycle_manager import _llama_args_to_cli, ACTIVE_SYMLINK
    registry = get_registry()
    entry = await registry.get_model(model_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Model {model_id!r} not found")

    llama_args = entry.get("llama_args", {})
    local_path = entry.get("local_path") or f"/var/lib/llama-cpp/models/{entry.get('file','')}"
    cli = _llama_args_to_cli(model_id, local_path, llama_args)

    return {
        "model_id": model_id,
        "llama_args": llama_args,
        "llama_cli": cli,
        "apply_commands": [
            f"sudo ln -sf {local_path} {ACTIVE_SYMLINK}",
            "sudo systemctl restart llama-cpp",
        ],
        "args_file": str(Path.home() / ".local/share/nixos-ai-stack/llama-active-args.env"),
    }


@router.post("/models/{model_id}/download")
async def start_download(model_id: str, request: Request):
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")
    manager = get_lifecycle_manager()
    try:
        await _apply_catalog_sha256(model_id)
        await manager.start_download(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model {model_id!r} not found")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"status": "download_started", "model_id": model_id}


@router.get("/models/{model_id}/download/stream")
async def download_progress_stream(model_id: str, request: Request):
    """SSE stream of download progress events for model_id."""
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")

    registry = get_registry()
    stop = asyncio.Event()
    queue: asyncio.Queue = asyncio.Queue(maxsize=200)

    def _on_progress(done: int, total: int, pct: float) -> None:
        try:
            queue.put_nowait({"type": "progress", "bytes_done": done, "total": total, "pct": pct})
        except asyncio.QueueFull:
            pass

    manager = get_lifecycle_manager()
    manager.subscribe_progress(model_id, _on_progress)

    async def event_gen() -> AsyncGenerator[str, None]:
        try:
            # Send current state immediately
            entry = await registry.get_model(model_id)
            if entry:
                yield _sse_event("state", {
                    "state": entry.get("state"),
                    "pct": entry.get("download_progress", 0),
                    "bytes_done": entry.get("download_bytes", 0),
                    "total": entry.get("download_total", 0),
                })

            while not stop.is_set():
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=5.0)
                    yield _sse_event("progress", evt)

                    # Check if download finished
                    entry = await registry.get_model(model_id)
                    if entry:
                        state = entry.get("state", "")
                        if state in ("verified", "failed", "active"):
                            yield _sse_event("done", {"state": state, "model_id": model_id})
                            return
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    # Check for terminal state during idle
                    entry = await registry.get_model(model_id)
                    if entry and entry.get("state") in ("verified", "failed", "active"):
                        yield _sse_event("done", {"state": entry["state"], "model_id": model_id})
                        return
        finally:
            manager.unsubscribe_progress(model_id, _on_progress)
            stop.set()

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/models/{model_id}/promote")
async def promote_model(model_id: str, request: Request):
    """Promote a VERIFIED model to ACTIVE via hot-swap."""
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")
    manager = get_lifecycle_manager()
    registry = get_registry()
    entry = await registry.get_model(model_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Model {model_id!r} not found")
    if ModelState(entry["state"]) != ModelState.VERIFIED:
        raise HTTPException(
            status_code=409,
            detail=f"Model must be VERIFIED to promote (current: {entry['state']})"
        )
    try:
        result = await manager.promote_model(model_id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    code = 200 if result.get("success") else 502
    from fastapi.responses import JSONResponse
    return JSONResponse(content=result, status_code=code)


@router.get("/models/{model_id}/promote/stream")
async def promote_progress_stream(model_id: str, request: Request):
    """SSE stream that runs the promotion and streams phase events."""
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")

    manager = get_lifecycle_manager()
    registry = get_registry()

    async def event_gen() -> AsyncGenerator[str, None]:
        yield _sse_event("phase", {"phase": "starting", "model_id": model_id})

        entry = await registry.get_model(model_id)
        if entry is None:
            yield _sse_event("error", {"message": f"model {model_id!r} not found"})
            return
        if ModelState(entry["state"]) != ModelState.VERIFIED:
            yield _sse_event("error", {"message": f"must be VERIFIED (current: {entry['state']})"})
            return

        yield _sse_event("phase", {"phase": "symlink_update"})
        try:
            result = await manager.promote_model(model_id)
        except Exception:
            logger.exception("models route: promotion failed for %s", model_id)
            yield _sse_event("error", {"message": "promotion failed; see server logs"})
            return

        yield _sse_event("done", result)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/models/{model_id}/rollback")
async def rollback_model(model_id: str, request: Request):
    """Roll back to a previously-archived model."""
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")
    manager = get_lifecycle_manager()
    try:
        result = await manager.rollback_to(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model {model_id!r} not found")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return result


@router.post("/models/{model_id}/cancel")
async def cancel_download(model_id: str, request: Request):
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")
    manager = get_lifecycle_manager()
    cancelled = await manager.cancel_download(model_id)
    return {"cancelled": cancelled, "model_id": model_id}


@router.post("/models/{model_id}/reset")
async def reset_failed_model(model_id: str, request: Request):
    """Reset a FAILED model back to VERIFIED so it can be retried."""
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")
    manager = get_lifecycle_manager()
    try:
        result = await manager.reset_failed(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model {model_id!r} not found")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return result


@router.post("/models")
async def add_model(request: Request):
    """Add a user-defined model to the catalog."""
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON body")
    registry = get_registry()
    try:
        entry = await registry.add_model(body)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"status": "added", "model": entry}


@router.delete("/models/{model_id}")
async def delete_model(model_id: str, request: Request):
    """Remove a user-defined model from the catalog."""
    _check_auth(request)
    if not _LIFECYCLE_AVAILABLE:
        raise HTTPException(status_code=503, detail="lifecycle modules unavailable")
    registry = get_registry()
    try:
        removed = await registry.delete_model(model_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if not removed:
        raise HTTPException(status_code=404, detail=f"Model {model_id!r} not found")
    return {"status": "deleted", "model_id": model_id}


# ── Stub catalog (fallback when coordinator not importable) ───────────────────

_REGISTRY_PATHS = [
    Path(os.getenv("MODEL_REGISTRY_PATH", "")),
    Path(os.getenv("DASHBOARD_DATA_DIR", "/var/lib/nixos-system-dashboard")) / "model-registry.json",
    Path(__file__).resolve().parents[4] / "ai-stack" / "mcp-servers" / "hybrid-coordinator" / "model-registry.json",
]

_MODEL_PROFILE_PATH = Path(os.getenv("MODEL_PROFILE_PATH", "")) if os.getenv("MODEL_PROFILE_PATH") else Path(__file__).resolve().parents[4] / "config" / "model-profile.json"
_MODEL_CATALOG_PATH = Path(__file__).resolve().parents[4] / "config" / "model-catalog.yaml"


def _parse_ts(value: str) -> Optional[dt.datetime]:
    try:
        if not value:
            return None
        if len(value) == 10 and value.count("-") == 2:
            value = f"{value}T00:00:00+00:00"
        elif value.endswith("Z"):
            value = value[:-1] + "+00:00"
        return dt.datetime.fromisoformat(value).astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def _age_days(value: str) -> Optional[float]:
    parsed = _parse_ts(value)
    if parsed is None:
        return None
    return round((dt.datetime.now(dt.timezone.utc) - parsed).total_seconds() / 86400, 1)


def _catalog_metadata() -> Dict[str, Any]:
    if not _MODEL_CATALOG_PATH.exists():
        return {}
    try:
        if yaml is None:
            return {}
        catalog = yaml.safe_load(_MODEL_CATALOG_PATH.read_text()) or {}
        metadata = catalog.get("_meta", {})
        if not isinstance(metadata, dict):
            return {}
        entries: Dict[str, Any] = {}
        for section in ("chat_models", "embedding_models"):
            section_entries = catalog.get(section, {})
            if isinstance(section_entries, dict):
                entries.update(section_entries)
        result = metadata.copy()
        result["entries"] = entries
        return result
    except Exception as exc:
        logger.warning("models route: failed to load catalog metadata: %s", exc)
        return {}


def _model_freshness() -> Dict[str, Any]:
    """Return active model/profile/catalog freshness for dashboard and health checks."""
    profile: Dict[str, Any] = {}
    try:
        profile = json.loads(_MODEL_PROFILE_PATH.read_text())
    except Exception:
        logger.exception("models route: failed to load model profile")
        return {
            "status": "unknown",
            "action_required": True,
            "reason": "model profile unavailable",
            "profile_path": str(_MODEL_PROFILE_PATH),
        }

    meta = profile.get("_meta", {}) if isinstance(profile.get("_meta"), dict) else {}
    catalog = _catalog_metadata()
    max_age = int(profile.get("freshness_max_age_days") or catalog.get("freshness_max_age_days") or 30)
    model_id = profile.get("model_id")
    probe_model_id = profile.get("probe_model_id")
    model_path = profile.get("model_path")
    reviewed_at = meta.get("reviewed_at") or meta.get("last_updated")
    probed_at = profile.get("probed_at")
    catalog_reviewed_at = catalog.get("last_updated")

    profile_age_days = _age_days(str(reviewed_at or ""))
    probe_age_days = _age_days(str(probed_at or ""))
    catalog_age_days = _age_days(str(catalog_reviewed_at or ""))

    active_model_path_state = "unknown"
    try:
        active_model_path_exists = bool(model_path and Path(model_path).exists())
        active_model_path_state = "readable" if active_model_path_exists else "missing"
    except PermissionError:
        active_model_path_exists = None
        active_model_path_state = "restricted"
    except OSError:
        active_model_path_exists = None

    reasons = []
    if not reviewed_at:
        reasons.append("missing profile review timestamp")
    if profile_age_days is None or profile_age_days > max_age:
        reasons.append("model profile review is stale")
    if probe_age_days is None or probe_age_days > max_age:
        reasons.append("model probe is stale")
    if catalog_age_days is None or catalog_age_days > int(catalog.get("freshness_max_age_days") or max_age):
        reasons.append("model catalog review is stale")
    if model_id != probe_model_id:
        reasons.append("probe model does not match active model")
    if active_model_path_state in {"missing", "unknown"}:
        reasons.append("active model path is not readable")
    declared_files = {
        entry.get("file")
        for entry in catalog.get("entries", {}).values()
        if isinstance(entry, dict) and entry.get("file")
    }
    active_model_file = None
    if active_model_path_exists:
        try:
            active_model_file = Path(model_path).resolve(strict=True).name
        except OSError:
            active_model_file = Path(model_path).name
    if active_model_file and active_model_file not in declared_files:
        reasons.append("active model file is not declared in the runtime catalog")

    status_value = "stale" if reasons else "fresh"
    return {
        "status": status_value,
        "action_required": bool(reasons),
        "reason": "; ".join(reasons) if reasons else "profile, probe, catalog, and active path are within policy",
        "max_age_days": max_age,
        "profile_age_days": profile_age_days,
        "probe_age_days": probe_age_days,
        "catalog_age_days": catalog_age_days,
        "active_model_id": model_id,
        "probe_model_id": probe_model_id,
        "active_model_path": model_path,
        "active_model_path_exists": active_model_path_exists,
        "active_model_path_state": active_model_path_state,
        "profile_reviewed_at": reviewed_at,
        "probed_at": probed_at,
        "catalog_reviewed_at": catalog_reviewed_at,
        "catalog_version": catalog.get("version"),
        "active_model_file": active_model_file,
        "active_model_catalogued": bool(active_model_file and active_model_file in declared_files),
        "profile_path": str(_MODEL_PROFILE_PATH),
        "catalog_path": str(_MODEL_CATALOG_PATH),
    }


def _stub_catalog(reason: str = "live registry unavailable"):
    """Degraded catalog: the persisted registry JSON, else an empty list.

    Always marked `available: False` / `stub: True` so a consumer cannot mistake
    it for the live registry. The registry-file snapshot has `source: registry_file`.
    """
    out = _registry_snapshot_body()
    out["available"] = False
    out["stub"] = True
    out["reason"] = reason
    out.setdefault("source", "stub")
    return out


def _registry_snapshot_body():
    for reg_path in _REGISTRY_PATHS:
        if not reg_path or not reg_path.exists():
            continue
        try:
            data = json.loads(reg_path.read_text())
            models = data.get("models", [])
            # Enrich with disk presence
            for m in models:
                local = m.get("local_path")
                try:
                    m["file_exists"] = bool(local and Path(local).exists())
                except (PermissionError, OSError):
                    m["file_exists"] = None
            return {"models": models, "count": len(models), "source": "registry_file", "freshness": _model_freshness()}
        except Exception as _e:
            logger.warning("models route: failed to read registry file %s: %s", reg_path, _e)
    return {
        "models": [],
        "count": 0,
        "freshness": _model_freshness(),
        "error": "lifecycle modules not available — coordinator may still be loading",
    }
