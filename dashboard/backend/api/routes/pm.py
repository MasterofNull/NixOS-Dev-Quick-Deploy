"""PM Progress Dashboard — the live backend for `assets/aqos-progress-tracker.html`.

Implements:
- `GET /api/pm/progress`: program-wide PM rollup projected from read-only git
  evidence by `scripts/ai/aq-pm-tracker --all-json`, backed by a 300-second
  mtime/HEAD-fingerprinted in-memory cache (`?refresh=1` bypasses cache;
  invalidates immediately when any `.agents/plans/*/tracker.json` or `.git/HEAD`
  changes) and enriched with Beads-style `dev_tracker` metadata (`ready_count`,
  `ready_ids`, `claims`, `cache_hit`, `latency_ms`).
- `GET /api/pm/ready`: Beads `bd ready` unblocked task queue + lane claims.
- `POST /api/pm/accept`: strictly owner-gated acceptance sign-off + cache clear.
- `POST /api/pm/claim`: lane claim assignment + cache clear.

Deliberately SHELLS OUT to `aq-pm-tracker` rather than importing its project()
functions directly, and imports the stdlib-only `scripts/ai/lib/dev_tracker.py`
on demand so this route stays free of extra runtime dependencies.
"""

from __future__ import annotations

import asyncio
import hmac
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

from fastapi import APIRouter, HTTPException, Request

logger = logging.getLogger(__name__)
_API_KEY = os.getenv("HYBRID_COORDINATOR_API_KEY", "")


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
_DEV_TRACKER_LIB_DIR = _REPO_ROOT / "scripts" / "ai" / "lib"
_SUBPROCESS_TIMEOUT_SECONDS = 30
_PROGRESS_CACHE_TTL_SECONDS = 300.0

_PROGRESS_CACHE: dict[str, Any] = {
    "data": None,
    "ts": 0.0,
    "subprocess_fn": None,
    "fingerprint": None,
}
_DEV_TRACKER_STATE: dict[str, Any] = {"mod": None}
_OWNER_BRIEF_STATE: dict[str, Any] = {"mod": None}

router = APIRouter(tags=["pm"])


def _load_owner_brief() -> Any:
    if _OWNER_BRIEF_STATE["mod"] is not None:
        return _OWNER_BRIEF_STATE["mod"]
    # Prefer deployed store bundle (parents[4]) before mutable REPO_ROOT checkout
    # so newly switched dashboard generations work even before main fast-forwards.
    code_lib_dir = Path(__file__).resolve().parents[4] / "scripts" / "ai" / "lib"
    lib_dir = next(
        (d for d in (code_lib_dir, _DEV_TRACKER_LIB_DIR) if (d / "owner_brief.py").is_file()),
        None,
    )
    if lib_dir is None:
        return None
    lib_str = str(lib_dir)
    if lib_str not in sys.path:
        sys.path.insert(0, lib_str)
    try:
        import owner_brief  # type: ignore[import-not-found]
    except Exception as exc:
        logger.warning("failed to import owner_brief: %s", exc)
        return None
    _OWNER_BRIEF_STATE["mod"] = owner_brief
    return owner_brief


def _invalidate_progress_cache() -> None:
    _PROGRESS_CACHE["data"] = None
    _PROGRESS_CACHE["ts"] = 0.0
    _PROGRESS_CACHE["subprocess_fn"] = None
    _PROGRESS_CACHE["fingerprint"] = None


