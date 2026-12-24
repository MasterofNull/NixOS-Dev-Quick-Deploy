#!/usr/bin/env python3
"""Unit tests for scripts/ai/aq-threat-attrib (Wave 17 active defense telemetry)."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "ai" / "aq-threat-attrib"


def _load_module():
    loader = importlib.machinery.SourceFileLoader("aq_threat_attrib", str(SCRIPT_PATH))
    spec = importlib.util.spec_from_loader("aq_threat_attrib", loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_parse_tarpit_metrics_all_closed_with_spaced_labels() -> None:
    mod = _load_module()
    sample = """
# HELP endlessh_client_closed_count_total Total number of clients that stopped connecting to this host.
# TYPE endlessh_client_closed_count_total counter
endlessh_client_closed_count_total{local_port="2222"} 13
# HELP endlessh_client_open_count Number of connections of clients.
# TYPE endlessh_client_open_count counter
endlessh_client_open_count{country="Geohash off",geohash="s000",ip="127.0.0.1",local_port="2222",location="Geohash off"} 13
# HELP endlessh_client_open_count_total Total number of clients that tried to connect to this host.
# TYPE endlessh_client_open_count_total counter
endlessh_client_open_count_total{local_port="2222"} 13
# HELP endlessh_trapped_time_seconds_total Total seconds clients spent on endlessh.
# TYPE endlessh_trapped_time_seconds_total counter
endlessh_trapped_time_seconds_total{local_port="2222"} 260.8620000000001
"""
    parsed = mod._parse_tarpit_metrics(sample)
    assert parsed["open_clients"] == 0, f"expected 0 open_clients, got {parsed}"
    assert parsed["total_connections"] == 13
    assert parsed["closed_connections"] == 13
    assert parsed["trapped_seconds_total"] == 260.86


def test_parse_tarpit_metrics_active_clients() -> None:
    mod = _load_module()
    sample = """
endlessh_client_open_count_total{local_port="2222"} 17
endlessh_client_closed_count_total{local_port="2222"} 12
endlessh_trapped_time_seconds_total{local_port="2222"} 42.5
"""
    parsed = mod._parse_tarpit_metrics(sample)
    assert parsed["open_clients"] == 5
    assert parsed["total_connections"] == 17
    assert parsed["closed_connections"] == 12
    assert parsed["trapped_seconds_total"] == 42.5


def test_validate_loopback_url() -> None:
    mod = _load_module()
    assert mod._validate_loopback_url("http://127.0.0.1:9228/metrics") == "http://127.0.0.1:9228/metrics"
    assert mod._validate_loopback_url("http://localhost:9228/metrics") == "http://localhost:9228/metrics"
    try:
        mod._validate_loopback_url("http://169.254.169.254/latest/meta-data/")
        raise AssertionError("expected ValueError for non-loopback URL")
    except ValueError:
        pass


def test_extract_role_emails_and_markdown_sanitize() -> None:
    mod = _load_module()
    rdap = {
        "entities": [
            {
                "roles": ["abuse"],
                "vcardArray": ["vcard", [["email", {}, "text", "abuse@example.net"]]],
            },
            {
                "roles": ["technical"],
                "vcardArray": ["vcard", [["email", {}, "text", "noc@example.net"]]],
            },
        ]
    }
    abuse, other = mod._extract_role_emails(rdap)
    assert abuse == ["abuse@example.net"]
    assert other == ["noc@example.net"]
    assert mod._sanitize_markdown_inline("NET-1\n## Injected `[x]`") == "NET-1 ## Injected x"
    assert mod._sanitize_markdown_inline(None) == "unknown"


def test_canary_status_reports_decoys_and_trip_fields() -> None:
    mod = _load_module()
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "aws_prod_credentials.decoy").write_text("decoy", encoding="utf-8")
        status = mod._canary_status(d)
        assert status["vault_present"] is True
        assert status["decoy_count"] == 1
        assert status["decoys"] == ["aws_prod_credentials.decoy"]
        assert "canary_trips" in status
        assert "canary_audit_readable" in status


def main() -> int:
    test_parse_tarpit_metrics_all_closed_with_spaced_labels()
    test_parse_tarpit_metrics_active_clients()
    test_validate_loopback_url()
    test_extract_role_emails_and_markdown_sanitize()
    test_canary_status_reports_decoys_and_trip_fields()
    print("PASS: aq-threat-attrib unit tests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
