#!/usr/bin/env python3
"""Test suite for Frontier FE-2b GEPA build-time prompt compile engine and CLI."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ai/lib"))
import gepa_optimizer as gepa  # noqa: E402


def test_optimizer_loads_base_template() -> None:
    opt = gepa.GepaOptimizer(repo_root=ROOT)
    tmpl = opt.load_prompt_template("aider_task_systems_code")
    assert tmpl is not None, "Failed to load aider_task_systems_code from registry"
    assert "TASK: {{ task_description }}" in tmpl, "Missing TASK placeholder"
    assert "CONSTRAINTS:" in tmpl, "Missing CONSTRAINTS block"
    print("  [PASS] test_optimizer_loads_base_template")


def test_reflection_feedback_synthesis() -> None:
    opt = gepa.GepaOptimizer(repo_root=ROOT)
    mock_results = [
        {"task": "mean", "passed": False, "failures": ["Assertion failed: mean([]) must be 0.0"]},
        {"task": "dedupe", "passed": False, "failures": ["Assertion failed: dedupe must preserve order"]},
        {"task": "service_hardening", "passed": False, "failures": ["DynamicUser must be True"]},
        {"task": "clamp", "passed": True, "failures": []},
    ]
    feedback = opt.extract_reflection_feedback(mock_results)
    assert len(feedback) == 3, f"Expected 3 feedback items, got {len(feedback)}"
    assert any("Mean calculation" in fb for fb in feedback), "Missing mean directive"
    assert any("Deduplication" in fb for fb in feedback), "Missing dedupe directive"
    assert any("Systemd hardening" in fb for fb in feedback), "Missing service hardening directive"
    print("  [PASS] test_reflection_feedback_synthesis")


def test_synthesize_candidate_template() -> None:
    opt = gepa.GepaOptimizer(repo_root=ROOT)
    base = "TASK: foo\n\nCONSTRAINTS:\n- line1\n\nOUTPUT: bar"
    feedback = ["Directive A: handle empty input", "Directive B: preserve order"]
    cand = opt.synthesize_candidate_template(base, feedback)
    assert "REFLECTIVE EXECUTION DIRECTIVES (GEPA COMPILED):" in cand
    assert "- Directive A: handle empty input" in cand
    assert "- Directive B: preserve order" in cand
    assert "- line1" in cand
    print("  [PASS] test_synthesize_candidate_template")


def test_strict_gating_rule_enforcement() -> None:
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_root = Path(tmp_dir)
        # Setup mock repo structure
        (tmp_root / "ai-stack/prompts").mkdir(parents=True)
        reg_file = tmp_root / "ai-stack/prompts/registry.yaml"
        reg_file.write_text(
            "prompts:\n  - id: test_prompt\n    template: |\n      TASK: {{ task_description }}\n      CONSTRAINTS:\n      - rule 1\n",
            encoding="utf-8",
        )
        opt = gepa.GepaOptimizer(repo_root=tmp_root)

        # Case 1: Candidate beats baseline -> gate passes and artifact is adopted
        res_improving = opt.compile(
            prompt_id="test_prompt",
            dry_run=True,
            adopt=True,
            mock_baseline_ratio=0.5,
            mock_compiled_ratio=1.0,
        )
        assert res_improving["gate_passed"] is True
        assert res_improving["score_lift"] > 0.0
        # dry-run scores are simulated and must never be adopted
        assert res_improving["adopted"] is False
        assert res_improving["saved_path"] is None
        assert res_improving["artifact"]["metadata"]["simulated"] is True

        # Case 2: Candidate does NOT beat baseline -> gate fails and artifact is NOT adopted
        res_non_improving = opt.compile(
            prompt_id="test_prompt",
            dry_run=True,
            adopt=True,
            mock_baseline_ratio=1.0,
            mock_compiled_ratio=0.8,
        )
        assert res_non_improving["gate_passed"] is False
        assert res_non_improving["score_lift"] <= 0.0
        assert res_non_improving["adopted"] is False
    print("  [PASS] test_strict_gating_rule_enforcement")


def test_non_dry_run_without_evaluator_refuses() -> None:
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_root = Path(tmp_dir)
        (tmp_root / "ai-stack/prompts").mkdir(parents=True)
        (tmp_root / "ai-stack/prompts/registry.yaml").write_text(
            "prompts:\n  - id: p1\n    template: 'TASK: x\\nCONSTRAINTS:\\n- r'\n", encoding="utf-8"
        )
        with mock.patch.object(
            urllib.request,
            "urlopen",
            side_effect=urllib.error.URLError("connection refused"),
        ):
            res = gepa.GepaOptimizer(repo_root=tmp_root).compile(prompt_id="p1", dry_run=False, adopt=True)
        assert res["gate_passed"] is False and res["ok"] is False
        assert res["simulated"] is False
        assert res["reason"] == "evaluator_unavailable"
        assert res["adopted"] is False
        assert res["saved_path"] is None
        assert not list((tmp_root / "ai-stack/prompts/compiled").glob("*.gepa.json"))
    print("  [PASS] test_non_dry_run_without_evaluator_refuses")


class _MockHTTPResponse:
    def __init__(self, body: dict[str, Any], status: int = 200):
        self._raw = json.dumps(body).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _MockHTTPResponse:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


def _good_response_for_prompt(prompt_text: str) -> str:
    if "Implement clamp(x, lo, hi)" in prompt_text:
        return "def clamp(x, lo, hi):\n    return max(lo, min(hi, x))\n"
    if "Implement mean(numbers)" in prompt_text:
        return "def mean(numbers):\n    return float(sum(numbers) / len(numbers)) if numbers else 0.0\n"
    if "Implement dedupe(items)" in prompt_text:
        return "def dedupe(items):\n    seen = set()\n    return [x for x in items if not (x in seen or seen.add(x))]\n"
    if "Return a JSON object with keys DynamicUser" in prompt_text:
        return json.dumps(
            {
                "DynamicUser": True,
                "ProtectSystem": "strict",
                "PrivateTmp": True,
                "ExecStart": "/run/current-system/sw/bin/ai-aidb --port ${AIDB_PORT}",
            }
        )
    return "hello-world"


def _weak_response_for_prompt(prompt_text: str) -> str:
    # Passes clamp and slugify_exact (2/5 = 0.4), fails mean, dedupe, service_hardening.
    if "Implement clamp(x, lo, hi)" in prompt_text:
        return "def clamp(x, lo, hi):\n    return max(lo, min(hi, x))\n"
    if "Implement mean(numbers)" in prompt_text:
        return "def mean(numbers):\n    return sum(numbers) / len(numbers)\n"
    if "Implement dedupe(items)" in prompt_text:
        return "def dedupe(items):\n    return sorted(set(items))\n"
    if "Return a JSON object with keys DynamicUser" in prompt_text:
        return '{"DynamicUser": false}'
    return "hello-world"


def test_litellm_evaluator_live_lift_and_payload_contract() -> None:
    captured_requests: list[dict[str, Any]] = []

    def fake_urlopen(req: urllib.request.Request, timeout: float = 0.0) -> _MockHTTPResponse:
        payload = json.loads(req.data.decode("utf-8")) if isinstance(req.data, bytes) else {}
        captured_requests.append(
            {
                "url": req.full_url,
                "timeout": timeout,
                "headers": dict(req.header_items()),
                "payload": payload,
            }
        )
        user_content = payload["messages"][0]["content"]
        if "REFLECTIVE EXECUTION DIRECTIVES (GEPA COMPILED):" in user_content:
            reply = _good_response_for_prompt(user_content)
        else:
            reply = _weak_response_for_prompt(user_content)
        return _MockHTTPResponse({"choices": [{"message": {"content": reply}}]}, status=200)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_root = Path(tmp_dir)
        (tmp_root / "ai-stack/prompts").mkdir(parents=True)
        (tmp_root / "ai-stack/prompts/registry.yaml").write_text(
            "prompts:\n"
            "  - id: live_prompt\n"
            "    template: |\n"
            "      TASK: {{ task_description }}\n"
            "      CONSTRAINTS:\n"
            "      - Follow exact requirements.\n",
            encoding="utf-8",
        )

        evaluator = gepa.LiteLLMEvaluator(
            url="http://127.0.0.1:4000",
            model="local-default",
            timeout=12.0,
            api_key="test-master-key",
        )

        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
            res = gepa.GepaOptimizer(repo_root=tmp_root, evaluator=evaluator).compile(
                prompt_id="live_prompt",
                dry_run=False,
                adopt=True,
            )

        assert res["ok"] is True
        assert res["simulated"] is False
        assert res["baseline_score"] == 0.4
        assert res["candidate_score"] == 1.0
        assert res["compiled_score"] == 1.0
        assert res["lift"] == 0.6
        assert res["score_lift"] == 0.6
        assert res["gate_passed"] is True
        assert res["adopted"] is True
        assert res["latency_ms"] >= 0.0
        assert res["saved_path"] is not None
        assert Path(res["saved_path"]).is_file()
        assert res["artifact"]["metadata"]["simulated"] is False
        assert res["artifact"]["metadata"]["evaluator"] == "litellm"

        # Verify LiteLLM payload contract (chat_template_kwargs.enable_thinking=False + URL + auth + timeout)
        assert len(captured_requests) == len(gepa.DEFAULT_EVAL_CASES) * 2
        first = captured_requests[0]
        assert first["url"] == "http://127.0.0.1:4000/v1/chat/completions"
        assert first["timeout"] == 12.0
        assert first["payload"]["chat_template_kwargs"] == {"enable_thinking": False}
        assert first["payload"]["temperature"] == 0.0
        assert first["payload"]["model"] == "local-default"
        assert first["headers"].get("Authorization") == "Bearer test-master-key"

        # Also verify direct evaluate_prompt_live(...) helper
        base_tmpl = "TASK: {{ task_description }}\nCONSTRAINTS:\n- base\n"
        cand_tmpl = (
            "TASK: {{ task_description }}\nCONSTRAINTS:\n"
            "REFLECTIVE EXECUTION DIRECTIVES (GEPA COMPILED):\n- fix all\n- base\n"
        )
        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
            live_res = gepa.evaluate_prompt_live(
                base_tmpl,
                cand_tmpl,
                url="http://127.0.0.1:4000/v1/chat/completions",
                timeout=10.0,
            )
        assert live_res["ok"] is True
        assert live_res["simulated"] is False
        assert live_res["baseline_score"] == 0.4
        assert live_res["candidate_score"] == 1.0
        assert live_res["lift"] == 0.6
        assert live_res["latency_ms"] >= 0.0
    print("  [PASS] test_litellm_evaluator_live_lift_and_payload_contract")


def test_litellm_evaluator_fail_closed_on_connection_error() -> None:
    with mock.patch.object(
        urllib.request,
        "urlopen",
        side_effect=urllib.error.URLError("connection refused"),
    ):
        res = gepa.evaluate_prompt_live(
            "TASK: {{ task_description }}",
            "TASK: {{ task_description }}\nREFLECTIVE EXECUTION DIRECTIVES (GEPA COMPILED):\n- fix",
            url="http://127.0.0.1:4000",
            timeout=5.0,
        )
    assert res["ok"] is False
    assert res["simulated"] is False
    assert res["adopted"] is False
    assert res["gate_passed"] is False
    assert res["reason"] == "evaluator_unavailable"
    assert res["lift"] == 0.0
    assert res["baseline_score"] == 0.0
    assert res["candidate_score"] == 0.0
    print("  [PASS] test_litellm_evaluator_fail_closed_on_connection_error")


def test_litellm_evaluator_no_lift_refuses_adoption() -> None:
    def always_good(req: urllib.request.Request, timeout: float = 0.0) -> _MockHTTPResponse:
        payload = json.loads(req.data.decode("utf-8")) if isinstance(req.data, bytes) else {}
        reply = _good_response_for_prompt(payload["messages"][0]["content"])
        return _MockHTTPResponse({"choices": [{"message": {"content": reply}}]}, status=200)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_root = Path(tmp_dir)
        (tmp_root / "ai-stack/prompts").mkdir(parents=True)
        (tmp_root / "ai-stack/prompts/registry.yaml").write_text(
            "prompts:\n  - id: p_nolift\n    template: 'TASK: {{ task_description }}'\n",
            encoding="utf-8",
        )
        with mock.patch.object(urllib.request, "urlopen", side_effect=always_good):
            res = gepa.GepaOptimizer(repo_root=tmp_root).compile(
                prompt_id="p_nolift",
                dry_run=False,
                adopt=True,
            )
        assert res["simulated"] is False
        assert res["baseline_score"] == 1.0
        assert res["candidate_score"] == 1.0
        assert res["lift"] == 0.0
        assert res["gate_passed"] is False
        assert res["adopted"] is False
        assert res["saved_path"] is None
    print("  [PASS] test_litellm_evaluator_no_lift_refuses_adoption")


def test_compiled_artifact_serialization() -> None:
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_root = Path(tmp_dir)
        (tmp_root / "ai-stack/prompts").mkdir(parents=True)
        (tmp_root / "ai-stack/prompts/registry.yaml").write_text(
            "prompts:\n  - id: p1\n    template: 'TASK: {{ task_description }}'\n",
            encoding="utf-8",
        )
        opt = gepa.GepaOptimizer(repo_root=tmp_root)
        art = gepa.CompiledPromptArtifact(
            prompt_id="p1",
            baseline_score=0.6,
            compiled_score=1.0,
            score_lift=0.4,
            iterations=1,
            reflective_feedback=["Fix edge case"],
            compiled_template="TASK: {{ task_description }}\nReflective fix",
            timestamp="2026-10-12T00:00:00Z",
            gate_passed=True,
            metadata={"test": True},
        )
        saved = opt.save_compiled_artifact(art)
        loaded = opt.load_compiled_artifact("p1")
        assert loaded is not None
        assert loaded.prompt_id == "p1"
        assert loaded.baseline_score == 0.6
        assert loaded.compiled_score == 1.0
        assert loaded.score_lift == 0.4
        assert loaded.gate_passed is True
        assert loaded.reflective_feedback == ["Fix edge case"]
    print("  [PASS] test_compiled_artifact_serialization")


def test_cli_execution() -> None:
    cli_path = ROOT / "scripts" / "ai" / "aq-prompt-compile"
    assert cli_path.is_file(), f"CLI missing at {cli_path}"

    # Dry-run execution
    proc_dry = subprocess.run(
        [sys.executable, str(cli_path), "--dry-run", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_dry.returncode == 0, f"CLI dry-run failed: {proc_dry.stderr}"
    data_dry = json.loads(proc_dry.stdout)
    assert data_dry.get("ok") is True
    assert data_dry.get("gate_passed") is True
    assert data_dry.get("score_lift") > 0.0

    # Check-only execution
    proc_chk = subprocess.run(
        [sys.executable, str(cli_path), "--check-only", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_chk.returncode == 0, f"CLI check-only failed: {proc_chk.stderr}"
    data_chk = json.loads(proc_chk.stdout)
    assert data_chk.get("available") is True
    assert data_chk.get("gate_enforced") is True
    print("  [PASS] test_cli_execution")


def test_dashboard_and_qa_contract() -> None:
    route = ROOT / "dashboard" / "backend" / "api" / "routes" / "aistack.py"
    js = ROOT / "assets" / "dashboard.js"
    assert "_prompt_compile_health_summary" in route.read_text(encoding="utf-8")
    assert '"prompt_compile": await asyncio.to_thread(_prompt_compile_health_summary)' in route.read_text(encoding="utf-8")
    assert "· prompt compiler (GEPA)" in js.read_text(encoding="utf-8")
    print("  [PASS] test_dashboard_and_qa_contract")


def main() -> int:
    print("=== Testing Frontier FE-2b GEPA Build-Time Prompt Compile ===")
    test_optimizer_loads_base_template()
    test_reflection_feedback_synthesis()
    test_synthesize_candidate_template()
    test_strict_gating_rule_enforcement()
    test_non_dry_run_without_evaluator_refuses()
    test_litellm_evaluator_live_lift_and_payload_contract()
    test_litellm_evaluator_fail_closed_on_connection_error()
    test_litellm_evaluator_no_lift_refuses_adoption()
    test_compiled_artifact_serialization()
    test_cli_execution()
    test_dashboard_and_qa_contract()
    print("ALL 11 FIXTURES PASS: Frontier FE-2b GEPA prompt compile verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
