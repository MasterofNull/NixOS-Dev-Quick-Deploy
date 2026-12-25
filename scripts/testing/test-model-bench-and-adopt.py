#!/usr/bin/env python3
"""Unit and integration tests for Wave A2 Capability Model Registry, aq-model-bench,
aq-model-adopt, pure-Python GGUF v2/v3 header inspection, and /api/models/local-perf enrichment.
"""
from __future__ import annotations

import asyncio
import http.server
import importlib.machinery
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import types
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def _load_capability_registry_mod() -> Any:
    mod_path = ROOT / "scripts" / "ai" / "lib" / "model_registry.py"
    spec = importlib.util.spec_from_file_location("aq_capability_model_registry_test", str(mod_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


model_registry: Any = _load_capability_registry_mod()

REAL_QWEN36_GGUF = Path("/var/lib/llama-cpp/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf")


def _pack_gguf_str(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _write_synthetic_gguf(
    dest: Path,
    *,
    kvs: list[tuple[str, int, Any]],
    tensors: list[tuple[str, list[int], int]],
    version: int = 3,
) -> Path:
    """Write a spec-compliant synthetic GGUF v2/v3 binary header for tests."""
    chunks: list[bytes] = [
        b"GGUF",
        struct.pack("<IQQ", version, len(tensors), len(kvs)),
    ]
    for key, vtype, val in kvs:
        chunks.append(_pack_gguf_str(key))
        chunks.append(struct.pack("<I", vtype))
        if vtype == model_registry.GGUF_TYPE_STRING:
            chunks.append(_pack_gguf_str(str(val)))
        elif vtype == model_registry.GGUF_TYPE_UINT32:
            chunks.append(struct.pack("<I", int(val)))
        elif vtype == model_registry.GGUF_TYPE_FLOAT32:
            chunks.append(struct.pack("<f", float(val)))
        elif vtype == model_registry.GGUF_TYPE_BOOL:
            chunks.append(struct.pack("<?", bool(val)))
        elif vtype == model_registry.GGUF_TYPE_ARRAY:
            elem_type, items = val
            chunks.append(struct.pack("<IQ", elem_type, len(items)))
            for item in items:
                if elem_type == model_registry.GGUF_TYPE_FLOAT32:
                    chunks.append(struct.pack("<f", float(item)))
                elif elem_type == model_registry.GGUF_TYPE_STRING:
                    chunks.append(_pack_gguf_str(str(item)))
                else:
                    raise ValueError(f"unsupported test array elem_type {elem_type}")
        else:
            raise ValueError(f"unsupported test vtype {vtype}")

    offset = 0
    for name, dims, ggml_type in tensors:
        chunks.append(_pack_gguf_str(name))
        chunks.append(struct.pack("<I", len(dims)))
        chunks.extend(struct.pack("<Q", d) for d in dims)
        chunks.append(struct.pack("<IQ", ggml_type, offset))
        offset += 64

    # Pad small dummy payload bytes so file size is non-trivial
    chunks.append(b"\x00" * 128)
    dest.write_bytes(b"".join(chunks))
    return dest


def _flag_value(flags: list[str], flag: str) -> str | None:
    if flag not in flags:
        return None
    idx = flags.index(flag)
    return flags[idx + 1] if idx + 1 < len(flags) else None


def test_synthetic_gguf_moe_hybrid_ssm_mtp_and_flags() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        gguf_path = _write_synthetic_gguf(
            Path(tmp) / "Qwen4-Canary-A4B-Q4_K_XL.gguf",
            kvs=[
                ("general.architecture", model_registry.GGUF_TYPE_STRING, "qwen4moe"),
                ("general.name", model_registry.GGUF_TYPE_STRING, "Qwen4-Canary-A4B"),
                ("qwen4moe.block_count", model_registry.GGUF_TYPE_UINT32, 48),
                ("qwen4moe.context_length", model_registry.GGUF_TYPE_UINT32, 262144),
                ("qwen4moe.embedding_length", model_registry.GGUF_TYPE_UINT32, 2048),
                ("qwen4moe.expert_count", model_registry.GGUF_TYPE_UINT32, 128),
                ("qwen4moe.expert_used_count", model_registry.GGUF_TYPE_UINT32, 8),
                ("qwen4moe.ssm.state_size", model_registry.GGUF_TYPE_UINT32, 128),
                ("qwen4moe.full_attention_interval", model_registry.GGUF_TYPE_UINT32, 4),
                (
                    "tokenizer.ggml.scores",
                    model_registry.GGUF_TYPE_ARRAY,
                    (model_registry.GGUF_TYPE_FLOAT32, [0.1] * 80),
                ),
            ],
            tensors=[
                ("token_embd.weight", [2048, 151936], 12),
                ("blk.0.ssm_conv1d.weight", [4, 4096], 0),
                ("blk.0.ffn_gate_exps.weight", [512, 2048, 128], 12),
                ("blk.40.nextn.eh_proj.weight", [2048, 4096], 12),
            ],
        )

        info = model_registry.inspect_gguf_header(gguf_path)
        assert info["gguf_version"] == 3, info
        assert info["architecture"] == "qwen4moe", info
        assert info["arch_family"] == "moe_hybrid_ssm", info
        assert info["block_count"] == 48, info
        assert info["context_length"] == 262144, info
        assert info["expert_count"] == 128, info
        assert info["expert_used_count"] == 8, info
        assert info["is_moe"] is True, info
        assert info["is_hybrid_ssm"] is True, info
        assert info["has_mtp_head"] is True, info
        assert "blk.40.nextn.eh_proj.weight" in info["mtp_tensors"], info

        flags = model_registry.derive_llama_flags(info, vram_gb=4.0, ram_gb=27.0)
        assert _flag_value(flags, "--n-gpu-layers") == "99", flags
        assert "--cpu-moe" in flags, flags
        assert _flag_value(flags, "--spec-type") == "draft-mtp", flags
        assert _flag_value(flags, "--spec-draft-n-max") == "2", flags
        assert _flag_value(flags, "--spec-draft-n-min") == "1", flags
        assert _flag_value(flags, "--flash-attn") == "on", flags
        assert _flag_value(flags, "--cache-type-k") == "q8_0", flags
        assert _flag_value(flags, "--cache-type-v") == "q8_0", flags
        assert "--cache-reuse" not in flags, flags

        # Dense pure-transformer fixture should emit --cache-reuse and NOT --cpu-moe / draft-mtp
        dense_path = _write_synthetic_gguf(
            Path(tmp) / "dense-3b-q4.gguf",
            kvs=[
                ("general.architecture", model_registry.GGUF_TYPE_STRING, "qwen2"),
                ("qwen2.block_count", model_registry.GGUF_TYPE_UINT32, 36),
                ("qwen2.context_length", model_registry.GGUF_TYPE_UINT32, 32768),
            ],
            tensors=[("blk.0.attn_q.weight", [2048, 2048], 12)],
        )
        dense_info = model_registry.inspect_gguf_header(dense_path)
        assert dense_info["arch_family"] == "dense_transformer", dense_info
        assert dense_info["is_moe"] is False and dense_info["is_hybrid_ssm"] is False
        assert dense_info["has_mtp_head"] is False
        dense_flags = model_registry.derive_llama_flags(dense_info, vram_gb=4.0, ram_gb=27.0)
        assert "--cpu-moe" not in dense_flags, dense_flags
        assert _flag_value(dense_flags, "--spec-type") != "draft-mtp", dense_flags
        assert _flag_value(dense_flags, "--cache-reuse") == "256", dense_flags

        # Invalid magic must fail closed
        bad_path = Path(tmp) / "corrupt.gguf"
        bad_path.write_bytes(b"NOPE" + b"\x00" * 32)
        try:
            model_registry.inspect_gguf_header(bad_path)
            raise AssertionError("expected ValueError on bad GGUF magic")
        except ValueError:
            pass


def test_real_qwen36_gguf_if_present() -> None:
    if not REAL_QWEN36_GGUF.is_file() or not os.access(REAL_QWEN36_GGUF, os.R_OK):
        print(f"SKIP real Qwen3.6 GGUF check (not readable on host: {REAL_QWEN36_GGUF})")
        return
    info = model_registry.inspect_gguf_header(REAL_QWEN36_GGUF)
    assert info["gguf_version"] in (2, 3), info
    assert info["architecture"] == "qwen35moe", info
    assert info["arch_family"] == "moe_hybrid_ssm", info
    assert info["is_moe"] is True, info
    assert (info["expert_count"] or 0) >= 128, info
    assert info["is_hybrid_ssm"] is True, info
    assert info["has_mtp_head"] is True, info
    assert info["mtp_tensor_count"] >= 1, info
    flags = model_registry.derive_llama_flags(info, vram_gb=4.0, ram_gb=27.0)
    assert _flag_value(flags, "--n-gpu-layers") == "99", flags
    assert "--cpu-moe" in flags, flags
    assert _flag_value(flags, "--spec-type") == "draft-mtp", flags
    assert "--cache-reuse" not in flags, flags


def test_capability_registry_ssot_schema() -> None:
    reg = model_registry.load_capability_registry(repo_root=ROOT)
    slots = reg["slots"]
    expected_slots = {
        "local-flagship",
        "local-fast",
        "local-embed",
        "remote-architect",
        "remote-implementer",
        "remote-reviewer",
        "remote-fast",
    }
    assert expected_slots <= set(slots.keys()), sorted(slots.keys())

    flagship = slots["local-flagship"]
    assert flagship["gguf_file"] == "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
    assert flagship["arch_family"] == "moe_hybrid_ssm"
    assert flagship["has_mtp_head"] is True
    assert flagship["is_hybrid_ssm"] is True
    assert "--cpu-moe" in flagship["recommended_flags"]
    assert "draft-mtp" in flagship["recommended_flags"]
    assert "--cache-reuse" not in flagship["recommended_flags"]

    fast = slots["local-fast"]
    assert fast["gguf_file"] == "qwen2.5-1.5b-instruct-q6_k.gguf"
    assert fast["supports_fim"] is True
    assert fast.get("upgrade_candidate")

    embed = slots["local-embed"]
    assert embed["gguf_file"] == "embed-bge-m3-Q8_0.gguf"
    assert embed["dimensions"] == 1024
    assert embed["supports_rerank"] is False

    for remote_slot in ("remote-architect", "remote-implementer", "remote-reviewer", "remote-fast"):
        cfg = slots[remote_slot]
        assert cfg.get("provider_adapter"), (remote_slot, cfg)
        assert isinstance(cfg.get("min_context_k"), int) and cfg["min_context_k"] >= 100, (remote_slot, cfg)


def test_aq_model_adopt_cli_inspect_plan_and_apply_gate() -> None:
    cli = ROOT / "scripts" / "ai" / "aq-model-adopt"
    assert cli.is_file() and os.access(cli, os.X_OK), "aq-model-adopt must be executable"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        gguf_path = _write_synthetic_gguf(
            tmp_dir / "DeepSeek-V4-Lite-Q4_K_M.gguf",
            kvs=[
                ("general.architecture", model_registry.GGUF_TYPE_STRING, "deepseek4"),
                ("general.name", model_registry.GGUF_TYPE_STRING, "DeepSeek-V4-Lite"),
                ("deepseek4.block_count", model_registry.GGUF_TYPE_UINT32, 32),
                ("deepseek4.context_length", model_registry.GGUF_TYPE_UINT32, 131072),
                ("deepseek4.expert_count", model_registry.GGUF_TYPE_UINT32, 64),
                ("deepseek4.expert_used_count", model_registry.GGUF_TYPE_UINT32, 6),
                ("deepseek4.ssm.state_size", model_registry.GGUF_TYPE_UINT32, 64),
            ],
            tensors=[
                ("blk.31.nextn.eh_proj.weight", [1024, 1024], 12),
                ("blk.0.ssm_a", [16], 0),
            ],
        )

        # 1. inspect --json
        proc = subprocess.run(
            [sys.executable, str(cli), "inspect", str(gguf_path), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        insp = json.loads(proc.stdout)
        assert len(insp["sha256"]) == 64, insp
        assert "--cpu-moe" in insp["recommended_flags"]
        assert "draft-mtp" in insp["recommended_flags"]
        assert "--cache-reuse" in insp["forbidden_flags"]

        # 2. plan --dry-run --json (must NOT mutate temp registry)
        tmp_reg = tmp_dir / "model-registry.json"
        original_reg_text = (ROOT / "config" / "model-registry.json").read_text(encoding="utf-8")
        tmp_reg.write_text(original_reg_text, encoding="utf-8")

        proc_plan = subprocess.run(
            [
                sys.executable,
                str(cli),
                "plan",
                "--slot",
                "local-flagship",
                "--gguf",
                str(gguf_path),
                "--registry",
                str(tmp_reg),
                "--dry-run",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_plan.returncode == 0, proc_plan.stderr
        plan_out = json.loads(proc_plan.stdout)
        assert plan_out["applied"] is False
        assert plan_out["canary_plan"]["live_symlinks_mutated"] is False
        assert plan_out["registry_patch"]["proposed"]["gguf_file"] == "DeepSeek-V4-Lite-Q4_K_M.gguf"
        assert tmp_reg.read_text(encoding="utf-8") == original_reg_text

        # 3. plan --apply WITHOUT --canary-receipt must fail closed (rc=2)
        proc_fail = subprocess.run(
            [
                sys.executable,
                str(cli),
                "plan",
                "--slot",
                "local-flagship",
                "--gguf",
                str(gguf_path),
                "--registry",
                str(tmp_reg),
                "--apply",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_fail.returncode == 2, (proc_fail.returncode, proc_fail.stdout, proc_fail.stderr)
        assert tmp_reg.read_text(encoding="utf-8") == original_reg_text

        # 4a. plan --slot local-fast must NOT fall back to flagship active.gguf symlink
        proc_fast_plan = subprocess.run(
            [
                sys.executable,
                str(cli),
                "plan",
                "--slot",
                "local-fast",
                "--gguf",
                str(gguf_path),
                "--registry",
                str(tmp_reg),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_fast_plan.returncode == 0, proc_fast_plan.stderr
        fast_plan = json.loads(proc_fast_plan.stdout)
        assert fast_plan["canary_plan"]["symlink_configured"] is False, fast_plan["canary_plan"]
        assert "active.gguf" not in json.dumps(fast_plan["canary_plan"]), fast_plan["canary_plan"]

        # 4b. plan --apply WITH mismatched slot or missing vm_swap_mib fails closed (exit 2)
        bad_receipt = tmp_dir / "bench-bad.json"
        bad_receipt.write_text(
            json.dumps(
                {
                    "status": "ok",
                    "slot": "local-fast",
                    "props": {"model_path": "/var/lib/llama-cpp/models/other.gguf"},
                    "summary": {
                        "all_prompts_ok": True,
                        "json_valid": True,
                        "avg_predicted_per_second": 14.2,
                    },
                    "process_memory": {},
                }
            ),
            encoding="utf-8",
        )
        proc_bad = subprocess.run(
            [
                sys.executable,
                str(cli),
                "plan",
                "--slot",
                "local-flagship",
                "--gguf",
                str(gguf_path),
                "--registry",
                str(tmp_reg),
                "--apply",
                "--canary-receipt",
                str(bad_receipt),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_bad.returncode == 2, (proc_bad.returncode, proc_bad.stdout)
        bad_out = json.loads(proc_bad.stdout)
        assert bad_out["applied"] is False
        assert len(bad_out["canary_failures"]) >= 3, bad_out["canary_failures"]

        # 4b-ii. symlink-served receipt pointing at OLD model (active.gguf -> Qwen3.6) must FAIL CLOSED
        stale_symlink_receipt = tmp_dir / "bench-stale-symlink.json"
        stale_symlink_receipt.write_text(
            json.dumps(
                {
                    "status": "ok",
                    "slot": "local-flagship",
                    "props": {
                        "model_path": "/var/lib/llama-cpp/models/active.gguf",
                        "model_realpath": "/var/lib/llama-cpp/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf",
                    },
                    "summary": {
                        "all_prompts_ok": True,
                        "json_valid": True,
                        "avg_predicted_per_second": 14.2,
                    },
                    "process_memory": {"vm_swap_mib": 0.0},
                }
            ),
            encoding="utf-8",
        )
        proc_stale = subprocess.run(
            [
                sys.executable,
                str(cli),
                "plan",
                "--slot",
                "local-flagship",
                "--gguf",
                str(gguf_path),
                "--registry",
                str(tmp_reg),
                "--apply",
                "--canary-receipt",
                str(stale_symlink_receipt),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_stale.returncode == 2, (proc_stale.returncode, proc_stale.stdout)
        stale_out = json.loads(proc_stale.stdout)
        assert stale_out["applied"] is False
        assert any("does not match candidate" in r for r in stale_out["canary_failures"]), stale_out["canary_failures"]

        # 4b-iii. symlink-served receipt WITHOUT model_realpath must also FAIL CLOSED
        unresolved_symlink_receipt = tmp_dir / "bench-unresolved-symlink.json"
        unresolved_symlink_receipt.write_text(
            json.dumps(
                {
                    "status": "ok",
                    "slot": "local-flagship",
                    "props": {"model_path": "/var/lib/llama-cpp/models/active.gguf"},
                    "summary": {
                        "all_prompts_ok": True,
                        "json_valid": True,
                        "avg_predicted_per_second": 14.2,
                    },
                    "process_memory": {"vm_swap_mib": 0.0},
                }
            ),
            encoding="utf-8",
        )
        proc_unres = subprocess.run(
            [
                sys.executable,
                str(cli),
                "plan",
                "--slot",
                "local-flagship",
                "--gguf",
                str(gguf_path),
                "--registry",
                str(tmp_reg),
                "--apply",
                "--canary-receipt",
                str(unresolved_symlink_receipt),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_unres.returncode == 2, (proc_unres.returncode, proc_unres.stdout)
        unres_out = json.loads(proc_unres.stdout)
        assert unres_out["applied"] is False
        assert any("without props.model_realpath" in r for r in unres_out["canary_failures"]), unres_out["canary_failures"]

        # 4c. plan --apply WITH passing symlink-served --canary-receipt (model_realpath matches candidate) updates temp registry cleanly
        canary_receipt = tmp_dir / "bench-pass.json"
        canary_receipt.write_text(
            json.dumps(
                {
                    "status": "ok",
                    "slot": "local-flagship",
                    "props": {
                        "model_path": "/var/lib/llama-cpp/models/active.gguf",
                        "model_realpath": "/var/lib/llama-cpp/models/DeepSeek-V4-Lite-Q4_K_M.gguf",
                    },
                    "summary": {
                        "all_prompts_ok": True,
                        "json_valid": True,
                        "avg_predicted_per_second": 14.2,
                    },
                    "process_memory": {"vm_swap_mib": 128.0},
                }
            ),
            encoding="utf-8",
        )
        proc_apply = subprocess.run(
            [
                sys.executable,
                str(cli),
                "plan",
                "--slot",
                "local-flagship",
                "--gguf",
                str(gguf_path),
                "--registry",
                str(tmp_reg),
                "--apply",
                "--canary-receipt",
                str(canary_receipt),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_apply.returncode == 0, (proc_apply.returncode, proc_apply.stdout, proc_apply.stderr)
        applied_out = json.loads(proc_apply.stdout)
        assert applied_out["applied"] is True
        reloaded = json.loads(tmp_reg.read_text(encoding="utf-8"))
        assert reloaded["slots"]["local-flagship"]["gguf_file"] == "DeepSeek-V4-Lite-Q4_K_M.gguf"

        # 5. slots --json
        proc_slots = subprocess.run(
            [sys.executable, str(cli), "slots", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_slots.returncode == 0, proc_slots.stderr
        slots_out = json.loads(proc_slots.stdout)
        assert "local-flagship" in slots_out["slots"]


def test_aq_model_bench_cli_and_mocked_http() -> None:
    cli = ROOT / "scripts" / "ai" / "aq-model-bench"
    assert cli.is_file() and os.access(cli, os.X_OK), "aq-model-bench must be executable"

    # 1. --help and --dry-run --json
    help_proc = subprocess.run([sys.executable, str(cli), "--help"], capture_output=True, text=True, check=False)
    assert help_proc.returncode == 0, help_proc.stderr
    assert "--dry-run" in help_proc.stdout and "--output" in help_proc.stdout

    dry_proc = subprocess.run(
        [sys.executable, str(cli), "--dry-run", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_proc.returncode == 0, dry_proc.stderr
    dry_data = json.loads(dry_proc.stdout)
    assert dry_data["mode"] == "dry_run"
    assert len(dry_data["prompts"]) == 2
    assert all(p["chat_template_kwargs"] == {"enable_thinking": False} for p in dry_data["prompts"])

    fast_dry = subprocess.run(
        [sys.executable, str(cli), "--slot", "local-fast", "--dry-run", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert fast_dry.returncode == 0, fast_dry.stderr
    fast_dry_data = json.loads(fast_dry.stdout)
    assert fast_dry_data["slot"] == "local-fast"
    assert ":8083" in fast_dry_data["target_url"], fast_dry_data["target_url"]

    # 2. Mocked live HTTP llama-server
    captured_payloads: list[dict[str, Any]] = []

    class _MockLlamaHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/props":
                body = json.dumps(
                    {
                        "build_info": "b13409-test",
                        "model_path": "/var/lib/llama-cpp/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf",
                        "total_slots": 1,
                        "default_generation_settings": {
                            "n_ctx": 8192,
                            "params": {"speculative.types": "draft-mtp"},
                        },
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/v1/embeddings":
                length = int(self.headers.get("Content-Length", "0"))
                _ = json.loads(self.rfile.read(length).decode("utf-8"))
                body = json.dumps({"data": [{"embedding": [0.1, 0.2, 0.3, 0.4]}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            if self.path == "/v1/chat/completions":
                length = int(self.headers.get("Content-Length", "0"))
                req_json = json.loads(self.rfile.read(length).decode("utf-8"))
                captured_payloads.append(req_json)
                if req_json.get("response_format", {}).get("type") == "json_object":
                    content = json.dumps(
                        {
                            "tool": "inspect_gguf_header",
                            "arguments": {"path": "/var/lib/llama-cpp/models/active.gguf"},
                            "confidence": 0.99,
                        }
                    )
                else:
                    content = "def fib(n: int) -> int:\n    a, b = 0, 1\n    for _ in range(n):\n        a, b = b, a + b\n    return a\n"
                body = json.dumps(
                    {
                        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
                        "timings": {
                            "prompt_n": 32,
                            "predicted_n": 28,
                            "prompt_per_second": 140.5,
                            "predicted_per_second": 18.25,
                            "draft_n": 20,
                            "draft_n_accepted": 14,
                        },
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/v1/embeddings":
                length = int(self.headers.get("Content-Length", "0"))
                _ = json.loads(self.rfile.read(length).decode("utf-8"))
                body = json.dumps({"data": [{"embedding": [0.1, 0.2, 0.3, 0.4]}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockLlamaHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            receipt_file = Path(tmp) / "bench-20261225T000000Z.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(cli),
                    "--url",
                    f"http://127.0.0.1:{port}",
                    "--output",
                    str(receipt_file),
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
            out = json.loads(proc.stdout)
            assert out["status"] == "ok", out
            assert out["props"]["build_info"] == "b13409-test"
            assert out["props"]["speculative_types"] == "draft-mtp"
            assert out["props"]["n_ctx"] == 8192
            assert out["summary"]["json_valid"] is True
            assert out["summary"]["all_prompts_ok"] is True
            assert out["summary"]["draft_n_total"] == 40
            assert out["summary"]["draft_n_accepted_total"] == 28
            assert out["summary"]["mtp_acceptance_rate"] == 0.7
            assert receipt_file.is_file()
            saved = json.loads(receipt_file.read_text(encoding="utf-8"))
            assert saved["summary"]["mtp_acceptance_rate"] == 0.7
            assert len(captured_payloads) == 2
            assert all(
                p.get("chat_template_kwargs") == {"enable_thinking": False}
                for p in captured_payloads
            )
            embed_proc = subprocess.run(
                [
                    sys.executable,
                    str(cli),
                    "--slot",
                    "local-embed",
                    "--url",
                    f"http://127.0.0.1:{port}",
                    "--no-save",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            assert embed_proc.returncode == 0, embed_proc.stderr
            embed_receipt = json.loads(embed_proc.stdout)
            assert embed_receipt["status"] == "ok", embed_receipt
            assert embed_receipt["summary"]["all_prompts_ok"] is True, embed_receipt
            assert embed_receipt["summary"]["embedding_dimensions"] == 4, embed_receipt
    finally:
        server.shutdown()
        server.server_close()

    # 3. Synthetic /proc memory sampler test (load module from aq-model-bench)
    loader = importlib.machinery.SourceFileLoader("aq_model_bench_mod", str(cli))
    spec = importlib.util.spec_from_loader("aq_model_bench_mod", loader)
    assert spec is not None and spec.loader is not None
    bench_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench_mod)

    with tempfile.TemporaryDirectory() as tmp:
        proc_dir = Path(tmp)
        p8081 = proc_dir / "1001"
        p8081.mkdir()
        (p8081 / "cmdline").write_bytes(b"/nix/store/x/bin/llama-server\x00--port\x008081\x00")
        (p8081 / "status").write_text("Name:\tllama-server\nVmRSS:\t512000 kB\nVmSwap:\t0 kB\n", encoding="utf-8")

        p8080 = proc_dir / "2002"
        p8080.mkdir()
        (p8080 / "cmdline").write_bytes(b"/nix/store/x/bin/llama-server\x00--port\x008080\x00")
        (p8080 / "status").write_text("Name:\tllama-server\nVmRSS:\t2048000 kB\nVmSwap:\t102400 kB\n", encoding="utf-8")

        mem = bench_mod.sample_llama_proc_memory(target_port=8080, proc_root=proc_dir)
        assert mem["pid"] == 2002 and mem["matched_port"] is True, mem
        assert mem["vm_rss_mib"] == 2000.0 and mem["vm_swap_mib"] == 100.0, mem


def _load_models_route() -> Any:
    """Import dashboard/backend/api/routes/models.py even if fastapi is not installed in bare Python."""
    mod_path = ROOT / "dashboard" / "backend" / "api" / "routes" / "models.py"
    stubs: dict[str, Any] = {}
    if importlib.util.find_spec("fastapi") is None:
        fastapi_mod = types.ModuleType("fastapi")
        responses_mod = types.ModuleType("fastapi.responses")

        class _DummyRouter:
            def get(self, *_a: Any, **_k: Any) -> Any:
                return lambda fn: fn

            def post(self, *_a: Any, **_k: Any) -> Any:
                return lambda fn: fn

            def delete(self, *_a: Any, **_k: Any) -> Any:
                return lambda fn: fn

        class _DummyHTTPException(Exception):
            def __init__(self, status_code: int, detail: str = "") -> None:
                super().__init__(detail)
                self.status_code = status_code
                self.detail = detail

        fastapi_mod.APIRouter = _DummyRouter  # type: ignore[attr-defined]
        fastapi_mod.HTTPException = _DummyHTTPException  # type: ignore[attr-defined]
        fastapi_mod.Request = object  # type: ignore[attr-defined]
        fastapi_mod.status = types.SimpleNamespace(HTTP_403_FORBIDDEN=403)  # type: ignore[attr-defined]
        responses_mod.StreamingResponse = object  # type: ignore[attr-defined]
        stubs["fastapi"] = fastapi_mod
        stubs["fastapi.responses"] = responses_mod

    prev: dict[str, Any] = {}
    for k, v in stubs.items():
        prev[k] = sys.modules.get(k)
        sys.modules[k] = v
    prev_model_registry = sys.modules.pop("model_registry", None)
    try:
        spec = importlib.util.spec_from_file_location("test_models_route_wave_a2", str(mod_path))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if prev_model_registry is not None:
            sys.modules["model_registry"] = prev_model_registry
        else:
            sys.modules.pop("model_registry", None)
        for k in stubs:
            if prev[k] is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev[k]


def test_dashboard_local_perf_enrichment() -> None:
    models_mod = _load_models_route()
    with tempfile.TemporaryDirectory() as tmp:
        bench_dir = Path(tmp)
        receipt = {
            "schema_version": "1.0",
            "timestamp": "2026-12-25T18:00:00+00:00",
            "slot": "local-flagship",
            "status": "ok",
            "summary": {
                "all_prompts_ok": True,
                "json_valid": True,
                "avg_predicted_per_second": 19.5,
                "mtp_acceptance_rate": 0.72,
            },
        }
        (bench_dir / "bench-20261225T180000Z.json").write_text(json.dumps(receipt), encoding="utf-8")

        orig_probe = models_mod._probe_llama_lane_sync
        orig_kv = models_mod._inspect_kv_cache_sync
        orig_env = os.environ.get("AI_BENCHMARK_DIR")
        os.environ["AI_BENCHMARK_DIR"] = str(bench_dir)
        models_mod._CAPABILITY_REGISTRY_STATE["mod"] = None
        models_mod._probe_llama_lane_sync = lambda url, unit: {
            "unit": unit,
            "base_url": url,
            "reachable": True,
            "speculative": "draft-mtp",
        }
        models_mod._inspect_kv_cache_sync = lambda kv_dir: {"dir": str(kv_dir), "exists": False}
        fake_req = types.SimpleNamespace(
            client=types.SimpleNamespace(host="127.0.0.1"),
            headers={},
            url=types.SimpleNamespace(path="/api/models/local-perf"),
            method="GET",
        )
        try:
            res = asyncio.run(models_mod.get_local_model_perf(fake_req))
        finally:
            models_mod._probe_llama_lane_sync = orig_probe
            models_mod._inspect_kv_cache_sync = orig_kv
            if orig_env is None:
                os.environ.pop("AI_BENCHMARK_DIR", None)
            else:
                os.environ["AI_BENCHMARK_DIR"] = orig_env

        assert "lanes" in res and "kv_cache" in res, res
        assert "registry_slots" in res and "latest_benchmark" in res, res
        assert "local-flagship" in res["registry_slots"], res["registry_slots"]
        assert "remote-architect" in res["registry_slots"], res["registry_slots"]
        assert res["latest_benchmark"] is not None, res
        assert res["latest_benchmark"]["summary"]["mtp_acceptance_rate"] == 0.72, res["latest_benchmark"]

        # Verify _inspect_kv_cache_sync traverses versioned kv-cache/<llamaPkg-basename>/ subdirectories
        kv_root = bench_dir / "kv-cache"
        ver_dir = kv_root / "hash-llama-cpp-13409"
        ver_dir.mkdir(parents=True)
        (ver_dir / "slot0.bin").write_bytes(b"kv-bytes")
        kv_info = models_mod._inspect_kv_cache_sync(kv_root)
        assert kv_info["exists"] is True and kv_info["readable"] is True, kv_info
        assert kv_info["file_count"] == 1, kv_info
        assert kv_info["files"][0]["name"] == "hash-llama-cpp-13409/slot0.bin", kv_info


def test_hardened_systemd_no_tmp_import_and_store_registry_resolution() -> None:
    """Verify model_registry imports when tempfile.gettempdir() raises FileNotFoundError."""
    import importlib.util

    orig_gettempdir = tempfile.gettempdir
    try:
        tempfile.gettempdir = lambda: (_ for _ in ()).throw(FileNotFoundError("No usable temporary directory"))
        spec = importlib.util.spec_from_file_location(
            "aq_model_registry_hardened_test",
            str(ROOT / "scripts" / "ai" / "lib" / "model_registry.py"),
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert mod.FALLBACK_BENCHMARK_DIR.endswith("benchmarks"), mod.FALLBACK_BENCHMARK_DIR
        resolved = mod.resolve_registry_path(repo_root=None)
        assert resolved.is_file() and resolved.name == "model-registry.json", resolved
        summary = mod.summarize_registry_for_dashboard(repo_root=None)
        assert len(summary["registry_slots"]) >= 7, summary["registry_slots"]
    finally:
        tempfile.gettempdir = orig_gettempdir


def main() -> int:
    tests = [
        test_synthetic_gguf_moe_hybrid_ssm_mtp_and_flags,
        test_real_qwen36_gguf_if_present,
        test_capability_registry_ssot_schema,
        test_aq_model_adopt_cli_inspect_plan_and_apply_gate,
        test_aq_model_bench_cli_and_mocked_http,
        test_dashboard_local_perf_enrichment,
        test_hardened_systemd_no_tmp_import_and_store_registry_resolution,
    ]
    failures = 0
    for fn in tests:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as exc:
            failures += 1
            print(f"FAIL {fn.__name__}: {exc}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
