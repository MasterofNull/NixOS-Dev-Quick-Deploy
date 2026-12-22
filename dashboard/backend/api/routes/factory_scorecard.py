"""Read-only SOTA 20-Layer Factory KPI Scorecard API route (/api/factory/scorecard)."""
from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter

logger = logging.getLogger(__name__)
router = APIRouter()

_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_HALT_DIR = Path("/var/lib/ai-stack/halt")


def _repo_root() -> Path:
    raw = os.environ.get("AQ_FACTORY_REPO_ROOT", "").strip()
    return Path(raw) if raw else _DEFAULT_REPO_ROOT


def _halt_dir() -> Path:
    raw = os.environ.get("AQ_HALT_STATE_DIR", "").strip()
    return Path(raw) if raw else _DEFAULT_HALT_DIR


def _read_ratchet(root: Path) -> dict[str, Any]:
    path = root / "config" / ".ratchet-baseline.json"
    if not path.is_file():
        return {"available": False, "metrics": None, "generated_at": None}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {
            "available": True,
            "schema_version": data.get("schema_version"),
            "generated_at": data.get("generated_at"),
            "metrics": data.get("metrics") or {},
        }
    except Exception:
        logger.warning("Failed to read factory scorecard artifact", exc_info=True)
        return {"available": False, "error": "read_failed"}


def _read_workflow_dag(root: Path) -> dict[str, Any]:
    path = root / "factory" / "factory.yaml"
    if not path.is_file():
        return {"available": False, "stages": [], "workers": [], "edges": []}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        wf = data.get("workflow") or data.get("blueprint") or {}
        stages = wf.get("stages") or data.get("stages") or []
        workers = data.get("workers") or []
        edges = wf.get("edges") or wf.get("transitions") or []
        return {
            "available": True,
            "stage_count": len(stages),
            "worker_count": len(workers),
            "edge_count": len(edges),
        }
    except Exception:
        logger.warning("Failed to read factory scorecard artifact", exc_info=True)
        return {"available": False, "error": "read_failed"}


def _read_halt_state(halt_dir: Path) -> dict[str, Any]:
    path = halt_dir / "halt-state.json"
    if not path.is_file():
        return {"available": False, "halted": False, "epoch": 0, "reason": None}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {
            "available": True,
            "halted": bool(data.get("active", False)),
            "epoch": int(data.get("epoch", 0)),
            "reason": data.get("reason"),
            "timestamp": data.get("timestamp"),
        }
    except Exception:
        logger.warning("Failed to read factory halt state", exc_info=True)
        return {"available": False, "halted": False, "error": "read_failed"}


def _read_taint_rules(root: Path) -> dict[str, Any]:
    path = root / "config" / "semgrep" / "aq-os-taint.yaml"
    if not path.is_file():
        return {"available": False, "rule_count": 0, "rule_ids": []}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        rules = data.get("rules") or []
        rule_ids = [r.get("id") for r in rules if isinstance(r, dict) and r.get("id")]
        return {"available": True, "rule_count": len(rule_ids), "rule_ids": rule_ids}
    except Exception:
        logger.warning("Failed to read factory taint rules", exc_info=True)
        return {"available": False, "rule_count": 0, "rule_ids": [], "error": "read_failed"}


def _read_calibration(root: Path) -> dict[str, Any]:
    path = root / "tests" / "calibration" / "poisoned-prs.json"
    if not path.is_file():
        return {"available": False, "total_fixtures": 0, "poisoned_count": 0, "benign_count": 0}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fixtures = data.get("fixtures") if isinstance(data, dict) else data
        if not isinstance(fixtures, list):
            return {"available": False, "total_fixtures": 0, "poisoned_count": 0, "benign_count": 0}
        poisoned = sum(1 for f in fixtures if isinstance(f, dict) and f.get("expected_detect") is True)
        benign = sum(1 for f in fixtures if isinstance(f, dict) and f.get("expected_detect") is False)
        return {
            "available": True,
            "total_fixtures": len(fixtures),
            "poisoned_count": poisoned,
            "benign_count": benign,
        }
    except Exception:
        logger.warning("Failed to read factory calibration fixtures", exc_info=True)
        return {"available": False, "total_fixtures": 0, "poisoned_count": 0, "benign_count": 0, "error": "read_failed"}


def _tcp_up(port: int, timeout: float = 0.25) -> bool:
    import socket as _sock
    try:
        with _sock.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except Exception:
        return False


