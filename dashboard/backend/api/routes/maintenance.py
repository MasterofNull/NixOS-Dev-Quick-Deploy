"""Read-only maintenance brief for the dashboard."""
import asyncio
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from fastapi import APIRouter

router = APIRouter(tags=["maintenance"])
_lock = asyncio.Lock()
_cache = {}


def _brief(raw: str, source: str) -> dict:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError
    score = data.get("maintenance_score")
    layers = data.get("layers")
    actions = data.get("owner_actions")
    generated = data.get("generated_at")
    if (
        not isinstance(score, (int, float))
        or isinstance(score, bool)
        or not 0 <= score <= 100
        or not isinstance(layers, dict)
        or not isinstance(actions, list)
        or not all(isinstance(action, str) for action in actions)
        or not isinstance(generated, str)
    ):
        raise ValueError
    return {
        "status": "ok",
        "source": source,
        "maintenance_score": score,
        "layers": layers,
        "owner_actions": actions,
        "generated_at": generated,
        "cached": False,
    }


def _load(report: Path) -> dict:
    try:
        with report.open() as stream:
            if 0 <= time.time() - os.fstat(stream.fileno()).st_mtime < 86400:
                return _brief(stream.read(), "report-file")
    except (OSError, ValueError, RecursionError):
        pass

    local = Path(__file__).resolve().parents[4] / "scripts/system/aq-maint-brief"
    cli = str(local) if os.access(local, os.X_OK) else shutil.which("aq-maint-brief")
    if cli:
        output = subprocess.check_output(  # noqa: S603
            [cli, "--json", "--offline"], timeout=15, text=True, stderr=subprocess.DEVNULL
        )
        return _brief(output, "live-cli")
    raise FileNotFoundError


DEFAULT_REPORT_PATH = "/var/lib/ai-stack/maintenance/latest-brief.json"


@router.get("/maintenance/brief")
async def get_maintenance_brief() -> dict:
    report = Path(os.getenv("AQ_MAINT_BRIEF_REPORT") or DEFAULT_REPORT_PATH)
    async with _lock:
        if _cache.get("report") == report and time.monotonic() < _cache["expires"]:
            return {**_cache["result"], "cached": True}
        try:
            result = await asyncio.to_thread(_load, report)
        except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
            result = {
                "status": "unavailable",
                "source": "unavailable",
                "maintenance_score": None,
                "layers": {},
                "owner_actions": [],
                "generated_at": None,
                "cached": False,
            }
        _cache.update(report=report, expires=time.monotonic() + 60, result=result)
        return result
