"""Phase 75 checks — Active Defense & Cyber Deception (SSH tarpit, canary vault, passive RDAP attribution).

75.1  ai-ssh-tarpit.service active + Prometheus metrics reachable on configured loopback endpoint
75.2  Honey-token canary vault populated + auditd.service active (and rule present when readable)
75.3  aq-threat-attrib status --json returns valid aq.active_defense.v1 schema
75.4  SSRF boundaries: loopback IP offline classification + non-loopback metrics URL rejected
75.5  aq-workspace defense status --json succeeds through unified control plane
"""
from __future__ import annotations

import http.client
import json
import os
import stat
import subprocess
import urllib.parse
from pathlib import Path

from ..core.context import RunContext
from ..core.result import CheckResult, failed, passed, skipped

REPO_ROOT = Path(__file__).resolve().parents[4]


def run(ctx: RunContext) -> list[CheckResult]:
    results: list[CheckResult] = []
    metrics_url = os.environ.get("AQ_TARPIT_METRICS_URL", "http://127.0.0.1:9228/metrics")
    canary_dir = Path(os.environ.get("AQ_CANARY_DIR", "/var/lib/aq-canary"))

    # 75.1 SSH tarpit systemd unit + Prometheus metrics on loopback
    active = False
    try:
        st = subprocess.run(
            ["systemctl", "is-active", "ai-ssh-tarpit.service"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        active = st.stdout.strip() == "active"
    except Exception:
        active = False

    if active:
        try:
            parsed = urllib.parse.urlparse(metrics_url)
            host = (parsed.hostname or "").strip().lower()
            if parsed.scheme != "http" or host not in ("127.0.0.1", "localhost", "::1"):
                raise ValueError(f"non-loopback metrics URL: {metrics_url}")
            conn = http.client.HTTPConnection(host, parsed.port or 9228, timeout=2.0)
            try:
                conn.request("GET", parsed.path or "/metrics")
                resp = conn.getresponse()
                body = resp.read(65536).decode("utf-8", errors="replace")
                content_type = resp.getheader("Content-Type") or ""
                # endlessh-go emits HTTP 200 text/plain with empty body until first client connects
                metrics_ok = resp.status == 200 and (
                    "endlessh" in body or (not body.strip() and "text/plain" in content_type)
                )
            finally:
                conn.close()
            if metrics_ok:
                results.append(passed(1, "75.1", f"SSH tarpit active + metrics reachable at {metrics_url}", phase="75"))
            else:
                results.append(failed(1, "75.1", "SSH tarpit active + metrics", f"ai-ssh-tarpit active but metrics probe failed at {metrics_url}", phase="75"))
        except Exception as exc:
            results.append(failed(1, "75.1", "SSH tarpit active + metrics", f"ai-ssh-tarpit active but scrape failed ({type(exc).__name__})", phase="75"))
    else:
        results.append(skipped(1, "75.1", "SSH tarpit active + metrics", "ai-ssh-tarpit.service not yet active (system rebuild required)", phase="75"))

    # 75.2 Honey-token canary vault populated + auditd watch active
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
        known_decoys = (
            "aws_prod_credentials.decoy",
            "env_production.decoy",
            "stripe_live_key.decoy",
        )
        try:
            # Stat declared decoys instead of iterdir() to avoid self-tripping aq_canary_trip.
            # Use .stat() directly because Path.is_file() swallows PermissionError.
            decoys: list[str] = []
            for name in known_decoys:
                try:
                    st = (canary_dir / name).stat()
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(st.st_mode):
                    decoys.append(name)
        except PermissionError:
            results.append(skipped(1, "75.2", "Canary vault + auditd", f"auditd active and {canary_dir} exists, but unprivileged runner cannot stat decoys", phase="75"))
        else:
            if decoys:
                results.append(passed(1, "75.2", f"Canary vault {canary_dir} ({len(decoys)} decoys) + auditd active", phase="75"))
            else:
                results.append(failed(1, "75.2", "Canary vault + auditd", f"{canary_dir} exists but contains 0 known decoy files", phase="75"))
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

    # 75.4 SSRF boundaries: loopback lookup offline + non-loopback metrics URL rejected
    try:
        r_loop = subprocess.run(
            ["python3", str(attrib_bin), "lookup", "127.0.0.1", "--json"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        d_loop = json.loads(r_loop.stdout) if r_loop.returncode == 0 else {}
        r_ssrf = subprocess.run(
            ["python3", str(attrib_bin), "--metrics-url", "http://169.254.169.254/latest/meta-data/", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if (
            r_loop.returncode == 0
            and d_loop.get("routable") is False
            and d_loop.get("rdap_queried") is False
            and r_ssrf.returncode == 2
        ):
            results.append(passed(2, "75.4", "SSRF boundaries enforced (loopback offline + non-loopback metrics rejected)", phase="75"))
        else:
            results.append(failed(2, "75.4", "SSRF boundaries", f"loop_rc={r_loop.returncode} ssrf_rc={r_ssrf.returncode}", phase="75"))
    except Exception as exc:
        results.append(failed(2, "75.4", "SSRF boundaries", f"aq-threat-attrib SSRF check error: {exc}", phase="75"))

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
