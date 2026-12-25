#!/usr/bin/env python3
"""Wave 4D Frontier validation tests.

Verifies:
1. OTel ``gen_ai.*`` semantic conventions via ``build_genai_span_attributes()``.
2. Full regression of ``scripts/testing/test-litellm-routing.py`` exports/tests.
3. ``scripts/ai/aq-skill-audit --json`` schema, metrics, and flag invariants.
4. Every throughput/speculative flag in ``nix/modules/roles/ai-stack.nix`` is
   present in the live ``llama-server --help`` output.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SHARED_DIR = REPO_ROOT / "ai-stack" / "mcp-servers"
AI_STACK_NIX = REPO_ROOT / "nix" / "modules" / "roles" / "ai-stack.nix"
SKILL_AUDIT_CLI = REPO_ROOT / "scripts" / "ai" / "aq-skill-audit"
LITELLM_TEST = REPO_ROOT / "scripts" / "testing" / "test-litellm-routing.py"

if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from shared.llm_config import (  # noqa: E402
    build_genai_span_attributes,
    build_llama_payload,
    build_trace_headers,
    resolve_llm_endpoint,
)


def _find_llama_server() -> str | None:
    found = shutil.which("llama-server")
    if found:
        return found
    try:
        proc = subprocess.run(
            ["systemctl", "cat", "llama-cpp.service"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        m = re.search(r"(/nix/store/[^\s]+llama-server)", proc.stdout)
        if m:
            return m.group(1)
    except OSError:
        pass
    return None


def test_build_genai_span_attributes() -> None:
    default_attrs = build_genai_span_attributes()
    assert default_attrs["gen_ai.system"] == "litellm"
    assert default_attrs["gen_ai.operation.name"] == "chat"
    assert default_attrs["gen_ai.request.model"] == "local-default"
    assert default_attrs["gen_ai.agent.name"] == "ouros"
    assert "gen_ai.conversation.id" not in default_attrs
    assert "gen_ai.usage.input_tokens" not in default_attrs
    assert "gen_ai.usage.output_tokens" not in default_attrs

    full_attrs = build_genai_span_attributes(
        system="llama.cpp",
        model="qwen3-35b-mtp",
        agent_name="codex-implementer",
        conversation_id="conv-wave4d-001",
        input_tokens=1234,
        output_tokens=256,
        operation="text_completion",
    )
    assert full_attrs == {
        "gen_ai.system": "llama.cpp",
        "gen_ai.operation.name": "text_completion",
        "gen_ai.request.model": "qwen3-35b-mtp",
        "gen_ai.agent.name": "codex-implementer",
        "gen_ai.conversation.id": "conv-wave4d-001",
        "gen_ai.usage.input_tokens": 1234,
        "gen_ai.usage.output_tokens": 256,
    }

    # Zero token counts are valid and must be preserved (not treated as falsy).
    zero_attrs = build_genai_span_attributes(input_tokens=0, output_tokens=0, agent_name="")
    assert zero_attrs["gen_ai.usage.input_tokens"] == 0
    assert zero_attrs["gen_ai.usage.output_tokens"] == 0
    assert "gen_ai.agent.name" not in zero_attrs

    # Existing exports remain intact.
    payload = build_llama_payload([{"role": "user", "content": "ping"}], max_tokens=16)
    assert payload["chat_template_kwargs"]["enable_thinking"] is False
    assert "traceparent" in build_trace_headers()
    assert callable(resolve_llm_endpoint)


def test_litellm_routing_regression() -> None:
    proc = subprocess.run(
        [sys.executable, str(LITELLM_TEST)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"test-litellm-routing.py failed:\n{proc.stdout}\n{proc.stderr}"


def test_aq_skill_audit_cli() -> None:
    assert SKILL_AUDIT_CLI.is_file(), f"Missing {SKILL_AUDIT_CLI}"
    proc = subprocess.run(
        [sys.executable, str(SKILL_AUDIT_CLI), "--json"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"aq-skill-audit --json failed: {proc.stderr}"
    data = json.loads(proc.stdout)
    assert "summary" in data and "flags" in data and "skills" in data
    summary = data["summary"]
    assert summary["total_skills"] > 0
    assert summary["total_bytes"] > 0
    assert summary["total_estimated_tokens"] > 0
    for key in ("oversized", "unreferenced", "duplicate_name"):
        assert key in data["flags"] and isinstance(data["flags"][key], list)

    sample = data["skills"][0]
    for field in ("name", "source", "path", "bytes", "lines", "estimated_tokens", "description_length", "references", "flags"):
        assert field in sample, f"Missing field {field} in skill record"
    assert sample["estimated_tokens"] == round(sample["bytes"] / 4)

    # Verify human table mode works cleanly as well.
    human = subprocess.run(
        [sys.executable, str(SKILL_AUDIT_CLI), "--top", "15"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert human.returncode == 0, f"aq-skill-audit --top 15 failed: {human.stderr}"
    assert "Skill Audit" in human.stdout


def test_llama_server_flags_match_ai_stack_nix() -> None:
    nix_text = AI_STACK_NIX.read_text(encoding="utf-8")
    required_nix_tokens = [
        "--cache-type-k",
        "--cache-type-v",
        "--flash-attn",
        "--spec-type",
        "ngram-mod",
        "--spec-draft-n-max",
        "--cache-reuse",
    ]
    for tok in required_nix_tokens:
        assert tok in nix_text, f"Expected token {tok!r} in {AI_STACK_NIX}"

    llama_bin = _find_llama_server()
    if llama_bin is None and os.environ.get("CI") == "true":
        return
    assert llama_bin is not None, "Could not locate live llama-server binary"
    proc = subprocess.run(
        [llama_bin, "--help"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    help_text = proc.stdout + "\n" + proc.stderr
    assert proc.returncode == 0, f"llama-server --help failed ({proc.returncode})"

    for expected_flag in (
        "--cache-type-k",
        "--cache-type-v",
        "--flash-attn",
        "--spec-type",
        "ngram-mod",
        "--spec-draft-n-max",
        "--cache-reuse",
    ):
        assert expected_flag in help_text, (
            f"Flag/value {expected_flag!r} configured in ai-stack.nix is missing from "
            f"live {llama_bin} --help"
        )


def main() -> int:
    tests = [
        test_build_genai_span_attributes,
        test_litellm_routing_regression,
        test_aq_skill_audit_cli,
        test_llama_server_flags_match_ai_stack_nix,
    ]
    for fn in tests:
        fn()
        print(f"PASS: {fn.__name__}")
    print(f"ALL {len(tests)} WAVE 4D FRONTIER TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
