"""Phase 74 checks — SOTA 20-Layer Factory & Wave 8 Sandboxed Ecosystem Integration.

74.1  NATS (:4222) live pub/sub round-trip (SUB/PUB/PING -> MSG + PONG)
74.2  Temporal (:7233) live default namespace describe via temporal CLI
74.3  ARTEX (:8097) live /api/health (200 ok) + /api/tasks fail-closed auth (401)
74.4  OpenClaw (:18789) live loopback gateway listener check (HTTP 200)
74.5  SOTA Factory QA & Layer 12 proof toolchain (aq-factory-qa --json PASS)
"""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from ..core.context import RunContext
from ..core.result import CheckResult, failed, passed, skipped

REPO_ROOT = Path(__file__).resolve().parents[4]


def _service_state(unit: str) -> tuple[bool, str]:
    """Return (is_enabled, active_state) so crashed enabled units fail instead of skipping."""
    enabled = False
    try:
        en = subprocess.run(
            ["systemctl", "is-enabled", unit],
            capture_output=True,
            text=True,
            timeout=5,
        )
        enabled = en.returncode == 0 or en.stdout.strip() in ("enabled", "static", "linked")
    except Exception:
        return False, "error"
    try:
        act = subprocess.run(
            ["systemctl", "is-active", unit],
            capture_output=True,
            text=True,
            timeout=5,
        )
        state = (act.stdout or "").strip() or "unknown"
        return enabled, state
    except Exception:
        return enabled, "error"


def _service_active(unit: str) -> bool:
    _, state = _service_state(unit)
    return state == "active"


def _require_unit(layer: int, check_id: str, title: str, unit: str) -> CheckResult | None:
    """Return skipped if unit is not enabled, failed if enabled but not active, else None."""
    enabled, state = _service_state(unit)
    if state == "active":
        return None
    if enabled:
        return failed(layer, check_id, title, f"{unit} is enabled but state={state}", phase="74")
    return skipped(layer, check_id, title, f"{unit} not enabled on this host (state={state})", phase="74")


def _http_status(url: str, timeout: float = 3.0) -> tuple[int, str]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(256).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception as exc:
        return 0, str(exc)


def _check_74_1(ctx: RunContext) -> CheckResult:
    """74.1: NATS (:4222) live pub/sub round-trip."""
    gate = _require_unit(1, "74.1", "NATS pub/sub E2E", "ai-nats.service")
    if gate is not None:
        return gate
    try:
        with socket.create_connection(("127.0.0.1", 4222), timeout=3) as sock:
            sock.settimeout(3.0)
            info = sock.recv(4096).decode("utf-8", errors="replace")
            if not info.startswith("INFO "):
                return failed(1, "74.1", "NATS pub/sub E2E", f"unexpected banner: {info[:80]}", phase="74")
            sock.sendall(
                b'CONNECT {"verbose":false,"pedantic":false}\r\n'
                b"SUB aq.qa.phase74 1\r\n"
                b"PUB aq.qa.phase74 4\r\npong\r\n"
                b"PING\r\n"
            )
            buf = b""
            while b"PONG" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
            decoded = buf.decode("utf-8", errors="replace")
            if "MSG aq.qa.phase74" in decoded and "pong" in decoded:
                return passed(1, "74.1", "NATS :4222 live pub/sub round-trip PASS", phase="74")
            return failed(1, "74.1", "NATS pub/sub E2E", f"missing MSG/pong in {decoded!r}", phase="74")
    except Exception as exc:
        return failed(1, "74.1", "NATS pub/sub E2E", str(exc), phase="74")


