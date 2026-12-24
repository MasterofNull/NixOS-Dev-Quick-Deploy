"""
Unit tests for mcp_handlers.py — dispatch table and pure helper functions.

Tests the pure, import-safe functions: phase normalization, env builder,
binary resolution, and dispatch-table validation. External imports
(mcp.types, shared.tool_audit, tooling_manifest, memory_manager) are
stubbed before the module is loaded.
"""
from __future__ import annotations

import asyncio
import os
import sys
import types
from pathlib import Path
from unittest import mock

import pytest

_HC_DIR = Path(__file__).resolve().parent.parent
if str(_HC_DIR) not in sys.path:
    sys.path.insert(0, str(_HC_DIR))

# Stub external dependencies before importing mcp_handlers.
# Tool and TextContent are instantiated at module level in mcp_handlers.py
# so stubs must accept keyword arguments.
def _make_kw_class(name: str):
    return type(name, (), {"__init__": lambda self, **kwargs: None})

_mcp_types_stub = types.SimpleNamespace(
    TextContent=_make_kw_class("TextContent"),
    Tool=_make_kw_class("Tool"),
)
sys.modules.setdefault("mcp", types.SimpleNamespace(types=_mcp_types_stub))
sys.modules.setdefault("mcp.types", _mcp_types_stub)
sys.modules.setdefault(
    "shared",
    types.SimpleNamespace(
        tool_audit=types.SimpleNamespace(write_audit_entry=lambda *a, **k: None)
    ),
)
sys.modules.setdefault(
    "shared.tool_audit",
    types.SimpleNamespace(write_audit_entry=lambda *a, **k: None),
)
sys.modules.setdefault(
    "shared.circuit_breaker",
    types.SimpleNamespace(
        CircuitBreakerRegistry=lambda *a, **k: types.SimpleNamespace(),
        CircuitBreakerOpenError=RuntimeError,
    ),
)
sys.modules.setdefault(
    "shared.retry_backoff",
    types.SimpleNamespace(retry_with_backoff=lambda *a, **k: (lambda fn: fn)),
)
sys.modules.setdefault(
    "tooling_manifest",
    types.SimpleNamespace(
        build_tooling_manifest=lambda: {},
        workflow_tool_catalog=lambda: [],
    ),
)
sys.modules.setdefault(
    "memory_manager",
    types.SimpleNamespace(
        coerce_memory_summary=lambda x: x,
        normalize_memory_type=lambda x: x,
        validate_memory_content=lambda summary, content: None,
    ),
)

import mcp_handlers  # noqa: E402 (must come after stubs)


@pytest.mark.parametrize("arguments", [
    {"urls": ["--help"]},
    {"urls": ["https://localhost/a b"]},
    {"urls": ["https://localhost/a;"]},
    {"urls": ["https://user@localhost/"]},
    {"urls": "https://localhost/"},
    {"urls": ["file:///example"]},
    {"timeout": "--help"},
    {"timeout": float("inf")},
    {"max_bytes": True},
    {"unrecognized": 1},
])
def test_local_surface_scan_rejects_invalid_arguments(monkeypatch, arguments):
    import extensions.mcp_handlers as ext

    run = mock.Mock()
    monkeypatch.setattr(ext.subprocess, "run", run)
    monkeypatch.setattr(ext, "_write_audit", mock.Mock())
    with pytest.raises(ValueError):
        asyncio.run(ext.dispatch_tool("local_surface_scan", arguments))
    run.assert_not_called()


def test_local_surface_scan_passes_url_as_positional_argument(monkeypatch):
    import json
    import extensions.mcp_handlers as ext

    url = "https://localhost/?one=1&two=2"
    run = mock.Mock(return_value=types.SimpleNamespace(stdout="{}", returncode=0))
    monkeypatch.setattr(ext.subprocess, "run", run)
    monkeypatch.setattr(ext, "_write_audit", mock.Mock())
    asyncio.run(ext.dispatch_tool("local_surface_scan", {"urls": [url], "timeout": 2, "max_bytes": 1024}))
    assert run.call_args.args[0][2:] == ["--json", "--stdin-json"]
    assert json.loads(run.call_args.kwargs["input"]) == {"urls": [url], "timeout": 2, "max_bytes": 1024}
    assert run.call_args.kwargs["shell"] is False