def _read_git_head_sha(repo_root: Path) -> str:
    """Resolve current git HEAD SHA directly from .git files in <0.5ms (no subprocess)."""
    dot_git = repo_root / ".git"
    try:
        if dot_git.is_dir():
            git_dir = dot_git
        elif dot_git.is_file():
            raw_ptr = dot_git.read_text(encoding="utf-8", errors="replace").strip()
            if not raw_ptr.startswith("gitdir:"):
                return ""
            ptr = Path(raw_ptr.split(":", 1)[1].strip())
            git_dir = ptr if ptr.is_absolute() else (repo_root / ptr).resolve()
        else:
            return ""

        head_file = git_dir / "HEAD"
        head_text = head_file.read_text(encoding="utf-8", errors="replace").strip()
        if not head_text:
            return ""
        if not head_text.startswith("ref:"):
            return head_text

        ref_rel = head_text.split(":", 1)[1].strip()
        candidate_dirs = [git_dir]
        commondir_file = git_dir / "commondir"
        if commondir_file.is_file():
            common_raw = commondir_file.read_text(encoding="utf-8", errors="replace").strip()
            if common_raw:
                common_path = Path(common_raw)
                candidate_dirs.append(
                    common_path if common_path.is_absolute() else (git_dir / common_path).resolve()
                )

        for base_dir in candidate_dirs:
            ref_file = base_dir / ref_rel
            if ref_file.is_file():
                sha = ref_file.read_text(encoding="utf-8", errors="replace").strip()
                if sha:
                    return sha

        for base_dir in candidate_dirs:
            packed = base_dir / "packed-refs"
            if packed.is_file():
                for line in packed.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line or line.startswith("#") or line.startswith("^"):
                        continue
                    parts = line.split(" ", 1)
                    if len(parts) == 2 and parts[1].strip() == ref_rel:
                        return parts[0].strip()

        return head_text
    except OSError:
        return ""


def _compute_progress_fingerprint(repo_root: Path | None = None) -> tuple[str, int, int]:
    """Compute a fast (<2ms) cache fingerprint: (git_head_sha, max_tracker_mtime_ns, tracker_count)."""
    root = repo_root if repo_root is not None else _REPO_ROOT
    git_head_sha = _read_git_head_sha(root)
    plans_dir = root / ".agents" / "plans"
    max_mtime_ns = 0
    tracker_count = 0
    try:
        with os.scandir(plans_dir) as entries:
            for entry in entries:
                if not entry.is_dir(follow_symlinks=True):
                    continue
                tracker_path = os.path.join(entry.path, "tracker.json")
                try:
                    st = os.stat(tracker_path)
                except OSError:
                    continue
                tracker_count += 1
                if st.st_mtime_ns > max_mtime_ns:
                    max_mtime_ns = st.st_mtime_ns
    except OSError:
        pass
    return (git_head_sha, max_mtime_ns, tracker_count)


def _load_dev_tracker() -> Any:
    if _DEV_TRACKER_STATE["mod"] is not None:
        return _DEV_TRACKER_STATE["mod"]
    lib_dir = _DEV_TRACKER_LIB_DIR
    if not (lib_dir / "dev_tracker.py").is_file():
        return None
    lib_str = str(lib_dir)
    if lib_str not in sys.path:
        sys.path.insert(0, lib_str)
    try:
        import dev_tracker  # type: ignore[import-not-found]
    except Exception as exc:
        logger.warning("failed to import dev_tracker: %s", exc)
        return None
    _DEV_TRACKER_STATE["mod"] = dev_tracker
    return dev_tracker


def _check_operator_write_auth(request: Any) -> None:
    """Authorize mutating PM actions: loopback or valid API key (same posture as models.py)."""
    if request is None:
        return
    client_host = (request.client.host if getattr(request, "client", None) else "") or ""
    headers = getattr(request, "headers", None) or {}
    provided = headers.get("X-API-Key", "")
    if client_host in ("127.0.0.1", "::1", "localhost", "testclient"):
        return
    if _API_KEY and hmac.compare_digest(provided.encode(), _API_KEY.encode()):
        return
    raise HTTPException(status_code=403, detail="unauthorized")


