"""PM Progress Dashboard — the live backend for `assets/aqos-progress-tracker.html`.

Implements:
- `GET /api/pm/progress`: program-wide PM rollup projected from read-only git
  evidence by `scripts/ai/aq-pm-tracker --all-json`, backed by a 15-second TTL
  in-memory cache (`?refresh=1` bypasses cache) and enriched with Beads-style
  `dev_tracker` metadata (`ready_count`, `claims`, `cache_hit`, `latency_ms`).
- `GET /api/pm/ready`: Beads `bd ready` unblocked task queue + lane claims.
- `POST /api/pm/accept`: strictly owner-gated acceptance sign-off + cache clear.
- `POST /api/pm/claim`: lane claim assignment + cache clear.

Deliberately SHELLS OUT to `aq-pm-tracker` rather than importing its project()
functions directly, and loads the stdlib-only `scripts/ai/lib/dev_tracker.py`
lazily so this route stays free of extra runtime dependencies.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

# The dashboard runs sandboxed (ProtectSystem) under a bare python whose PATH has
# systemctl but NOT git, and where the CLI's `#!/usr/bin/env python3` shebang
# cannot resolve (/usr/bin/env hidden). So invoke aq-pm-tracker with an EXPLICIT
# interpreter (sys.executable — the CLI is stdlib-only) and an augmented PATH so
# its bounded read-only git/systemctl/aq-event evidence sources resolve.
_TRACKER_ENV = {
    **os.environ,
    "PATH": "/run/current-system/sw/bin:/run/wrappers/bin:" + os.environ.get("PATH", ""),
    "AQ_PM_ALLOW_CACHE": "1",
}

from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)


def _resolve_repo_root() -> Path:
    env_root = os.environ.get("REPO_ROOT", "").strip()
    if env_root:
        p = Path(env_root)
        if p.is_dir():
            return p
    prsi = os.environ.get("PRSI_POLICY_FILE", "").strip()
    if prsi:
        p = Path(prsi).resolve().parents[1]
        if p.is_dir():
            return p
    return Path(__file__).resolve().parents[4]


_REPO_ROOT = _resolve_repo_root()
_TRACKER_CLI = _REPO_ROOT / "scripts" / "ai" / "aq-pm-tracker"
_DEV_TRACKER_LIB = _REPO_ROOT / "scripts" / "ai" / "lib" / "dev_tracker.py"
_SUBPROCESS_TIMEOUT_SECONDS = 30
_PROGRESS_CACHE_TTL_SECONDS = 15.0

_PROGRESS_CACHE: dict[str, Any] = {
    "data": None,
    "ts": 0.0,
    "subprocess_fn": None,
}
_DEV_TRACKER_STATE: dict[str, Any] = {"mod": None}

router = APIRouter(tags=["pm"])


def _invalidate_progress_cache() -> None:
    _PROGRESS_CACHE["data"] = None
    _PROGRESS_CACHE["ts"] = 0.0
    _PROGRESS_CACHE["subprocess_fn"] = None


def _load_dev_tracker() -> Any:
    if _DEV_TRACKER_STATE["mod"] is not None:
        return _DEV_TRACKER_STATE["mod"]
    if not _DEV_TRACKER_LIB.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ouros_dev_tracker", _DEV_TRACKER_LIB)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _DEV_TRACKER_STATE["mod"] = mod
    return mod


def _dev_tracker_summary(cache_hit: bool, elapsed_ms: float) -> dict[str, Any]:
    mod = _load_dev_tracker()
    ready_count = 0
    claims: dict[str, Any] = {}
    if mod is not None:
        try:
            ready_items = mod.get_ready_queue(repo_root=_REPO_ROOT)
            ready_count = len(ready_items)
            claims = mod.get_claims(repo_root=_REPO_ROOT)
        except Exception as exc:
            logger.warning("dev_tracker summary degraded: %s", exc)
    return {
        "ready_count": ready_count,
        "claims": claims,
        "cache_hit": cache_hit,
        "latency_ms": round(elapsed_ms, 2),
    }


@router.get("/pm/progress")
async def get_pm_progress(refresh: int = 0) -> dict[str, Any]:
    """Live program-management rollup for the dashboard's Program tab.

    Returns the `aq-pm-tracker --all-json` aggregate enriched with `dev_tracker`
    (`ready_count`, `claims`, `cache_hit`, `latency_ms`), backed by a 15s TTL
    in-memory cache (bypass with `?refresh=1`).
    """
    t0 = time.monotonic()
    now = t0
    current_exec = asyncio.create_subprocess_exec
    cached_data = _PROGRESS_CACHE["data"]
    cache_fresh = (
        not refresh
        and isinstance(cached_data, dict)
        and _PROGRESS_CACHE["subprocess_fn"] is current_exec
        and (now - float(_PROGRESS_CACHE["ts"])) < _PROGRESS_CACHE_TTL_SECONDS
    )

    if cache_fresh and isinstance(cached_data, dict):
        result: dict[str, Any] = dict(cached_data)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        result["dev_tracker"] = _dev_tracker_summary(cache_hit=True, elapsed_ms=elapsed_ms)
        return result

    if not _TRACKER_CLI.is_file():
        raise HTTPException(status_code=503, detail="aq-pm-tracker CLI not found")

    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(_TRACKER_CLI),
            "--all-json",
            cwd=str(_REPO_ROOT),
            env=_TRACKER_ENV,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(), timeout=_SUBPROCESS_TIMEOUT_SECONDS
        )
    except TimeoutError:
        logger.error("aq-pm-tracker --all-json timed out after %ss", _SUBPROCESS_TIMEOUT_SECONDS)
        raise HTTPException(status_code=504, detail="pm-tracker projection timed out") from None
    except Exception as exc:
        logger.error("aq-pm-tracker --all-json failed to launch: %s", exc)
        raise HTTPException(status_code=500, detail="pm-tracker projection failed to launch") from None

    if proc.returncode != 0:
        logger.error(
            "aq-pm-tracker --all-json exited %s: %s",
            proc.returncode,
            stderr.decode("utf-8", errors="replace")[:500],
        )
        raise HTTPException(status_code=500, detail="pm-tracker projection failed")

    try:
        data: dict[str, Any] = json.loads(stdout.decode("utf-8"))
    except json.JSONDecodeError as exc:
        logger.error("aq-pm-tracker --all-json emitted invalid JSON: %s", exc)
        raise HTTPException(status_code=500, detail="pm-tracker projection returned invalid JSON") from None

    _PROGRESS_CACHE["data"] = data
    _PROGRESS_CACHE["ts"] = time.monotonic()
    _PROGRESS_CACHE["subprocess_fn"] = current_exec

    result = dict(data)
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    result["dev_tracker"] = _dev_tracker_summary(cache_hit=False, elapsed_ms=elapsed_ms)
    return result


@router.get("/pm/ready")
async def get_pm_ready(lane: str | None = None) -> dict[str, Any]:
    """Return Beads-style unblocked ready queue + active lane claims."""
    t0 = time.monotonic()
    mod = _load_dev_tracker()
    if mod is None:
        raise HTTPException(status_code=503, detail="dev-tracker library unavailable")
    try:
        ready = mod.get_ready_queue(lane=lane, repo_root=_REPO_ROOT)
        claims = mod.get_claims(repo_root=_REPO_ROOT)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid lane filter") from None
    except Exception as exc:
        logger.error("failed to load ready queue: %s", exc)
        raise HTTPException(status_code=500, detail="failed to load ready queue") from None

    return {
        "ready": ready,
        "count": len(ready),
        "claims": claims,
        "lane": lane,
        "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
    }


@router.post("/pm/accept")
async def post_pm_accept(payload: dict[str, Any]) -> dict[str, Any]:
    """Strictly owner-gated acceptance recording; clears progress TTL cache."""
    mod = _load_dev_tracker()
    if mod is None:
        raise HTTPException(status_code=503, detail="dev-tracker library unavailable")

    plan_id = str(payload.get("plan_id") or payload.get("plan") or "").strip()
    item_id = str(payload.get("item_id") or payload.get("item") or "").strip()
    by = str(payload.get("by") or payload.get("owner") or "").strip()
    note = str(payload.get("note") or "").strip()

    if not plan_id or not item_id or not by:
        raise HTTPException(status_code=400, detail="plan_id, item_id, and by are required")

    try:
        result = mod.record_owner_acceptance(
            plan_id=plan_id,
            item_id=item_id,
            owner=by,
            note=note,
            repo_root=_REPO_ROOT,
        )
    except PermissionError:
        raise HTTPException(
            status_code=403,
            detail="owner acceptance is restricted to authorized owner accounts",
        ) from None
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid plan_id or item_id") from None
    except (FileNotFoundError, KeyError):
        raise HTTPException(status_code=404, detail="plan or item not found") from None
    except Exception as exc:
        logger.error("record_owner_acceptance failed: %s", exc)
        raise HTTPException(status_code=500, detail="failed to record owner acceptance") from None

    _invalidate_progress_cache()
    return {
        "ok": True,
        "plan_id": result["plan_id"],
        "item_id": result["item_id"],
        "acceptance": result["acceptance"],
        "status": "accepted",
    }


@router.post("/pm/claim")
async def post_pm_claim(payload: dict[str, Any]) -> dict[str, Any]:
    """Record a lane claim on a plan item; clears progress TTL cache."""
    mod = _load_dev_tracker()
    if mod is None:
        raise HTTPException(status_code=503, detail="dev-tracker library unavailable")

    plan_id = str(payload.get("plan_id") or payload.get("plan") or "").strip()
    item_id = str(payload.get("item_id") or payload.get("item") or "").strip()
    lane = str(payload.get("lane") or "").strip()

    if not plan_id or not item_id or not lane:
        raise HTTPException(status_code=400, detail="plan_id, item_id, and lane are required")

    try:
        claim = mod.claim_task(
            plan_id=plan_id,
            item_id=item_id,
            lane=lane,
            repo_root=_REPO_ROOT,
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid plan_id, item_id, or lane") from None
    except (FileNotFoundError, KeyError):
        raise HTTPException(status_code=404, detail="plan or item not found") from None
    except Exception as exc:
        logger.error("claim_task failed: %s", exc)
        raise HTTPException(status_code=500, detail="failed to claim task") from None

    _invalidate_progress_cache()
    return {
        "ok": True,
        "claim": claim,
    }