# ---------------------------------------------------------------------------
# _normalize_qa_phase
# ---------------------------------------------------------------------------
class TestNormalizeQaPhase:
    def test_numeric_string_passthrough(self):
        assert mcp_handlers._normalize_qa_phase("0") == "0"
        assert mcp_handlers._normalize_qa_phase("1") == "1"
        assert mcp_handlers._normalize_qa_phase("3") == "3"
        assert mcp_handlers._normalize_qa_phase("10") == "10"

    def test_phase_prefix_stripped(self):
        assert mcp_handlers._normalize_qa_phase("phase0") == "0"
        assert mcp_handlers._normalize_qa_phase("phase1") == "1"
        assert mcp_handlers._normalize_qa_phase("phase3") == "3"
        assert mcp_handlers._normalize_qa_phase("phase10") == "10"

    def test_all_alias_resolves(self):
        assert mcp_handlers._normalize_qa_phase("all") == "all"

    def test_none_defaults_to_zero(self):
        assert mcp_handlers._normalize_qa_phase(None) == "0"

    def test_empty_string_defaults_to_zero(self):
        assert mcp_handlers._normalize_qa_phase("") == "0"

    def test_whitespace_stripped(self):
        assert mcp_handlers._normalize_qa_phase("  0  ") == "0"

    def test_integer_input(self):
        assert mcp_handlers._normalize_qa_phase(0) == "0"
        assert mcp_handlers._normalize_qa_phase(1) == "1"

    def test_unknown_phase_passed_through(self):
        # Unknown phases are passed through (validation happens in run_qa_check_as_dict)
        result = mcp_handlers._normalize_qa_phase("99")
        assert result == "99"


# ---------------------------------------------------------------------------
# _build_qa_exec_env
# ---------------------------------------------------------------------------
class TestBuildQaExecEnv:
    def test_returns_dict(self):
        env = mcp_handlers._build_qa_exec_env()
        assert isinstance(env, dict)

    def test_path_is_set(self):
        env = mcp_handlers._build_qa_exec_env()
        assert "PATH" in env
        assert len(env["PATH"]) > 0

    def test_pythonunbuffered_set(self):
        env = mcp_handlers._build_qa_exec_env()
        assert env.get("PYTHONUNBUFFERED") == "1"

    def test_home_is_set(self):
        env = mcp_handlers._build_qa_exec_env()
        assert "HOME" in env
        assert len(env["HOME"]) > 0

    def test_bash_key_in_env(self):
        env = mcp_handlers._build_qa_exec_env()
        assert "BASH" in env

    def test_python3_key_in_env(self):
        env = mcp_handlers._build_qa_exec_env()
        assert "PYTHON3" in env

    def test_path_includes_npm_global(self):
        env = mcp_handlers._build_qa_exec_env()
        path = env["PATH"]
        assert ".npm-global" in path

    def test_path_includes_nix_profile(self):
        env = mcp_handlers._build_qa_exec_env()
        path = env["PATH"]
        assert ".nix-profile" in path


# ---------------------------------------------------------------------------
# _resolve_bash_binary
# ---------------------------------------------------------------------------
class TestResolveBashBinary:
    def test_returns_string(self):
        result = mcp_handlers._resolve_bash_binary()
        assert isinstance(result, str)

    def test_path_exists(self):
        result = mcp_handlers._resolve_bash_binary()
        assert Path(result).exists(), f"bash binary not found at {result}"

    def test_env_override_respected(self):
        original = os.environ.get("BASH")
        try:
            import shutil
            bash_path = shutil.which("bash")
            if bash_path:
                os.environ["BASH"] = bash_path
                result = mcp_handlers._resolve_bash_binary()
                assert result == bash_path
        finally:
            if original is None:
                os.environ.pop("BASH", None)
            else:
                os.environ["BASH"] = original


# ---------------------------------------------------------------------------
# _resolve_python3_binary
# ---------------------------------------------------------------------------
class TestResolvePython3Binary:
    def test_returns_string(self):
        result = mcp_handlers._resolve_python3_binary()
        assert isinstance(result, str)

    def test_path_exists(self):
        result = mcp_handlers._resolve_python3_binary()
        assert Path(result).exists(), f"python3 binary not found at {result}"


