#!/usr/bin/env python3
"""Unit tests for aq-lora-manager and aq-inference-sweep (no live server required)."""
from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
LORA_SCRIPT = REPO_ROOT / "scripts" / "ai" / "aq-lora-manager"
SWEEP_SCRIPT = REPO_ROOT / "scripts" / "ai" / "aq-inference-sweep"
REGISTRY_PATH = REPO_ROOT / "config" / "model-registry.json"


def _load_script_module(name: str, path: Path) -> Any:
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


lora_mod = _load_script_module("aq_lora_manager", LORA_SCRIPT)
sweep_mod = _load_script_module("aq_inference_sweep", SWEEP_SCRIPT)


class _MockLlamaHandler(http.server.BaseHTTPRequestHandler):
    state: dict[str, Any] = {}

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, code: int, payload: Any) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_text(self, code: int, text: str) -> None:
        raw = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/lora-adapters":
            self._send_json(200, self.state.get("lora_adapters", []))
        elif self.path == "/health":
            self._send_json(200, {"status": "ok"})
        elif self.path == "/props":
            self._send_json(
                200,
                {
                    "total_slots": 1,
                    "default_generation_settings": {"n_ctx": 8192},
                },
            )
        elif self.path == "/metrics":
            metrics_text = (
                "# HELP llamacpp:predicted_tokens_seconds Average generation throughput\n"
                "llamacpp:predicted_tokens_seconds 9.42\n"
                "llamacpp:prompt_tokens_seconds 41.8\n"
                "llamacpp:draft_n_accepted 48\n"
                "llamacpp:draft_n 64\n"
            )
            self._send_text(200, metrics_text)
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8") if length else ""
        parsed = json.loads(body) if body else None

        if self.path == "/lora-adapters":
            self.state.setdefault("posts", []).append(parsed)
            self._send_json(200, {"applied": parsed})
        elif self.path == "/v1/chat/completions":
            self.state.setdefault("completions", []).append(parsed)
            self._send_json(
                200,
                {
                    "id": "chatcmpl-test",
                    "choices": [{"message": {"role": "assistant", "content": "1. Enable flash-attn."}}],
                    "usage": {"prompt_tokens": 24, "completion_tokens": 64, "total_tokens": 88},
                    "timings": {
                        "predicted_n": 64,
                        "predicted_per_second": 9.42,
                        "prompt_per_second": 41.8,
                        "draft_n": 64,
                        "draft_n_accepted": 48,
                    },
                },
            )
        else:
            self._send_json(404, {"error": "not found"})


