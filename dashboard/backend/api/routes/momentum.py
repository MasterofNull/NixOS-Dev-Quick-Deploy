"""Positive Momentum & Golden Patterns API route (GET /api/momentum/golden).

Computes live positive engineering & runtime signals in a background thread
(`asyncio.to_thread`) backed by a 30-second mtime/TTL cache so requests stay
fast (<50ms cached) and never block the FastAPI event loop.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter

logger = logging.getLogger(__name__)
router = APIRouter(tags=["momentum"])
try:
    from .maintenance import router as _maintenance_router

    router.include_router(_maintenance_router)
except ImportError:
    pass

_CACHE_TTL_SECONDS = 30.0
_GIT_TIMEOUT_SECONDS = 5.0
_WIN_COMMIT_RE = re.compile(r"^(feat|perf|fix)(\([^)]+\))?!?:")
_AUGMENTED_PATH = "/run/current-system/sw/bin:/run/wrappers/bin:" + os.environ.get("PATH", "")

_MOMENTUM_CACHE: dict[str, Any] = {
    "data": None,
    "ts": 0.0,
    "fingerprint": None,
}


def _invalidate_momentum_cache() -> None:
    _MOMENTUM_CACHE["data"] = None
    _MOMENTUM_CACHE["ts"] = 0.0
    _MOMENTUM_CACHE["fingerprint"] = None


def _resolve_repo_root() -> Path:
    for var in ("AQ_MOMENTUM_REPO_ROOT", "REPO_ROOT"):
        raw = os.environ.get(var, "").strip()
        if raw:
            p = Path(raw)
            if p.is_dir():
                return p
    return Path(__file__).resolve().parents[4]


def _bandit_state_path() -> Path:
    raw = os.environ.get("AQ_BANDIT_STATE_PATH", "").strip()
    return Path(raw) if raw else Path("/var/lib/ai-stack/hybrid/bandit-state.json")


def _lsm_path() -> Path:
    raw = os.environ.get("AQ_LSM_PATH", "").strip()
    return Path(raw) if raw else Path("/sys/kernel/security/lsm")


def _stat_mtime_ns(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def _compute_fingerprint(repo_root: Path, bandit_path: Path, lsm_path: Path) -> tuple[str, int, int, int]:
    git_head_mtime = _stat_mtime_ns(repo_root / ".git" / "HEAD")
    registry_mtime = _stat_mtime_ns(repo_root / "config" / "model-registry.json")
    bandit_mtime = _stat_mtime_ns(bandit_path)
    return (f"{repo_root}|{bandit_path}|{lsm_path}", git_head_mtime, registry_mtime, bandit_mtime)


def _count_recent_7d_wins_sync(repo_root: Path) -> int:
    """Count feat/perf/fix commits in the last 7 days; safe 0 fallback if git unavailable."""
    git_bin = shutil.which("git", path=_AUGMENTED_PATH)
    if not git_bin:
        return 0
    try:
        proc = subprocess.run(  # noqa: S603
            [git_bin, "-C", str(repo_root), "log", "--since=7 days ago", "--format=%s"],
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_SECONDS,
            env={**os.environ, "PATH": _AUGMENTED_PATH},
            check=False,
        )
        if proc.returncode != 0:
            return 0
        return sum(
            1
            for line in proc.stdout.splitlines()
            if _WIN_COMMIT_RE.match(line.strip())
        )
    except Exception as exc:
        logger.debug("momentum: git log 7d wins unavailable: %s", exc)
        return 0


def _read_containment_tier_sync(lsm_path: Path) -> dict[str, Any]:
    """Read /sys/kernel/security/lsm to confirm landlock + apparmor + bpf active."""
    try:
        raw = lsm_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return {
            "tier": "unknown",
            "landlock": False,
            "apparmor": False,
            "bpf": False,
            "active_lsms": [],
        }
    lsms = [tok.strip().lower() for tok in raw.split(",") if tok.strip()]
    lsm_set = set(lsms)
    landlock = "landlock" in lsm_set
    apparmor = "apparmor" in lsm_set
    bpf = "bpf" in lsm_set
    if landlock and apparmor and bpf:
        tier = "full"
    elif landlock or apparmor or bpf:
        tier = "partial"
    else:
        tier = "minimal"
    return {
        "tier": tier,
        "landlock": landlock,
        "apparmor": apparmor,
        "bpf": bpf,
        "active_lsms": lsms,
    }


_REMOTE_MODEL_MARKERS = (
    "claude",
    "anthropic",
    "gpt-",
    "openai",
    "o1",
    "o3",
    "o4",
    "gemini",
    "google",
    "codex",
    "remote",
)
_LOCAL_MODEL_MARKERS = (
    "local",
    "qwen",
    "llama",
    "ollama",
    "vllm",
    "gguf",
    "mistral",
    "deepseek-r1-distill",
    "phi",
    "gemma",
)


def _is_local_model_id(model_id: str) -> bool:
    lower = model_id.strip().lower()
    if not lower or any(marker in lower for marker in _REMOTE_MODEL_MARKERS):
        return False
    return any(marker in lower for marker in _LOCAL_MODEL_MARKERS)


def _read_bandit_local_share_sync(bandit_path: Path) -> float | None:
    """Read local-routing share percentage from bandit-state.json with graceful None fallback."""
    if not bandit_path.is_file():
        return None
    try:
        data = json.loads(bandit_path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.debug("momentum: bandit-state unreadable: %s", exc)
        return None
    if not isinstance(data, dict):
        return None

    classes = data.get("task_classes")
    if isinstance(classes, dict):
        local_pulls = total_pulls = 0
        for models in classes.values():
            if not isinstance(models, dict):
                continue
            for model_id, arm in models.items():
                pulls = arm.get("pulls") if isinstance(arm, dict) else None
                if isinstance(pulls, (int, float)) and pulls > 0:
                    total_pulls += pulls
                    if arm.get("is_local") is True or _is_local_model_id(str(model_id)):
                        local_pulls += pulls
        if total_pulls > 0:
            return round(100.0 * local_pulls / total_pulls, 1)

    for key in ("local_share_pct", "bandit_local_share_pct"):
        val = data.get(key)
        if isinstance(val, (int, float)):
            return round(max(0.0, min(100.0, float(val))), 1)

    raw_share = data.get("local_share")
    if isinstance(raw_share, (int, float)):
        pct = float(raw_share) * 100.0 if 0.0 <= float(raw_share) <= 1.0 else float(raw_share)
        return round(max(0.0, min(100.0, pct)), 1)

    arms = data.get("arms")
    if isinstance(arms, dict) and arms:
        local_pulls = 0.0
        total_pulls = 0.0
        for name, arm in arms.items():
            if not isinstance(arm, dict):
                continue
            pulls = arm.get("pulls", arm.get("count", arm.get("n")))
            if pulls is None and isinstance(arm.get("alpha"), (int, float)) and isinstance(arm.get("beta"), (int, float)):
                pulls = max(0.0, float(arm["alpha"]) + float(arm["beta"]) - 2.0)
            if isinstance(pulls, (int, float)) and pulls > 0:
                total_pulls += float(pulls)
                if "local" in str(name).lower():
                    local_pulls += float(pulls)
        if total_pulls > 0:
            return round((local_pulls / total_pulls) * 100.0, 1)

    return None


def _read_inference_wins_sync(repo_root: Path) -> dict[str, Any]:
    """Read live local inference perf or registry baseline; return None for unmeasured metrics."""
    decode_tok_s: float | None = None
    prefill_tok_s: float | None = None
    mtp_acceptance_pct: float | None = None
    vmswap_gib: float | None = None
    source = "unavailable"

    # Live benchmark receipt if present under /var/lib/ai-stack/benchmarks or hybrid perf window
    for bench_candidate in (
        Path("/var/lib/ai-stack/hybrid/performance-window.json"),
        Path("/var/lib/ai-stack/benchmarks/latest.json"),
    ):
        if not bench_candidate.is_file():
            continue
        try:
            bdata = json.loads(bench_candidate.read_text(encoding="utf-8"))
            summary = bdata.get("summary") if isinstance(bdata, dict) and isinstance(bdata.get("summary"), dict) else bdata
            if not isinstance(summary, dict):
                continue
            d_tps = summary.get("decode_tok_s") or summary.get("predicted_per_second") or summary.get("tokens_per_sec")
            p_tps = summary.get("prefill_tok_s") or summary.get("prompt_per_second")
            mtp = summary.get("mtp_acceptance_rate")
            got_live = False
            if isinstance(d_tps, (int, float)) and d_tps > 0:
                decode_tok_s = round(float(d_tps), 2)
                got_live = True
            if isinstance(p_tps, (int, float)) and p_tps > 0:
                prefill_tok_s = round(float(p_tps), 2)
                got_live = True
            if isinstance(mtp, (int, float)) and mtp >= 0:
                mtp_acceptance_pct = round(float(mtp) * 100.0 if float(mtp) <= 1.0 else float(mtp), 1)
                got_live = True
            if got_live:
                source = "live_benchmark"
                break
        except Exception as exc:
            logger.debug("momentum: benchmark read failed for %s: %s", bench_candidate, exc)

    # 3. Live llama-cpp cgroup VmSwap reading (None when cgroup file is unreadable)
    swap_file = Path("/sys/fs/cgroup/system.slice/llama-cpp.service/memory.swap.current")
    try:
        if swap_file.is_file():
            raw_swap = swap_file.read_text(encoding="utf-8").strip()
            if raw_swap.isdigit():
                vmswap_gib = round(int(raw_swap) / (1024 ** 3), 3)
    except OSError:
        pass

    return {
        "decode_tok_s": decode_tok_s,
        "prefill_tok_s": prefill_tok_s,
        "mtp_acceptance_pct": mtp_acceptance_pct,
        "vmswap_gib": vmswap_gib,
        "source": source,
    }


def _build_golden_patterns(
    recent_7d_wins: int,
    inference_wins: dict[str, Any],
    bandit_local_share_pct: float | None,
    containment_tier: dict[str, Any],
) -> list[dict[str, str]]:
    lsm_active = containment_tier.get("tier") == "full"
    lsm_list = [k for k in ("landlock", "apparmor", "bpf") if containment_tier.get(k)]
    inf_parts: list[str] = []
    if inference_wins.get("decode_tok_s") is not None:
        inf_parts.append(f"{inference_wins['decode_tok_s']} tok/s")
    if inference_wins.get("mtp_acceptance_pct") is not None:
        inf_parts.append(f"MTP {inference_wins['mtp_acceptance_pct']}%")
    if inference_wins.get("vmswap_gib") is not None:
        inf_parts.append(f"{inference_wins['vmswap_gib']} GiB swap")
    inf_source = inference_wins.get("source") or "unavailable"
    inf_summary = (
        f"{' · '.join(inf_parts)} ({inf_source})"
        if inf_parts
        else f"unmeasured ({inf_source})"
    )
    return [
        {
            "id": "GP-01",
            "title": "MoE + MTP Hybrid Offload",
            "measured_win": inf_summary,
            "status": "active" if inference_wins.get("decode_tok_s") is not None else "ready",
        },
        {
            "id": "GP-02",
            "title": "PM mtime+HEAD Fingerprint Cache",
            "measured_win": f"{int(_CACHE_TTL_SECONDS)}s TTL mtime+HEAD cache (configured)",
            "status": "configured",
        },
        {
            "id": "GP-03",
            "title": "Hybrid RAG RRF + Int8 Qdrant",
            "measured_win": "RRF + int8 Qdrant (configured)",
            "status": "configured",
        },
        {
            "id": "GP-04",
            "title": "Kernel LSM Triple Containment",
            "measured_win": "+".join(lsm_list) if lsm_list else "probe pending",
            "status": "active" if lsm_active else "degraded",
        },
        {
            "id": "GP-05",
            "title": "Bandit Local-First Routing",
            "measured_win": (
                f"{bandit_local_share_pct}% local share"
                if bandit_local_share_pct is not None
                else "ready (awaiting bandit state)"
            ),
            "status": "active" if bandit_local_share_pct is not None else "ready",
        },
        {
            "id": "GP-06",
            "title": "Closed-Loop RSI & Tier-0 Gates",
            "measured_win": f"{recent_7d_wins} wins (7d)",
            "status": "active" if recent_7d_wins > 0 else "ready",
        },
    ]


def _compute_momentum_score(
    recent_7d_wins: int,
    golden_patterns: list[dict[str, str]],
    inference_wins: dict[str, Any],
    bandit_local_share_pct: float | None,
    containment_tier: dict[str, Any],
) -> int:
    # Weighted 0-100 positive momentum score:
    # - 30 pts: 7-day delivery velocity (saturates at 15 feat/perf/fix commits)
    # - 30 pts: active golden patterns ratio
    # - 20 pts: kernel LSM containment tier (landlock + apparmor + bpf)
    # - 15 pts: local inference cleanliness (decode speed + low swap)
    # - 5 pts: local-first bandit share bonus
    velocity_pts = min(30.0, recent_7d_wins * 2.0)
    active_gp = sum(1 for gp in golden_patterns if gp.get("status") == "active")
    gp_pts = (active_gp / max(1, len(golden_patterns))) * 30.0
    lsm_count = sum(1 for k in ("landlock", "apparmor", "bpf") if containment_tier.get(k))
    lsm_pts = (lsm_count / 3.0) * 20.0
    raw_swap = inference_wins.get("vmswap_gib")
    if inference_wins.get("decode_tok_s") is None:
        infer_pts = 0.0
    elif raw_swap is None:
        infer_pts = 10.0
    else:
        swap_gib = float(raw_swap)
        infer_pts = 15.0 if swap_gib <= 0.5 else (10.0 if swap_gib <= 2.0 else 5.0)
    bandit_pts = (
        min(5.0, (float(bandit_local_share_pct) / 100.0) * 5.0)
        if bandit_local_share_pct is not None
        else 0.0
    )
    return round(max(0.0, min(100.0, velocity_pts + gp_pts + lsm_pts + infer_pts + bandit_pts)))


def _collect_momentum_sync(repo_root: Path, bandit_path: Path, lsm_path: Path) -> dict[str, Any]:
    recent_7d_wins = _count_recent_7d_wins_sync(repo_root)
    containment_tier = _read_containment_tier_sync(lsm_path)
    bandit_local_share_pct = _read_bandit_local_share_sync(bandit_path)
    inference_wins = _read_inference_wins_sync(repo_root)
    golden_patterns = _build_golden_patterns(
        recent_7d_wins=recent_7d_wins,
        inference_wins=inference_wins,
        bandit_local_share_pct=bandit_local_share_pct,
        containment_tier=containment_tier,
    )
    momentum_score = _compute_momentum_score(
        recent_7d_wins=recent_7d_wins,
        golden_patterns=golden_patterns,
        inference_wins=inference_wins,
        bandit_local_share_pct=bandit_local_share_pct,
        containment_tier=containment_tier,
    )
    return {
        "schema_version": "momentum.golden.v1",
        "generated_at": dt.datetime.now(tz=dt.UTC).isoformat(),
        "momentum_score": momentum_score,
        "recent_7d_wins": recent_7d_wins,
        "golden_patterns": golden_patterns,
        "inference_wins": inference_wins,
        "bandit_local_share_pct": bandit_local_share_pct,
        "containment_tier": containment_tier,
    }


@router.get("/momentum/golden")
async def get_momentum_golden(refresh: int = 0) -> dict[str, Any]:
    """Return live positive momentum signals & Golden Patterns (30s mtime/TTL cache)."""
    t0 = time.monotonic()
    repo_root = _resolve_repo_root()
    bandit_path = _bandit_state_path()
    lsm_path = _lsm_path()
    fingerprint = await asyncio.to_thread(_compute_fingerprint, repo_root, bandit_path, lsm_path)

    now = time.monotonic()
    cached_data = _MOMENTUM_CACHE["data"]
    cache_fresh = (
        not refresh
        and isinstance(cached_data, dict)
        and _MOMENTUM_CACHE["fingerprint"] == fingerprint
        and (now - float(_MOMENTUM_CACHE["ts"])) < _CACHE_TTL_SECONDS
    )
    if cache_fresh and isinstance(cached_data, dict):
        result = dict(cached_data)
        result["cached"] = True
        result["latency_ms"] = round((time.monotonic() - t0) * 1000.0, 2)
        return result

    payload = await asyncio.to_thread(_collect_momentum_sync, repo_root, bandit_path, lsm_path)
    _MOMENTUM_CACHE["data"] = payload
    _MOMENTUM_CACHE["ts"] = time.monotonic()
    _MOMENTUM_CACHE["fingerprint"] = fingerprint

    result = dict(payload)
    result["cached"] = False
    result["latency_ms"] = round((time.monotonic() - t0) * 1000.0, 2)
    return result
