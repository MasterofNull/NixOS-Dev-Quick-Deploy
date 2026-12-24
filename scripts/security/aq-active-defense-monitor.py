#!/usr/bin/env python3
"""aq-active-defense-monitor — Automated honeypot, honey-token & CrowdSec watcher.

Polls live active-defense sensors:
  1. endlessh-go SSH tarpit Prometheus metrics (loopback :9228/metrics)
  2. Kernel auditd canary vault trips (-k aq_canary_trip on /var/lib/aq-canary)
  3. CrowdSec active decisions (cscli decisions list -o json)

Persists state to /var/lib/aq-active-defense/state.json, publishes a world-readable
dashboard snapshot at /var/lib/aq-active-defense/status.json, and AUTOMATICALLY
pushes alerts into the Attention Queue (aq-alerts) whenever new tarpit traps,
canary vault trips, or CrowdSec bans occur.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(os.environ.get("AQ_REPO_ROOT") or Path(__file__).resolve().parents[2])
STATE_DIR = Path(os.environ.get("AQ_ACTIVE_DEFENSE_STATE_DIR", "/var/lib/aq-active-defense"))
STATE_FILE = STATE_DIR / "state.json"
STATUS_FILE = STATE_DIR / "status.json"
METRICS_URL = os.environ.get("AQ_TARPIT_METRICS_URL", "http://127.0.0.1:9228/metrics")
CANARY_DIR = Path(os.environ.get("AQ_CANARY_DIR", "/var/lib/aq-canary"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _scrape_tarpit() -> dict[str, Any]:
    out: dict[str, Any] = {
        "reachable": False,
        "metrics_url": METRICS_URL,
        "open_clients": 0,
        "total_connections": 0,
        "trapped_seconds_total": 0.0,
    }
    try:
        p = urllib.parse.urlparse(METRICS_URL)
        host = (p.hostname or "").strip().lower()
        if p.scheme != "http" or host not in ("127.0.0.1", "localhost", "::1"):
            return out
        conn = http.client.HTTPConnection(host, p.port or 9228, timeout=2.0)
        try:
            conn.request("GET", p.path or "/metrics")
            resp = conn.getresponse()
            body = resp.read(65536).decode("utf-8", errors="replace")
            if resp.status != 200:
                return out
            out["reachable"] = True
            opens = 0.0
            closed = 0.0
            trapped = 0.0
            for ln in body.splitlines():
                if not ln or ln.startswith("#"):
                    continue
                parts = ln.split()
                if len(parts) < 2:
                    continue
                k, v = parts[0], parts[1]
                try:
                    val = float(v)
                except ValueError:
                    continue
                if k.startswith("endlessh_client_open_count_total"):
                    opens += val
                elif k.startswith("endlessh_client_closed_count_total"):
                    closed += val
                elif k.startswith("endlessh_trapped_time_seconds_total"):
                    trapped += val
            out["total_connections"] = int(opens)
            out["open_clients"] = max(0, int(opens - closed))
            out["trapped_seconds_total"] = round(trapped, 2)
        finally:
            conn.close()
    except Exception:
        pass
    return out


def _read_canary_trips() -> dict[str, Any]:
    audit_active = False
    try:
        r = subprocess.run(["systemctl", "is-active", "auditd.service"], capture_output=True, text=True, timeout=3, check=False)
        audit_active = r.stdout.strip() == "active"
    except Exception:
        pass

    decoys: list[str] = []
    vault_present = CANARY_DIR.is_dir()
    if vault_present:
        try:
            decoys = sorted(p.name for p in CANARY_DIR.iterdir() if p.is_file())
        except PermissionError:
            decoys = ["<root-only-0750>"]

    trips = 0
    latest: dict[str, str] | None = None
    try:
        r = subprocess.run(["ausearch", "-k", "aq_canary_trip", "--raw"], capture_output=True, text=True, timeout=5, check=False)
        if r.returncode == 0 and r.stdout.strip():
            # Count distinct audit event IDs (msg=audit(ts:serial))
            event_ids: list[str] = []
            last_line = ""
            for ln in r.stdout.splitlines():
                m = re.search(r"msg=audit\(([^)]+)\)", ln)
                if m:
                    eid = m.group(1)
                    if not event_ids or event_ids[-1] != eid:
                        event_ids.append(eid)
                    last_line = ln
            trips = len(event_ids)
            if last_line:
                uid_m = re.search(r"\buid=(\S+)", last_line)
                comm_m = re.search(r'\bcomm="([^"]+)"', last_line)
                exe_m = re.search(r'\bexe="([^"]+)"', last_line)
                latest = {
                    "event_id": event_ids[-1] if event_ids else "",
                    "uid": uid_m.group(1) if uid_m else "unknown",
                    "comm": comm_m.group(1) if comm_m else "unknown",
                    "exe": exe_m.group(1) if exe_m else "",
                }
    except Exception:
        pass

    return {
        "canary_dir": str(CANARY_DIR),
        "vault_present": vault_present,
        "decoy_count": len(decoys),
        "decoys": decoys,
        "auditd_active": audit_active,
        "trips_total": trips,
        "latest_trip": latest,
    }


def _read_crowdsec() -> dict[str, Any]:
    active = False
    decisions: list[dict[str, Any]] = []
    try:
        r = subprocess.run(["systemctl", "is-active", "crowdsec.service"], capture_output=True, text=True, timeout=3, check=False)
        active = r.stdout.strip() == "active"
    except Exception:
        pass
    if active:
        try:
            r = subprocess.run(["cscli", "decisions", "list", "-o", "json"], capture_output=True, text=True, timeout=5, check=False)
            if r.returncode == 0 and r.stdout.strip():
                parsed = json.loads(r.stdout)
                if isinstance(parsed, list):
                    decisions = parsed
        except Exception:
            pass
    return {
        "crowdsec_active": active,
        "active_bans": len(decisions),
        "decisions": decisions[:10],
    }


def _push_alert(title: str, detail: str, severity: str, dedup_key: str, payload: dict[str, Any]) -> str | None:
    try:
        lib_dir = os.environ.get("AQ_LIB_DIR", "").strip()
        if not lib_dir:
            lib_dir = str(Path(__file__).resolve().parents[1] / "ai" / "lib")
        if lib_dir not in sys.path:
            sys.path.insert(0, lib_dir)
        import attention_queue as aq  # type: ignore
        return aq.push(
            source="ai-active-defense-monitor",
            severity=severity,
            autonomy_boundary="human_gate",
            title=title[:80],
            detail=detail,
            proposed_action="Review intrusion telemetry on the Dashboard Security panel and inspect auditd/tarpit logs.",
            payload=payload,
            dedup_key=dedup_key,
            why="Automated active-defense sensor detected honeypot, canary, or CrowdSec activity",
            next_step="Open http://127.0.0.1:8889 (Security -> Active Defense) or run: sudo ausearch -k aq_canary_trip -ts recent",
            command="python3 scripts/ai/aq-threat-attrib status --json",
        )
    except Exception as exc:
        print(f"[active-defense-monitor] alert push error: {exc}", file=sys.stderr)
        return None


def run_once(write_files: bool = True) -> dict[str, Any]:
    prev: dict[str, Any] = {}
    if STATE_FILE.exists():
        try:
            prev = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            prev = {}

    tarpit = _scrape_tarpit()
    canary = _read_canary_trips()
    crowdsec = _read_crowdsec()
    now = _now_iso()

    events: list[dict[str, Any]] = list(prev.get("recent_events") or [])
    alerts_emitted: list[str] = []

    if "tarpit_connections" in prev and tarpit["total_connections"] > int(prev["tarpit_connections"]):
        delta = tarpit["total_connections"] - int(prev["tarpit_connections"])
        ev = {
            "ts": now,
            "kind": "ssh_tarpit_trap",
            "severity": "high",
            "summary": f"SSH Tarpit trapped +{delta} hostile connection(s) (total={tarpit['total_connections']}, trapped={tarpit['trapped_seconds_total']}s)",
            "defense_action": "Stalled attacker in infinite slow-drip SSH banner loop (endlessh-go :2222)",
        }
        events.insert(0, ev)
        # Q-09: Stable dedup_key coalesces repeat tarpit probes into one updated alert
        # instead of stacking duplicate alerts in aq-alerts on every loopback oracle check.
        aid = _push_alert(
            title=f"SSH Tarpit trapped +{delta} connection(s) (total {tarpit['total_connections']})",
            detail=f"{ev['summary']}. Defensive action: {ev['defense_action']}.",
            severity="high",
            dedup_key="active-defense-tarpit-activity",
            payload={"tarpit": tarpit},
        )
        if aid:
            alerts_emitted.append(aid)

    if "canary_trips" in prev and canary["trips_total"] > int(prev["canary_trips"]):
        delta = canary["trips_total"] - int(prev["canary_trips"])
        lt = canary.get("latest_trip") or {}
        ev = {
            "ts": now,
            "kind": "canary_vault_trip",
            "severity": "critical",
            "summary": f"Canary Vault tripped +{delta} time(s) (total={canary['trips_total']}, uid={lt.get('uid', '?')}, comm={lt.get('comm', '?')})",
            "defense_action": "Blocked access via kernel DAC (0750 root:root) and logged immutable kernel auditd event (-k aq_canary_trip)",
        }
        events.insert(0, ev)
        aid = _push_alert(
            title=f"CANARY TRIP: Honey-token accessed (+{delta}, total {canary['trips_total']})",
            detail=f"{ev['summary']}. Defensive action: {ev['defense_action']}.",
            severity="high",
            dedup_key="active-defense-canary-trip",
            payload={"canary": canary},
        )
        if aid:
            alerts_emitted.append(aid)

    if "crowdsec_bans" in prev and crowdsec["active_bans"] > int(prev["crowdsec_bans"]):
        delta = crowdsec["active_bans"] - int(prev["crowdsec_bans"])
        ev = {
            "ts": now,
            "kind": "crowdsec_ban",
            "severity": "high",
            "summary": f"CrowdSec issued +{delta} new IP ban(s) (active={crowdsec['active_bans']})",
            "defense_action": "Enforced automated IP block via CrowdSec nftables bouncer",
        }
        events.insert(0, ev)
        aid = _push_alert(
            title=f"CrowdSec blocked +{delta} hostile IP(s) (active {crowdsec['active_bans']})",
            detail=f"{ev['summary']}. Defensive action: {ev['defense_action']}.",
            severity="high",
            dedup_key="active-defense-crowdsec-ban",
            payload={"crowdsec": crowdsec},
        )
        if aid:
            alerts_emitted.append(aid)

    events = events[:25]

    snapshot = {
        "schema_version": "aq.active_defense.v2",
        "timestamp": now,
        "ssh_tarpit": tarpit,
        "canary_vault": canary,
        "crowdsec": crowdsec,
        "recent_events": events,
        "alerts_emitted_last_run": alerts_emitted,
    }

    # Emit live active-defense telemetry onto the local ai-nats event spine
    try:
        lib_dir = os.environ.get("AQ_LIB_DIR", "").strip()
        if not lib_dir:
            lib_dir = str(Path(__file__).resolve().parents[1] / "ai" / "lib")
        if lib_dir not in sys.path:
            sys.path.insert(0, lib_dir)
        import nats_events  # type: ignore
        nats_events.publish(
            "ouros.defense.sweep",
            {
                "tarpit_connections": tarpit["total_connections"],
                "canary_trips": canary["trips_total"],
                "crowdsec_bans": crowdsec["active_bans"],
                "alerts_emitted": len(alerts_emitted),
            },
        )
    except Exception:
        pass

    if write_files:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        new_state = {
            "updated_at": now,
            "tarpit_connections": tarpit["total_connections"],
            "canary_trips": canary["trips_total"],
            "crowdsec_bans": crowdsec["active_bans"],
            "recent_events": events,
        }
        STATE_FILE.write_text(json.dumps(new_state, indent=2) + "\n", encoding="utf-8")
        STATUS_FILE.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(STATUS_FILE, 0o644)
        except OSError:
            pass

    return snapshot


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="Read sensors without writing state/status files")
    args = ap.parse_args()
    snap = run_once(write_files=not args.dry_run)
    print(json.dumps(snap, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
