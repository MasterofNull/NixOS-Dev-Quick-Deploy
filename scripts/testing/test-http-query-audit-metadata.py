#!/usr/bin/env python3
"""Static regression checks for HTTP query audit metadata propagation."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
HTTP_SERVER = ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator" / "http_server_impl.py"


def coordinator_sources() -> list[Path]:
    root = Path(__file__).resolve().parents[2] / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
    return [root / "http_server_impl.py"] + [
        path
        for directory in ("extensions", "workflow", "routes")
        for path in sorted((root / directory).glob("*.py"))
    ]


def coordinator_source() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in coordinator_sources())


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> int:
    text = coordinator_source()

    assert_true(
        '"generate_response": generate_response' in text,
        "query audit metadata should propagate generate_response into tool-audit rows",
    )
    assert_true(
        '"backend": "unknown"' in text,
        "query audit metadata should seed a backend field before route_search runs",
    )
    assert_true(
        'audit_metadata["backend"] = "local" if prefer_local else "remote"' in text,
        "query error path should classify failed requests with a bounded backend label",
    )
    assert_true(
        'request["audit_metadata"]["prompt_cache_cached_tokens"] = cached_tokens' in text,
        "query audit metadata should propagate prompt-cache sample counts into tool-audit rows",
    )
    assert_true(
        'request["audit_metadata"]["task_complexity_tokens"] = task_complexity_tokens' in text,
        "query audit metadata should propagate task complexity token estimates into tool-audit rows",
    )
    assert_true(
        'request["audit_metadata"]["task_complexity_local_suitable"] = bool(' in text,
        "query audit metadata should propagate local suitability into tool-audit rows",
    )
    assert_true(
        'request["audit_metadata"]["task_complexity_remote_required"] = bool(' in text,
        "query audit metadata should propagate remote-required flags into tool-audit rows",
    )
    assert_true(
        'request["audit_metadata"]["strategy_tag"] = str(result.get("route", "unknown"))' in text,
        "query audit metadata should propagate strategy_tag into tool-audit rows",
    )
    assert_true(
        'request["audit_metadata"]["local_inference_lane"] = local_inference_lane' in text,
        "query audit metadata should propagate the selected local inference lane into tool-audit rows",
    )
    assert_true(
        'request["audit_metadata"]["local_inference_lane_reason"] = local_inference_lane_reason' in text,
        "query audit metadata should propagate the local inference lane reason into tool-audit rows",
    )

    print("PASS: HTTP query audit metadata propagation is covered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