def _dev_tracker_summary_sync(
    cache_hit: bool,
    elapsed_ms: float,
    projected_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    mod = _load_dev_tracker()
    ready_count = 0
    ready_ids: list[str] = []
    claims: dict[str, Any] = {}
    if mod is not None:
        try:
            if projected_data is not None:
                mod.sync(repo_root=_REPO_ROOT, write_jsonl=False, projected_data=projected_data)
            ready_items = mod.get_ready_queue(repo_root=_REPO_ROOT)
            ready_count = len(ready_items)
            ready_ids = [str(it.get("beads_id") or "") for it in ready_items if it.get("beads_id")]
            claims = mod.get_claims(repo_root=_REPO_ROOT)
        except Exception as exc:
            logger.warning("dev_tracker summary degraded: %s", exc)
    return {
        "ready_count": ready_count,
        "ready_ids": ready_ids,
        "claims": claims,
        "cache_hit": cache_hit,
        "latency_ms": round(elapsed_ms, 2),
    }


@router.get("/pm/progress")
async def get_pm_progress(refresh: int = 0) -> dict[str, Any]:
    """Live program-management rollup for the dashboard's Program tab.

    Returns the `aq-pm-tracker --all-json` aggregate enriched with `dev_tracker`
    (`ready_count`, `ready_ids`, `claims`, `cache_hit`, `latency_ms`), backed by
    a 300s mtime/HEAD-fingerprinted in-memory cache (bypass with `?refresh=1`;
    invalidates immediately when any `.agents/plans/*/tracker.json` or `.git/HEAD`
    changes).
    """
    t0 = time.monotonic()
    now = t0
    current_exec = asyncio.create_subprocess_exec
    fingerprint = _compute_progress_fingerprint(_REPO_ROOT)
    cached_data = _PROGRESS_CACHE["data"]
    cache_fresh = (
        not refresh
        and isinstance(cached_data, dict)
        and _PROGRESS_CACHE["subprocess_fn"] is current_exec
        and _PROGRESS_CACHE["fingerprint"] == fingerprint
        and (now - float(_PROGRESS_CACHE["ts"])) < _PROGRESS_CACHE_TTL_SECONDS
    )

    if cache_fresh and isinstance(cached_data, dict):
        result: dict[str, Any] = dict(cached_data)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        result["dev_tracker"] = await asyncio.to_thread(_dev_tracker_summary_sync, True, elapsed_ms, None)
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
    _PROGRESS_CACHE["fingerprint"] = fingerprint

    result = dict(data)
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    result["dev_tracker"] = await asyncio.to_thread(_dev_tracker_summary_sync, False, elapsed_ms, data)
    return result


@router.get("/pm/ready")
async def get_pm_ready(lane: str | None = None) -> dict[str, Any]:
    """Return Beads-style unblocked ready queue + active lane claims."""
    t0 = time.monotonic()
    mod = _load_dev_tracker()
    if mod is None:
        raise HTTPException(status_code=503, detail="dev-tracker library unavailable")
    try:
        ready = await asyncio.to_thread(mod.get_ready_queue, lane=lane, repo_root=_REPO_ROOT)
        claims = await asyncio.to_thread(mod.get_claims, repo_root=_REPO_ROOT)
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
async def post_pm_accept(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """Strictly owner-gated acceptance recording; clears progress TTL cache."""
    _check_operator_write_auth(request)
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
        result = await asyncio.to_thread(
            mod.record_owner_acceptance,
            plan_id=plan_id,
            item_id=item_id,
            owner=by,
            note=note,
            door="dashboard",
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
        "approval_status": result.get("approval_status"),
        "next_step": result.get("next_step"),
        "status": "proposed_pending_aq_approve",
    }


@router.post("/pm/claim")
async def post_pm_claim(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """Record a lane claim on a plan item; clears progress TTL cache."""
    _check_operator_write_auth(request)
    mod = _load_dev_tracker()
    if mod is None:
        raise HTTPException(status_code=503, detail="dev-tracker library unavailable")

    plan_id = str(payload.get("plan_id") or payload.get("plan") or "").strip()
    item_id = str(payload.get("item_id") or payload.get("item") or "").strip()
    lane = str(payload.get("lane") or "").strip()

    if not plan_id or not item_id or not lane:
        raise HTTPException(status_code=400, detail="plan_id, item_id, and lane are required")

    try:
        claim = await asyncio.to_thread(
            mod.claim_task,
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


@router.get("/pm/owner-brief")
async def get_pm_owner_brief() -> dict[str, Any]:
    """Fast, strictly read-only summary of all items awaiting owner authorization."""
    mod = _load_owner_brief()
    if mod is None:
        raise HTTPException(status_code=503, detail="owner-brief library unavailable")
    cached_progress = _PROGRESS_CACHE["data"] if isinstance(_PROGRESS_CACHE["data"], dict) else None
    try:
        return await asyncio.to_thread(
            mod.build_owner_brief,
            repo_root=_REPO_ROOT,
            projected_progress=cached_progress,
        )
    except Exception as exc:
        logger.error("failed to build owner brief: %s", exc)
        raise HTTPException(status_code=500, detail="failed to build owner brief") from None