class TestLoraManager(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.lora_dir = Path(self.tmpdir.name) / "loras"
        self.lora_dir.mkdir()
        (self.lora_dir / "coding-v1.gguf").write_bytes(b"GGUF-mock-1")
        (self.lora_dir / "nix-ops-v2.gguf").write_bytes(b"GGUF-mock-22")
        (self.lora_dir / "README.txt").write_text("ignore me", encoding="utf-8")

        _MockLlamaHandler.state = {
            "lora_adapters": [
                {"id": 0, "path": str((self.lora_dir / "coding-v1.gguf").resolve()), "scale": 0.75},
            ],
            "posts": [],
            "completions": [],
        }
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockLlamaHandler)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmpdir.cleanup()

    def test_status_parses_loaded_and_available_adapters(self) -> None:
        status = lora_mod.get_lora_status(self.base_url, self.lora_dir)
        self.assertTrue(status["server_reachable"])
        self.assertEqual(status["loaded_count"], 1)
        self.assertEqual(status["active_count"], 1)
        self.assertEqual(status["available_count"], 2)

        by_name = {item["name"]: item for item in status["available_adapters"]}
        self.assertIn("coding-v1.gguf", by_name)
        self.assertIn("nix-ops-v2.gguf", by_name)
        self.assertNotIn("README.txt", by_name)

        self.assertTrue(by_name["coding-v1.gguf"]["loaded"])
        self.assertTrue(by_name["coding-v1.gguf"]["active"])
        self.assertEqual(by_name["coding-v1.gguf"]["adapter_id"], 0)
        self.assertAlmostEqual(by_name["coding-v1.gguf"]["scale"], 0.75)

        self.assertFalse(by_name["nix-ops-v2.gguf"]["loaded"])
        self.assertIsNone(by_name["nix-ops-v2.gguf"]["adapter_id"])

    def test_scale_bounds_validation(self) -> None:
        self.assertEqual(lora_mod.validate_scale(0.0), 0.0)
        self.assertEqual(lora_mod.validate_scale(1.25), 1.25)
        self.assertEqual(lora_mod.validate_scale(2.0), 2.0)

        for invalid in (-0.01, 2.01, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                lora_mod.validate_scale(invalid)

        with self.assertRaises(ValueError):
            lora_mod.validate_adapter_id(-1)

    def test_apply_dry_run_sends_no_http_request(self) -> None:
        result = lora_mod.apply_lora_adapter(self.base_url, adapter_id=0, scale=1.5, dry_run=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["payload"], [{"id": 0, "scale": 1.5}])
        self.assertEqual(_MockLlamaHandler.state["posts"], [])

    def test_apply_live_posts_expected_payload(self) -> None:
        result = lora_mod.apply_lora_adapter(self.base_url, adapter_id=0, scale=0.85, dry_run=False)
        self.assertTrue(result["ok"])
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(_MockLlamaHandler.state["posts"], [[{"id": 0, "scale": 0.85}]])

    def test_export_dpo_and_secret_scrubbing(self) -> None:
        fake_bearer = "Bearer " + "eyJhbGciOi" + "TestToken1234567890"
        fake_sk = "sk-" + "liveTestKey" + "0123456789abcdef"
        fake_ghp = "ghp_" + "A1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6Q7R8"
        fake_kv = "api_key=" + "superSecretValue12345"

        trajectories = [
            {
                "id": "traj-win-1",
                "verified": True,
                "system": "You are a NixOS assistant.",
                "prompt": f"Curl with {fake_bearer} and {fake_kv}",
                "chosen": f"Use sops-nix instead of {fake_sk} or {fake_ghp}.",
                "rejected": f"Hardcode {fake_sk} in nix.",
                "metadata": {"source": "golden", "note": f"leaked {fake_ghp}"},
            },
            {
                "id": "traj-fail-2",
                "verified": False,
                "prompt": "Broken trajectory",
                "chosen": "Should be skipped",
                "rejected": "Bad",
            },
        ]

        in_path = Path(self.tmpdir.name) / "trajectories.jsonl"
        out_path = Path(self.tmpdir.name) / "dpo_out.jsonl"
        in_path.write_text("\n".join(json.dumps(r) for r in trajectories) + "\n", encoding="utf-8")

        summary = lora_mod.export_dpo_dataset(in_path, out_path)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["input_records"], 2)
        self.assertEqual(summary["exported_records"], 1)
        self.assertEqual(summary["skipped_records"], 1)
        self.assertGreaterEqual(summary["secrets_scrubbed"], 6)

        lines = out_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        row = json.loads(lines[0])

        serialized = json.dumps(row)
        self.assertNotIn("TestToken1234567890", serialized)
        self.assertNotIn("liveTestKey", serialized)
        self.assertNotIn("A1B2C3D4E5F6G7H8", serialized)
        self.assertNotIn("superSecretValue12345", serialized)

        self.assertIn("Bearer [REDACTED]", row["prompt"])
        self.assertIn("[REDACTED_API_KEY]", row["chosen"])
        self.assertIn("[REDACTED_GITHUB_TOKEN]", row["chosen"])
        self.assertEqual(len(row["conversations"]), 3)
        self.assertEqual([c["from"] for c in row["conversations"]], ["system", "human", "gpt"])
        self.assertEqual(row["metadata"]["id"], "traj-win-1")


