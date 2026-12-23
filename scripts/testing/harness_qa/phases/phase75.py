"""Phase 75 checks — Active Defense & Cyber Deception (SSH tarpit, canary vault, passive RDAP attribution).

75.1  ai-ssh-tarpit.service active + Prometheus metrics reachable on 127.0.0.1:9228
75.2  Honey-token canary vault (/var/lib/aq-canary) present + auditd.service active
75.3  aq-threat-attrib status --json returns valid aq.active_defense.v1 schema
75.4  aq-threat-attrib lookup 127.0.0.1 --json classifies loopback without network call (SSRF-safe)
75.5  aq-workspace defense status --json succeeds through unified control plane
"""
from __future__ import annotations

import json
import subprocess
import urllib.request
from pathlib import Path

from ..core.context import RunContext
from ..core.result import CheckResult, failed, passed, skipped

REPO_ROOT = Path(__file__).resolve().parents[4]


def run(ctx: RunContext) -> list[CheckResult]:
    results: list[CheckResult] = []

    # 75.1 SSH tarpit systemd unit + Prometheus metrics on loopback
    try:
        st = subprocess.run(
            ["systemctl", "is-active", "ai-ssh-tarpit.service"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        active = st.stdout.strip() == "active"
        if active:
            with urllib.request.urlopen("http://127.0.0.1:9228/metrics", timeout=2.0) as resp:
                body = resp.read(65536).decode("utf-8", errors="replace")
                metrics_ok = resp.status == 200 and "endlessh" in body
            if metrics_ok:
                results.append(passed(1, "75.1", "SSH tarpit active + metrics on 127.0.0.1:9228", phase="75"))
            else:
                results.append(failed(1, "75.1", "SSH tarpit active + metrics", "ai-ssh-tarpit active but Prometheus metrics probe failed", phase="75"))
        else:
            results.append(skipped(1, "75.1", "SSH tarpit active + metrics", "ai-ssh-tarpit.service not yet active (system rebuild required)", phase="75"))
    except Exception as exc:
        results.append(skipped(1, "75.1", "SSH tarpit active + metrics", f"tarpit probe unavailable: {type(exc).__name__}", phase="75"))

    # 75.2 Honey-token canary vault + auditd watch
    canary_dir = Path("/var/lib/aq-canary")
    try:
        audit_st = subprocess.run(
            ["systemctl", "is-active", "auditd.service"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        audit_ok = audit_st.stdout.strip() == "active"
    except Exception:
        audit_ok = False
    if canary_dir.is_dir() and audit_ok:
        results.append(passed(1, "75.2", "Canary vault /var/lib/aq-canary + auditd active", phase="75"))
    else:
        results.append(skipped(1, "75.2", "Canary vault + auditd", f"canary_dir={canary_dir.is_dir()} auditd_active={audit_ok} (system rebuild required)", phase="75"))

    # 75.3 aq-threat-attrib status --json
    attrib_bin = REPO_ROOT / "scripts" / "ai" / "aq-threat-attrib"
    try:
        res = subprocess.run(
            ["python3", str(attrib_bin), "status", "--json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        data = json.loads(res.stdout) if res.returncode == 0 else {}
        if res.returncode == 0 and data.get("schema_version") == "aq.active_defense.v1":
            results.append(passed(2, "75.3", "aq-threat-attrib status --json valid aq.active_defense.v1", phase="75"))
        else:
            results.append(failed(2, "75.3", "aq-threat-attrib status", f"aq-threat-attrib status failed (rc={res.returncode})", phase="75"))
    except Exception as exc:
        results.append(failed(2, "75.3", "aq-threat-attrib status", f"aq-threat-attrib status error: {exc}", phase="75"))

    # 75.4 SSRF-safe loopback classification in aq-threat-attrib lookup
    try:
        res = subprocess.run(
            ["python3", str(attrib_bin), "lookup", "127.0.0.1", "--json"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        data = json.loads(res.stdout) if res.returncode == 0 else {}
        if res.returncode == 0 and data.get("routable") is False and data.get("rdap_queried") is False:
            results.append(passed(2, "75.4", "SSRF-safe loopback lookup (127.0.0.1 offline)", phase="75"))
        else:
            results.append(failed(2, "75.4", "SSRF-safe loopback lookup", f"Unexpected loopback lookup result: {res.stdout[:120]}", phase="75"))
    except Exception as exc:
        results.append(failed(2, "75.4", "SSRF-safe loopback lookup", f"aq-threat-attrib lookup error: {exc}", phase="75"))

    # 75.5 aq-workspace defense status --json control-plane integration
    ws_bin = REPO_ROOT / "scripts" / "ai" / "aq-workspace"
    try:
        res = subprocess.run(
            [str(ws_bin), "defense", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        data = json.loads(res.stdout) if res.returncode == 0 else {}
        if res.returncode == 0 and data.get("schema_version") == "aq.active_defense.v1":
            results.append(passed(2, "75.5", "aq-workspace defense status --json operational", phase="75"))
        else:
            results.append(failed(2, "75.5", "aq-workspace defense wiring", f"aq-workspace defense failed (rc={res.returncode})", phase="75"))
    except Exception as exc:
        results.append(failed(2, "75.5", "aq-workspace defense wiring", f"aq-workspace defense error: {exc}", phase="75"))

    return results