def _read_ecosystems(root: Path) -> dict[str, Any]:
    """Report live socket status, wiring & PATH availability of Wave 5a-15 ecosystems."""
    configs = {
        "promptfoo": (root / "config" / "promptfoo" / "aq-eval.yaml").is_file(),
        "renovate": (root / ".github/renovate.json").is_file(),
        "warp_bridge": (root / "scripts" / "ai" / "aq-warp-bridge").is_file(),
        "tla_halt_spec": (root / "specs" / "tla" / "AQHaltAndLease.tla").is_file(),
        "nats_module": (root / "nix" / "modules" / "services" / "nats.nix").is_file(),
        "openclaw_module": (root / "nix" / "modules" / "services" / "openclaw.nix").is_file(),
        "artex_policy": (root / "config" / "artex-defensive-intake.yaml").is_file(),
        "aq_deploy": (root / "scripts" / "deploy" / "aq-deploy").is_file(),
        "cosmic_iso": (root / "nix" / "iso" / "aqos-cosmic-iso.nix").is_file(),
    }
    binaries = {
        name: shutil.which(bin_name) is not None
        for name, bin_name in (
            ("warp_terminal", "warp-terminal"),
            ("temporal", "temporal"),
            ("nats_server", "nats-server"),
            ("litellm", "litellm"),
            ("promptfoo", "promptfoo"),
            ("renovate", "renovate"),
            ("z3", "z3"),
            ("lean4", "lean"),
            ("tlaplus", "tlc"),
            ("incus", "incus"),
            ("podman", "podman"),
            ("godot", "godot4"),
            ("glslc", "glslc"),
        )
    }
    return {
        "nats": {"active": _tcp_up(4222), "installed": binaries["nats_server"]},
        "temporal": {"active": _tcp_up(7233), "installed": binaries["temporal"]},
        "artex": {"active": _tcp_up(8097), "installed": shutil.which("artex") is not None},
        "openclaw": {"active": _tcp_up(18789), "installed": shutil.which("openclaw") is not None},
        "litellm": {"active": _tcp_up(4000), "installed": binaries["litellm"]},
        "factory_runner": {"active": _tcp_up(8098), "installed": (root / "scripts/ai/aq-factory-runner").is_file()},
        "warp": {"active": binaries["warp_terminal"], "installed": binaries["warp_terminal"]},
        "proof_checkers": {"active": binaries["z3"] and binaries["tlaplus"], "installed": binaries["z3"]},
        "gamedev": {"active": binaries["godot"] and binaries["glslc"], "installed": binaries["glslc"]},
        "containers": {"active": binaries["incus"] or binaries["podman"], "installed": binaries["podman"]},
        "configs": configs,
        "binaries_on_path": binaries,
        "wired_count": sum(1 for v in configs.values() if v),
        "installed_count": sum(1 for v in binaries.values() if v),
    }


def _read_security_posture(root: Path) -> dict[str, Any]:
    """Summarize active CVE exceptions, local Semgrep guards, and pending attention alerts."""
    from datetime import date as _date
    today = _date.today().isoformat()
    active_exc = 0
    expired_exc = 0
    exc_path = root / "config" / "security-exceptions.json"
    if exc_path.is_file():
        try:
            data = json.loads(exc_path.read_text(encoding="utf-8"))
            for item in data.get("exceptions", []):
                exp = str(item.get("expires", ""))
                if exp and exp >= today:
                    active_exc += 1
                else:
                    expired_exc += 1
        except Exception:
            logger.warning("Failed to read security-exceptions.json", exc_info=True)

    pending_alerts = 0
    for candidate in (
        Path.home() / ".local" / "share" / "nixos-ai-stack" / "attention-queue.json",
        Path("/var/lib/nixos-ai-stack/attention-queue.json"),
    ):
        if candidate.is_file():
            try:
                q = json.loads(candidate.read_text(encoding="utf-8"))
                items = q.get("items", q) if isinstance(q, dict) else q
                if isinstance(items, list):
                    pending_alerts = sum(
                        1 for it in items if isinstance(it, dict) and it.get("status") in (None, "pending", "open")
                    )
                break
            except Exception:
                logger.warning("Failed to read attention queue", exc_info=True)

    return {
        "active_cve_exceptions": active_exc,
        "expired_cve_exceptions": expired_exc,
        "pending_alerts": pending_alerts,
    }


@router.get("/factory/scorecard")
async def get_factory_scorecard() -> dict[str, Any]:
    root = _repo_root()
    halt_dir = _halt_dir()
    return {
        "schema_version": "factory.scorecard.v1",
        "ratchet": _read_ratchet(root),
        "workflow_dag": _read_workflow_dag(root),
        "halt_state": _read_halt_state(halt_dir),
        "taint_rules": _read_taint_rules(root),
        "calibration": _read_calibration(root),
        "ecosystems": _read_ecosystems(root),
        "security_posture": _read_security_posture(root),
    }
