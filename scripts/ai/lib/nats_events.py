"""Lightweight zero-dependency NATS publisher for Ouros live event spine.

Uses the native NATS TCP wire protocol (`CONNECT` + `PUB` + `PING`) over loopback
so any Python script or daemon in the Ouros stack can emit CloudEvents 1.0
telemetry events onto `ai-nats` without requiring external pip packages or
blocking callers.
"""
from __future__ import annotations

import json
import os
import socket
import uuid
from datetime import UTC, datetime
from typing import Any


def _nats_target() -> tuple[str, int]:
    host = os.environ.get("OUROS_NATS_HOST", "127.0.0.1").strip() or "127.0.0.1"
    if host not in ("127.0.0.1", "localhost", "::1"):
        host = "127.0.0.1"
    try:
        port = int(os.environ.get("OUROS_NATS_PORT", "4222"))
    except ValueError:
        port = 4222
    return host, port


def build_cloudevent(
    subject: str,
    payload: dict[str, Any],
    source: str = "ouros",
) -> dict[str, Any]:
    """Build a CloudEvents 1.0 JSON envelope for the given subject and payload."""
    subj = str(subject or "").strip()
    src = str(source or "ouros").strip() or "ouros"
    return {
        "specversion": "1.0",
        "id": str(uuid.uuid4()),
        "source": src,
        "type": subj,
        "time": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "datacontenttype": "application/json",
        "data": payload,
    }


_SEVERITY_MAP = {
    "critical": "critical",
    "crit": "critical",
    "emerg": "critical",
    "alert": "critical",
    "high": "high",
    "error": "high",
    "err": "high",
    "medium": "medium",
    "warning": "medium",
    "warn": "medium",
    "low": "low",
    "info": "info",
}


def alert_subject(severity: str) -> str:
    """Return canonical NATS alert subject `ouros.events.alert.<severity>`."""
    norm = _SEVERITY_MAP.get(str(severity or "").strip().lower(), "medium")
    return f"ouros.events.alert.{norm}"


def publish_alert_event(
    severity: str,
    action: str,
    payload: dict[str, Any],
    source: str = "health-spider",
    timeout: float = 0.25,
) -> bool:
    """Publish a CloudEvents 1.0 alert lifecycle event (`raised` / `resolved`). Fail-open."""
    subj = alert_subject(severity)
    norm_sev = subj.rsplit(".", 1)[-1]
    event_payload = {
        "action": str(action or "raised").strip().lower(),
        "severity": norm_sev,
        **payload,
    }
    return publish(subj, event_payload, source=source, timeout=timeout)


def publish(
    subject: str,
    payload: dict[str, Any],
    source: str = "ouros",
    timeout: float = 0.25,
) -> bool:
    """Publish a CloudEvents 1.0 JSON event to the local `ai-nats` bus. Fail-open."""
    subj = str(subject or "").strip()
    if not subj or any(ch.isspace() for ch in subj):
        return False

    try:
        envelope = build_cloudevent(subj, payload, source=source)
        body = json.dumps(envelope, separators=(",", ":"), default=str).encode("utf-8")
        host, port = _nats_target()
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            # Drain initial INFO banner from nats-server
            sock.recv(2048)
            wire = (
                b'CONNECT {"verbose":false,"pedantic":false,"lang":"python","version":"1.0"}\r\n'
                + f"PUB {subj} {len(body)}\r\n".encode("ascii")
                + body
                + b"\r\nPING\r\n"
            )
            sock.sendall(wire)
            resp = sock.recv(256)
            return b"PONG" in resp
    except Exception:
        return False