class TestInferenceSweep(unittest.TestCase):
    def test_plan_cli_json_matrix_and_kv_savings(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SWEEP_SCRIPT), "--plan", "--json"],
            capture_output=True,
            text=True,
            check=True,
        )
        plan = json.loads(proc.stdout)
        self.assertEqual(plan["mode"], "plan")
        self.assertEqual(plan["slot"], "local-flagship")
        self.assertEqual(plan["matrix_dimensions"]["mtp_draft_max"], [2, 3, 4])
        self.assertEqual(plan["matrix_dimensions"]["kv_cache_type"], ["q8_0", "q4_0"])
        self.assertEqual(plan["matrix_dimensions"]["total_profiles"], 6)

        profiles = plan["profiles"]
        self.assertEqual(len(profiles), 6)

        by_id = {p["profile_id"]: p for p in profiles}
        for mtp in (2, 3, 4):
            q8 = by_id[f"mtp{mtp}-kv-q8_0"]
            q4 = by_id[f"mtp{mtp}-kv-q4_0"]

            # Verify flags updated cleanly and forbidden --cache-reuse excluded
            for prof, kv in ((q8, "q8_0"), (q4, "q4_0")):
                flags = prof["llama_server_flags"]
                self.assertNotIn("--cache-reuse", flags)
                idx_mtp = flags.index("--spec-draft-n-max")
                self.assertEqual(flags[idx_mtp + 1], str(mtp))
                idx_k = flags.index("--cache-type-k")
                self.assertEqual(flags[idx_k + 1], kv)
                idx_v = flags.index("--cache-type-v")
                self.assertEqual(flags[idx_v + 1], kv)
                self.assertIn("mySystem.aiStack.llamaCpp.extraFlags", prof["nix_extra_flags_snippet"])

            # Verify KV memory savings math: q4_0 < q8_0 < f16
            self.assertGreater(q8["kv_cache_mib_fp16_baseline"], q8["kv_cache_mib_estimated"])
            self.assertGreater(q8["kv_cache_mib_estimated"], q4["kv_cache_mib_estimated"])
            self.assertGreater(q4["savings_vs_q8_0_mib"], 0.0)
            self.assertAlmostEqual(q4["savings_vs_q8_0_pct"], 47.06, delta=0.5)
            self.assertAlmostEqual(q8["savings_vs_fp16_pct"], 46.88, delta=0.5)
            self.assertAlmostEqual(q4["savings_vs_fp16_pct"], 71.88, delta=0.5)

    def test_prometheus_metrics_parser(self) -> None:
        sample = (
            "llamacpp:predicted_tokens_seconds 11.25\n"
            "llamacpp:prompt_tokens_seconds 52.0\n"
            "llamacpp:draft_n_accepted 30\n"
            "llamacpp:draft_n 40\n"
        )
        parsed = sweep_mod.parse_prometheus_metrics(sample)
        self.assertEqual(parsed["predicted_tokens_seconds"], 11.25)
        self.assertEqual(parsed["prompt_tokens_seconds"], 52.0)
        self.assertEqual(parsed["draft_accepted_ratio"], 0.75)

    def test_probe_live_against_mock_server_and_out_file(self) -> None:
        _MockLlamaHandler.state = {"lora_adapters": [], "posts": [], "completions": []}
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockLlamaHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                out_file = Path(tmpdir) / "sweep-probe.json"
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(SWEEP_SCRIPT),
                        "--probe-live",
                        "--url",
                        f"http://127.0.0.1:{port}",
                        "--out",
                        str(out_file),
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                report = json.loads(proc.stdout)
                self.assertTrue(report["ok"])
                self.assertEqual(report["probe"]["completion_tokens"], 64)
                self.assertEqual(report["metrics"]["predicted_tokens_seconds"], 9.42)
                self.assertEqual(report["metrics"]["prompt_tokens_seconds"], 41.8)
                self.assertEqual(report["metrics"]["draft_accepted_ratio"], 0.75)
                self.assertTrue(out_file.is_file())
                written = json.loads(out_file.read_text(encoding="utf-8"))
                self.assertEqual(written["metrics"]["draft_accepted_ratio"], 0.75)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
