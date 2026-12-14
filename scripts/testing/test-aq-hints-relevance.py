#!/usr/bin/env python3
"""Regression tests for aq-hints advisor import warning and NixOS/service hint relevance."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AQ_HINTS = ROOT / "scripts" / "ai" / "aq-hints"
HYBRID_DIR = ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
MCP_ROOT = ROOT / "ai-stack" / "mcp-servers"

os.environ.setdefault("AI_STRICT_ENV", "false")
# Hermetic: no live telemetry, feedback DB, hint-audit window, parity DB or bandit exploration may change rankings.
_HERMETIC_DIR = tempfile.mkdtemp(prefix="aq-hints-hermetic-")
for _k, _v in {
    "AI_HINT_FEEDBACK_DB_ENABLED": "false",
    "AI_HINT_BANDIT_ENABLED": "false",
    "HINT_AUDIT_LOG_PATH": f"{_HERMETIC_DIR}/hint-audit.jsonl",
    "HINT_FEEDBACK_LOG_PATH": f"{_HERMETIC_DIR}/hint-feedback.jsonl",
    "REPO_PARITY_DB_PATH": f"{_HERMETIC_DIR}/repo-parity-db.json",
    "TOOL_AUDIT_LOG_PATH": f"{_HERMETIC_DIR}/tool-audit.jsonl",
    "AQ_REPORT_LATEST_JSON": f"{_HERMETIC_DIR}/latest-aq-report.json",
}.items():
    os.environ[_k] = _v
for _p in (MCP_ROOT, HYBRID_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from hints_engine import HintsEngine  # noqa: E402


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _is_nixos_service_hint(hint: dict[str, object]) -> bool:
    raw_tags = hint.get("tags")
    tag_text = " ".join(str(t) for t in raw_tags) if isinstance(raw_tags, list) else ""
    haystack = " ".join(
        [
            str(hint.get("id", "")),
            str(hint.get("title", "")),
            str(hint.get("snippet", "")),
            tag_text,
        ]
    ).lower()
    return any(tok in haystack for tok in ("nixos", "systemd", "service", "mkhardenedservice", "mkif"))


def test_cli_no_advisor_warning_and_relevant_ranking() -> None:
    query = "how do I configure NixOS services"
    env = dict(os.environ)
    env.pop("AI_STRICT_ENV", None)
    env.pop("MCP_SERVER_MODE", None)
    env.pop("QDRANT_URL", None)

    text_proc = subprocess.run(
        [sys.executable, str(AQ_HINTS), query],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_true(text_proc.returncode == 0, f"aq-hints text failed: {text_proc.stderr}")
    combined_text = f"{text_proc.stdout}\n{text_proc.stderr}"
    assert_true(
        "advisor_detector" not in combined_text,
        f"unexpected advisor_detector warning in aq-hints output:\n{combined_text}",
    )

    json_proc = subprocess.run(
        [sys.executable, str(AQ_HINTS), query, "--format=json"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_true(json_proc.returncode == 0, f"aq-hints json failed: {json_proc.stderr}")
    assert_true(
        "advisor_detector" not in f"{json_proc.stdout}\n{json_proc.stderr}",
        f"unexpected advisor_detector warning in aq-hints json output:\n{json_proc.stderr}",
    )

    payload = json.loads(json_proc.stdout)
    hints = payload.get("hints", [])
    assert_true(isinstance(hints, list) and len(hints) >= 1, f"expected hints, got: {payload}")
    assert_true(
        _is_nixos_service_hint(hints[0]),
        f"expected top hint to be NixOS/service relevant, got: {hints[0]}",
    )
    hint_ids = [str(h.get("id", "")) for h in hints]
    assert_true(
        "prompt_coaching_continue_rescue" not in hint_ids,
        f"unrelated Continue/editor coaching should not fire on NixOS service query: {hint_ids}",
    )
    tool_suggestions = payload.get("tool_suggestions", [])
    assert_true(
        isinstance(tool_suggestions, list) and len(tool_suggestions) >= 1,
        f"expected non-empty tool_suggestions in aq-hints json output, got: {payload}",
    )


def test_hermetic_engine_relevance_over_unrelated_errors_and_gaps() -> None:
    with tempfile.TemporaryDirectory(prefix="aq-hints-relevance-") as tmp:
        tmpdir = Path(tmp)
        audit_log = tmpdir / "tool-audit.jsonl"
        audit_log.write_text(
            "\n".join(
                json.dumps({"tool_name": "recall_agent_memory", "outcome": "error", "error_message": "timeout"})
                for _ in range(3)
            )
            + "\n",
            encoding="utf-8",
        )
        gaps_log = tmpdir / "query-gaps.jsonl"
        gaps_log.write_text(
            "\n".join(
                [
                    json.dumps({"query_text": "KV cache compression"}),
                    json.dumps({"query_text": "MCP transport negotiation"}),
                    json.dumps({"query_text": "Nix flake evaluation"}),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        empty_feedback = tmpdir / "hint-feedback.jsonl"
        empty_feedback.write_text("", encoding="utf-8")

        report_json = tmpdir / "latest-aq-report.json"
        report_json.write_text("{}", encoding="utf-8")
        engine = HintsEngine(
            gaps_jsonl_path=gaps_log,
            audit_log_path=audit_log,
            hint_feedback_path=empty_feedback,
            report_json_path=report_json,
        )
        assert_true(
            engine._registry_path.exists(),
            f"default registry path should exist: {engine._registry_path}",
        )

        ranked = engine.rank("how do I configure NixOS services", max_hints=4, agent_type="human")
        assert_true(len(ranked) >= 1, "expected at least one ranked hint")
        ranked_ids = [h.id for h in ranked]
        assert_true(
            ranked_ids[0] == "systemd_hardening"
            or _is_nixos_service_hint(
                {"id": ranked[0].id, "title": ranked[0].title, "snippet": ranked[0].snippet, "tags": ranked[0].tags}
            ),
            f"expected NixOS/service hint ranked first, got: {ranked_ids}",
        )
        assert_true(
            "gap_kv_cache_compression" not in ranked_ids,
            f"unrelated KV cache compression gap should not match single-char token 'i': {ranked_ids}",
        )
        assert_true(
            "prompt_coaching_continue_rescue" not in ranked_ids,
            f"Continue/editor coaching should not match 'configure': {ranked_ids}",
        )
        if "runtime_tool_error_recall_agent_memory" in ranked_ids:
            assert_true(
                ranked_ids.index("runtime_tool_error_recall_agent_memory") > 0,
                f"unrelated runtime tool error must not outrank NixOS/service hint: {ranked_ids}",
            )

        mcp_ranked_ids = [h.id for h in engine.rank("MCP", max_hints=6, agent_type="human")]
        assert_true(
            "gap_mcp_transport_negotiation" in mcp_ranked_ids,
            f"short technical query 'MCP' should match MCP gap: {mcp_ranked_ids}",
        )

        nix_ranked_ids = [h.id for h in engine.rank("Nix", max_hints=6, agent_type="human")]
        assert_true(
            "gap_nix_flake_evaluation" in nix_ranked_ids,
            f"short technical query 'Nix' should match Nix gap: {nix_ranked_ids}",
        )


def test_llm_router_cli_import_silent_under_strict_env() -> None:
    env = dict(os.environ)
    env["AI_STRICT_ENV"] = "true"
    env.pop("MCP_SERVER_MODE", None)
    env.pop("QDRANT_URL", None)

    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys; sys.path.insert(0, {str(HYBRID_DIR)!r}); import knowledge.llm_router",
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_true(proc.returncode == 0, f"llm_router CLI import failed: {proc.stderr}")
    assert_true(
        "advisor_detector" not in f"{proc.stdout}\n{proc.stderr}",
        f"unexpected advisor_detector warning on CLI import:\n{proc.stdout}\n{proc.stderr}",
    )


def test_llm_router_server_mode_raises_under_strict_env() -> None:
    env = dict(os.environ)
    env["MCP_SERVER_MODE"] = "http"
    env["AI_STRICT_ENV"] = "true"
    env.pop("QDRANT_URL", None)

    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys; sys.path.insert(0, {str(HYBRID_DIR)!r}); import knowledge.llm_router",
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_true(
        proc.returncode != 0,
        f"expected llm_router import to fail in strict HTTP server mode, got exit 0:\n{proc.stdout}\n{proc.stderr}",
    )
    assert_true(
        "RuntimeError" in proc.stderr,
        f"expected RuntimeError in stderr for strict HTTP server mode, got:\n{proc.stderr}",
    )


def test_bidirectional_singular_plural_gap_matching() -> None:
    with tempfile.TemporaryDirectory(prefix="aq-hints-gap-stems-") as tmp:
        tmpdir = Path(tmp)
        audit_log = tmpdir / "tool-audit.jsonl"
        audit_log.write_text("", encoding="utf-8")
        empty_feedback = tmpdir / "hint-feedback.jsonl"
        empty_feedback.write_text("", encoding="utf-8")
        gaps_log = tmpdir / "query-gaps.jsonl"
        gaps_log.write_text(
            "\n".join(
                [
                    json.dumps({"query_text": "restarting systemd services after deployment"}),
                    json.dumps({"query_text": "restarting systemd service"}),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        report_json = tmpdir / "latest-aq-report.json"
        report_json.write_text("{}", encoding="utf-8")
        engine = HintsEngine(
            gaps_jsonl_path=gaps_log,
            audit_log_path=audit_log,
            hint_feedback_path=empty_feedback,
            report_json_path=report_json,
        )

        singular_ids = [h.id for h in engine.rank("service", max_hints=20, agent_type="human")]
        assert_true(
            "gap_restarting_systemd_services_after_deploy" in singular_ids,
            f"singular query 'service' should match plural gap: {singular_ids}",
        )

        plural_ids = [h.id for h in engine.rank("services", max_hints=20, agent_type="human")]
        assert_true(
            "gap_restarting_systemd_service" in plural_ids,
            f"plural query 'services' should match singular gap: {plural_ids}",
        )


def test_max_hints_1_prefers_matching_workflow_rule_over_unrelated_tool_error() -> None:
    with tempfile.TemporaryDirectory(prefix="aq-hints-max1-diversity-") as tmp:
        tmpdir = Path(tmp)
        audit_log = tmpdir / "tool-audit.jsonl"
        audit_log.write_text(
            "\n".join(
                json.dumps(
                    {
                        "tool_name": "ai_coordinator_delegate",
                        "outcome": "error",
                        "error_message": "backend timeout",
                    }
                )
                for _ in range(2)
            )
            + "\n",
            encoding="utf-8",
        )
        gaps_log = tmpdir / "query-gaps.jsonl"
        gaps_log.write_text("", encoding="utf-8")
        empty_feedback = tmpdir / "hint-feedback.jsonl"
        empty_feedback.write_text("", encoding="utf-8")
        report_json = tmpdir / "latest-aq-report.json"
        report_json.write_text("{}", encoding="utf-8")

        engine = HintsEngine(
            gaps_jsonl_path=gaps_log,
            audit_log_path=audit_log,
            hint_feedback_path=empty_feedback,
            report_json_path=report_json,
        )

        ranked = engine.rank("how do I configure NixOS systemd services", max_hints=1, agent_type="human")
        assert_true(len(ranked) == 1, f"expected exactly 1 hint for max_hints=1, got: {ranked}")
        top = ranked[0]
        assert_true(
            top.type == "workflow_rule"
            and _is_nixos_service_hint(
                {"id": top.id, "title": top.title, "snippet": top.snippet, "tags": top.tags}
            ),
            f"expected matching NixOS/systemd workflow_rule for max_hints=1, got: {top.id} ({top.type})",
        )
        assert_true(
            top.id != "runtime_tool_error_ai_coordinator_delegate",
            f"unrelated tool error must not claim the only slot under max_hints=1: {top}",
        )


def test_provider_fallback_pressure_retains_runtime_signal_slot_under_max_hints_1() -> None:
    with tempfile.TemporaryDirectory(prefix="aq-hints-provider-fallback-") as tmp:
        tmpdir = Path(tmp)
        audit_log = tmpdir / "tool-audit.jsonl"
        audit_log.write_text("", encoding="utf-8")
        gaps_log = tmpdir / "query-gaps.jsonl"
        gaps_log.write_text("", encoding="utf-8")
        empty_feedback = tmpdir / "hint-feedback.jsonl"
        empty_feedback.write_text("", encoding="utf-8")
        report_json = tmpdir / "latest-aq-report.json"
        report_json.write_text(
            json.dumps(
                {
                    "provider_fallback_recovery": {
                        "available": True,
                        "recovered_count": 3,
                        "diagnosis": "provider_fallback_pressure",
                        "status_counts": [["429", 3]],
                        "actions": ["Prefer local-first routing"],
                    }
                }
            ),
            encoding="utf-8",
        )

        engine = HintsEngine(
            gaps_jsonl_path=gaps_log,
            audit_log_path=audit_log,
            hint_feedback_path=empty_feedback,
            report_json_path=report_json,
        )

        ranked = engine.rank("how do I configure NixOS systemd services", max_hints=1, agent_type="human")
        assert_true(len(ranked) == 1, f"expected exactly 1 hint for max_hints=1, got: {ranked}")
        top = ranked[0]
        assert_true(
            top.id == "runtime_provider_fallback_pressure" and top.type == "runtime_signal",
            f"expected runtime_provider_fallback_pressure to keep primary runtime_signal slot, got: {top.id} ({top.type})",
        )
        assert_true(
            "fallback" in top.tags and "fallback_only" not in top.tags,
            f"expected 'fallback' tag without 'fallback_only' on provider fallback hint, got: {top.tags}",
        )


def _tool_error_engine(tmpdir: Path, tool: str = "ai_coordinator_delegate", gaps: tuple[str, ...] = ()) -> HintsEngine:
    audit_log = tmpdir / "tool-audit.jsonl"
    audit_log.write_text(
        "\n".join(json.dumps({"tool_name": tool, "outcome": "error", "error_message": "backend timeout"}) for _ in range(3))
        + "\n",
        encoding="utf-8",
    )
    gaps_log = tmpdir / "query-gaps.jsonl"
    gaps_log.write_text("".join(json.dumps({"query_text": g}) + "\n" for g in gaps), encoding="utf-8")
    feedback = tmpdir / "hint-feedback.jsonl"
    feedback.write_text("", encoding="utf-8")
    report_json = tmpdir / "latest-aq-report.json"
    report_json.write_text("{}", encoding="utf-8")
    return HintsEngine(
        gaps_jsonl_path=gaps_log, audit_log_path=audit_log, hint_feedback_path=feedback, report_json_path=report_json
    )


def test_generic_status_word_does_not_promote_unrelated_tool_error() -> None:
    with tempfile.TemporaryDirectory(prefix="aq-hints-status-") as tmp:
        engine = _tool_error_engine(Path(tmp))
        ranked = engine.rank("how do I check NixOS systemd service status", max_hints=1, agent_type="human")
        assert_true(len(ranked) == 1, f"expected exactly 1 hint, got: {ranked}")
        assert_true(
            ranked[0].id != "runtime_tool_error_ai_coordinator_delegate",
            f"generic 'status' must not promote an unrelated tool error to the only slot: {ranked[0]}",
        )
        tool_hints = engine._hints_from_tool_audit_errors("service status", ["service", "status"])
        assert_true(
            bool(tool_hints) and all("fallback_only" in h.tags for h in tool_hints),
            f"unrelated tool error must stay fallback_only for a 'status' query: {tool_hints}",
        )
        diag = engine._hints_from_tool_audit_errors("why is the tool failing", ["why", "is", "the", "tool", "failing"])
        assert_true(
            bool(diag) and all("fallback_only" not in h.tags for h in diag),
            f"a genuinely diagnostic query must still surface the tool error as primary: {diag}",
        )


def test_fallback_tool_error_never_sorts_ahead_of_relevant_hints() -> None:
    with tempfile.TemporaryDirectory(prefix="aq-hints-fallback-order-") as tmp:
        engine = _tool_error_engine(Path(tmp), gaps=("restarting systemd services after deployment",))
        ranked = engine.rank("how do I configure NixOS systemd services", max_hints=8, agent_type="human")
        assert_true(
            any(h.type == "gap_topic" for h in ranked),
            f"scenario needs a matching low-score gap hint next to the fallback error: {[h.id for h in ranked]}",
        )
        fallback_idx = [i for i, h in enumerate(ranked) if "fallback_only" in h.tags]
        primary_idx = [i for i, h in enumerate(ranked) if "fallback_only" not in h.tags]
        assert_true(bool(fallback_idx) and bool(primary_idx), f"need both fallback and primary hints: {[h.id for h in ranked]}")
        assert_true(
            max(primary_idx) < min(fallback_idx),
            f"fallback_only hints must come after every primary hint: {[(h.id, h.tags) for h in ranked]}",
        )


def test_coordinator_consumer_entrypoint_ranks_nixos_hint_first() -> None:
    """Agent consumers (coordinator HTTP routes) call HintsEngine().rank_as_dict via the hybrid-coordinator `hints_engine` module."""
    import hints_engine as coordinator_hints_engine

    with tempfile.TemporaryDirectory(prefix="aq-hints-consumer-") as tmp:
        engine = _tool_error_engine(Path(tmp))
        assert_true(
            coordinator_hints_engine.HintsEngine is HintsEngine,
            "coordinator hints_engine module must expose the same HintsEngine the CLI uses",
        )
        data = engine.rank_as_dict("how do I configure NixOS services", context="", max_hints=2)
        hints = data.get("hints", [])
        assert_true(len(hints) >= 1, f"rank_as_dict returned no hints: {data}")
        assert_true(_is_nixos_service_hint(hints[0]), f"coordinator entrypoint top hint not NixOS/service relevant: {hints[0]}")


def main() -> int:
    test_cli_no_advisor_warning_and_relevant_ranking()
    test_hermetic_engine_relevance_over_unrelated_errors_and_gaps()
    test_llm_router_cli_import_silent_under_strict_env()
    test_llm_router_server_mode_raises_under_strict_env()
    test_bidirectional_singular_plural_gap_matching()
    test_max_hints_1_prefers_matching_workflow_rule_over_unrelated_tool_error()
    test_provider_fallback_pressure_retains_runtime_signal_slot_under_max_hints_1()
    test_generic_status_word_does_not_promote_unrelated_tool_error()
    test_fallback_tool_error_never_sorts_ahead_of_relevant_hints()
    test_coordinator_consumer_entrypoint_ranks_nixos_hint_first()
    print("PASS: aq-hints emits no advisor_detector warning and ranks relevant NixOS/service hints first")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