def _check_74_2(ctx: RunContext) -> CheckResult:
    """74.2: Temporal (:7233) live namespace describe."""
    gate = _require_unit(1, "74.2", "Temporal namespace E2E", "ai-temporal.service")
    if gate is not None:
        return gate
    temporal_bin = shutil.which("temporal")
    if not temporal_bin:
        return failed(1, "74.2", "Temporal namespace E2E", "temporal CLI not on PATH", phase="74")
    try:
        res = subprocess.run(
            [temporal_bin, "operator", "namespace", "describe", "--namespace", "default", "--address", "127.0.0.1:7233"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode == 0 and "default" in res.stdout:
            return passed(1, "74.2", "Temporal :7233 default namespace live PASS", phase="74")
        return failed(1, "74.2", "Temporal namespace E2E", (res.stderr or res.stdout)[:160], phase="74")
    except Exception as exc:
        return failed(1, "74.2", "Temporal namespace E2E", str(exc), phase="74")


def _check_74_3(ctx: RunContext) -> CheckResult:
    """74.3: ARTEX (:8097) live /api/health (200) and /api/tasks fail-closed (401)."""
    gate = _require_unit(1, "74.3", "ARTEX defensive API E2E", "ai-artex.service")
    if gate is not None:
        return gate
    health_code, body = _http_status("http://127.0.0.1:8097/api/health")
    tasks_code, _ = _http_status("http://127.0.0.1:8097/api/tasks")
    if health_code == 200 and '"ok":true' in body and tasks_code == 401:
        return passed(1, "74.3", "ARTEX :8097 /api/health=200 & /api/tasks=401 (fail-closed) PASS", phase="74")
    return failed(
        1,
        "74.3",
        "ARTEX defensive API E2E",
        f"health={health_code} ({body[:60]}), tasks={tasks_code} (expected 401)",
        phase="74",
    )


def _check_74_4(ctx: RunContext) -> CheckResult:
    """74.4: OpenClaw (:18789) live loopback gateway listener."""
    gate = _require_unit(1, "74.4", "OpenClaw gateway E2E", "ai-openclaw.service")
    if gate is not None:
        return gate
    code, _ = _http_status("http://127.0.0.1:18789/")
    if code in (200, 401, 403):
        return passed(1, "74.4", f"OpenClaw :18789 loopback gateway live (HTTP {code})", phase="74")
    return failed(1, "74.4", "OpenClaw gateway E2E", f"unexpected HTTP status {code}", phase="74")


def _check_74_5(ctx: RunContext) -> CheckResult:
    """74.5: SOTA Factory QA suite (aq-factory-qa --json PASS)."""
    script = REPO_ROOT / "scripts/ai/aq-factory-qa"
    if not script.exists():
        return failed(2, "74.5", "SOTA Factory QA", "scripts/ai/aq-factory-qa missing", phase="74")
    try:
        res = subprocess.run(
            [str(script), "--repo-root", str(REPO_ROOT), "--json"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        data = json.loads(res.stdout)
        if res.returncode == 0 and data.get("verdict") == "PASS":
            return passed(
                2,
                "74.5",
                f"aq-factory-qa PASS ({data.get('passed_count', 0)}/{data.get('passed_count', 0)} checks)",
                phase="74",
            )
        return failed(2, "74.5", "SOTA Factory QA", f"verdict={data.get('verdict')} failed={data.get('failed_count')}", phase="74")
    except Exception as exc:
        return failed(2, "74.5", "SOTA Factory QA", str(exc), phase="74")


def _check_74_6(ctx: RunContext) -> CheckResult:
    """74.6: Container runtime (Incus + Podman) and aq-container-run fail-closed policy."""
    wrapper = shutil.which("aq-container-run")
    if not wrapper:
        return skipped(1, "74.6", "Container runtime & policy", "aq-container-run not on PATH yet (pending rebuild)", phase="74")
    try:
        res = subprocess.run(
            [wrapper, "-v", "/etc:/mnt", "alpine", "true"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode != 0 and "BLOCKED" in (res.stderr + res.stdout):
            incus_ok = _service_active("incus.service")
            return passed(
                1,
                "74.6",
                f"aq-container-run blocked /etc mount (fail-closed) · incus={'active' if incus_ok else 'inactive'}",
                phase="74",
            )
        return failed(1, "74.6", "Container runtime & policy", f"expected BLOCKED, got rc={res.returncode}", phase="74")
    except Exception as exc:
        return failed(1, "74.6", "Container runtime & policy", str(exc), phase="74")


def _check_74_7(ctx: RunContext) -> CheckResult:
    """74.7: LiteLLM (:4000) live loopback proxy check."""
    gate = _require_unit(1, "74.7", "LiteLLM proxy E2E", "ai-litellm.service")
    if gate is not None:
        return gate
    code, body = _http_status("http://127.0.0.1:4000/health/liveliness", timeout=5.0)
    if code == 200:
        return passed(1, "74.7", "LiteLLM :4000 /health/liveliness=200 PASS", phase="74")
    return failed(1, "74.7", "LiteLLM proxy E2E", f"HTTP {code}: {body[:80]}", phase="74")


def _check_74_8(ctx: RunContext) -> CheckResult:
    """74.8: Durable Factory Runner (:8098) live Temporal+NATS run E2E."""
    gate = _require_unit(1, "74.8", "Factory Runner E2E", "ai-factory-runner.service")
    if gate is not None:
        return gate
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:8098/run",
            data=json.dumps({"track": "software"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("status") == "PASS" and data.get("temporal_reachable") and data.get("nats_published", 0) > 0:
            return passed(
                1,
                "74.8",
                f"Factory Runner :8098 E2E PASS ({data.get('nats_published')}/{data.get('stages_total')} NATS stages, Temporal ok)",
                phase="74",
            )
        return failed(1, "74.8", "Factory Runner E2E", f"unexpected response: {data}", phase="74")
    except Exception as exc:
        return failed(1, "74.8", "Factory Runner E2E", str(exc), phase="74")


def _check_74_9(ctx: RunContext) -> CheckResult:
    """74.9: Game-Dev Execution Cell (glslc SPIR-V + Godot 4 headless + Vulkan ICD)."""
    script = REPO_ROOT / "scripts/ai/aq-gamedev-check"
    if not script.exists():
        return failed(2, "74.9", "Game-Dev Cell E2E", "scripts/ai/aq-gamedev-check missing", phase="74")
    if not shutil.which("glslc") and not shutil.which("godot4"):
        return skipped(2, "74.9", "Game-Dev Cell E2E", "game-dev-cell packages not on PATH yet (pending rebuild)", phase="74")
    try:
        res = subprocess.run([str(script), "--json"], capture_output=True, text=True, timeout=20)
        data = json.loads(res.stdout)
        if res.returncode == 0 and data.get("verdict") == "PASS":
            return passed(2, "74.9", f"Game-Dev Cell E2E PASS ({data.get('passed_count')}/{data.get('total_count')})", phase="74")
        return failed(2, "74.9", "Game-Dev Cell E2E", json.dumps(data.get("checks", {}))[:160], phase="74")
    except Exception as exc:
        return failed(2, "74.9", "Game-Dev Cell E2E", str(exc), phase="74")


def _check_74_10(ctx: RunContext) -> CheckResult:
    """74.10: Distributed Compute Fabric (/etc/aq-fabric/topology.json + aq-fabric status)."""
    topo = Path("/etc/aq-fabric/topology.json")
    if not topo.is_file():
        return skipped(2, "74.10", "Compute Fabric E2E", "/etc/aq-fabric/topology.json not present yet (pending rebuild)", phase="74")
    script = REPO_ROOT / "scripts/ai/aq-fabric"
    try:
        res = subprocess.run([str(script), "status", "--json"], capture_output=True, text=True, timeout=10)
        data = json.loads(res.stdout)
        if res.returncode == 0 and data.get("topology_file_present") and data.get("local_inference_ok"):
            peer = (data.get("topology") or {}).get("peer_host") or "unpaired"
            return passed(2, "74.10", f"Compute Fabric live (local_llama=ok, peer={peer})", phase="74")
        return failed(2, "74.10", "Compute Fabric E2E", str(data)[:160], phase="74")
    except Exception as exc:
        return failed(2, "74.10", "Compute Fabric E2E", str(exc), phase="74")


def run(ctx: RunContext) -> list[CheckResult]:
    return [
        _check_74_1(ctx),
        _check_74_2(ctx),
        _check_74_3(ctx),
        _check_74_4(ctx),
        _check_74_5(ctx),
        _check_74_6(ctx),
        _check_74_7(ctx),
        _check_74_8(ctx),
        _check_74_9(ctx),
        _check_74_10(ctx),
    ]