# ---------------------------------------------------------------------------
# run_qa_check_as_dict validation (no subprocess)
# ---------------------------------------------------------------------------
class TestRunQaCheckAsDict:
    def test_invalid_format_raises(self):
        with pytest.raises(ValueError, match="format"):
            asyncio.run(
                mcp_handlers.run_qa_check_as_dict({"phase": "0", "format": "xml"})
            )

    def test_invalid_phase_raises(self):
        with pytest.raises(ValueError, match="phase"):
            asyncio.run(
                mcp_handlers.run_qa_check_as_dict({"phase": "99", "format": "json"})
            )

    def test_capability_only_invalid_phase_raises(self):
        with pytest.raises(ValueError, match="capability_only"):
            asyncio.run(
                mcp_handlers.run_qa_check_as_dict(
                    {"phase": "1", "format": "json", "capability_only": True}
                )
            )

    def test_missing_script_raises(self, tmp_path, monkeypatch):
        import extensions.mcp_handlers as ext
        monkeypatch.setattr(ext, "_AQ_QA_SCRIPT", tmp_path / "nonexistent-aq-qa")
        with pytest.raises(FileNotFoundError):
            asyncio.run(
                mcp_handlers.run_qa_check_as_dict({"phase": "0", "format": "json"})
            )

    def test_json_empty_stdout_reports_parse_error(self, tmp_path, monkeypatch):
        import extensions.mcp_handlers as ext

        qa_script = tmp_path / "aq-qa"
        qa_script.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")

        class FakeProc:
            returncode = 1

            async def communicate(self):
                return b"", b""

        async def fake_create_subprocess_exec(*args, **kwargs):
            return FakeProc()

        monkeypatch.setattr(ext, "_AQ_QA_SCRIPT", qa_script)
        monkeypatch.setattr(ext, "_resolve_bash_binary", lambda: "/bin/bash")
        monkeypatch.setattr(ext.asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

        result = asyncio.run(
            mcp_handlers.run_qa_check_as_dict({"phase": "0", "format": "json"})
        )

        assert result["status"] == "error"
        assert result["parse_error"] == "aq-qa produced empty stdout"
        assert result["stdout"] == ""
        assert result["qa_result"] == {}

    def test_json_empty_stdout_uses_bash_fallback(self, tmp_path, monkeypatch):
        import extensions.mcp_handlers as ext

        qa_script = tmp_path / "aq-qa"
        qa_script.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
        fallback_script = tmp_path / "_aq-qa-bash"
        fallback_script.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
        calls = []

        class FakeProc:
            def __init__(self, returncode, stdout, stderr=b""):
                self.returncode = returncode
                self._stdout = stdout
                self._stderr = stderr

            async def communicate(self):
                return self._stdout, self._stderr

        async def fake_create_subprocess_exec(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                return FakeProc(1, b"", b"wrapper failed silently")
            return FakeProc(
                1,
                b'{"phase":"0","passed":1,"failed":1,"skipped":0,"tests":[]}',
                b"",
            )

        monkeypatch.setattr(ext, "_AQ_QA_SCRIPT", qa_script)
        monkeypatch.setattr(ext, "_resolve_bash_binary", lambda: "/bin/bash")
        monkeypatch.setattr(ext.asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

        result = asyncio.run(
            mcp_handlers.run_qa_check_as_dict({"phase": "0", "format": "json"})
        )

        assert len(calls) == 2
        assert calls[1][1] == str(fallback_script)
        assert result["status"] == "failed"
        assert result["exit_code"] == 1
        assert result["qa_result"]["passed"] == 1
        assert result["qa_result"]["failed"] == 1
        assert result["fallback_command"][1] == str(fallback_script)
        assert result["wrapper_exit_code"] == 1
        assert result["wrapper_stderr"] == "wrapper failed silently"


# ---------------------------------------------------------------------------
# QA_PHASE_ALIASES completeness
# ---------------------------------------------------------------------------
class TestQaPhaseAliases:
    def test_expected_aliases_present(self):
        aliases = mcp_handlers._QA_PHASE_ALIASES
        assert aliases.get("phase0") == "0"
        assert aliases.get("phase1") == "1"
        assert aliases.get("phase2") == "2"
        assert aliases.get("phase3") == "3"
        assert aliases.get("phase10") == "10"
        assert aliases.get("all") == "all"

    def test_all_valid_phases_normalizable(self):
        for phase in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "all"):
            result = mcp_handlers._normalize_qa_phase(phase)
            assert result == phase

    def test_extended_phase_validation_reaches_file_check(self, tmp_path, monkeypatch):
        from extensions import mcp_handlers as ext
        monkeypatch.setattr(ext, "_AQ_QA_SCRIPT", tmp_path / "nonexistent-aq-qa")
        with pytest.raises(FileNotFoundError):
            asyncio.run(
                mcp_handlers.run_qa_check_as_dict({"phase": "10", "format": "json"})
            )


class TestLearningAttributionIngress:
    @pytest.mark.asyncio
    async def test_track_forwards_optional_attribution(self, monkeypatch):
        received = {}

        async def track(**kwargs):
            received.update(kwargs)
            return "interaction-1"

        from extensions import mcp_handlers as ext

        monkeypatch.setattr(ext, "_track_interaction", track)
        await mcp_handlers.dispatch_tool(
            "track_interaction",
            {
                "query": "q",
                "response": "r",
                "agent_type": "agent",
                "model_used": "model",
                "attribution": "infrastructure_error",
            },
        )

        assert received["attribution"] == "infrastructure_error"

    @pytest.mark.asyncio
    async def test_update_forwards_optional_attribution(self, monkeypatch):
        received = {}

        async def update(**kwargs):
            received.update(kwargs)

        from extensions import mcp_handlers as ext

        monkeypatch.setattr(ext, "_update_outcome", update)
        await mcp_handlers.dispatch_tool(
            "update_outcome",
            {
                "interaction_id": "interaction-1",
                "outcome": "failure",
                "attribution": "agent_error",
            },
        )

        assert received["attribution"] == "agent_error"
