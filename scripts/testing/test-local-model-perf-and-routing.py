#!/usr/bin/env python3
"""Tests for Local Model Performance, KV-Cache Warmup, Dual-Tier LiteLLM Routing & Telemetry."""
from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "ai-stack" / "mcp-servers"))

from shared.llm_config import (
    build_litellm_headers,
    build_llama_payload,
    canonical_system_prefix,
    resolve_local_tier,
)


def _load_aq_llama_warm():
    script_path = REPO_ROOT / "scripts" / "ai" / "aq-llama-warm"
    loader = importlib.machinery.SourceFileLoader("aq_llama_warm", str(script_path))
    spec = importlib.util.spec_from_loader("aq_llama_warm", loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestLocalModelPerfAndRouting(unittest.TestCase):
    def test_build_llama_payload_disables_thinking(self) -> None:
        payload = build_llama_payload(
            [{"role": "user", "content": "ping"}],
            max_tokens=16,
            temperature=0.0,
            task_type="lookup",
        )
        self.assertIn("chat_template_kwargs", payload)
        self.assertIs(payload["chat_template_kwargs"]["enable_thinking"], False)
        self.assertTrue(payload["cache_prompt"])

    def test_build_litellm_headers_no_hardcoded_secret(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            key_path = Path(td) / "master.key"
            key_path.write_text("sk-test-ephemeral-key-1234\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("LITELLM_API_KEY", None)
                os.environ.pop("LITELLM_MASTER_KEY", None)
                headers = build_litellm_headers(key_file=str(key_path), caller="unit-test")
                self.assertEqual(headers["Authorization"], "Bearer sk-test-ephemeral-key-1234")
                self.assertIn("traceparent", headers)
                self.assertEqual(headers["X-Ouros-Caller"], "unit-test")

            missing_path = str(Path(td) / "does-not-exist.key")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("LITELLM_API_KEY", None)
                os.environ.pop("LITELLM_MASTER_KEY", None)
                os.environ.pop("LITELLM_KEY_FILE", None)
                with mock.patch("shared.llm_config._LITELLM_DEFAULT_KEY_PATHS", ()):
                    headers_no_key = build_litellm_headers(key_file=missing_path)
                    self.assertNotIn("Authorization", headers_no_key)

    def test_resolve_local_tier_fast_and_deep(self) -> None:
        # Direct fast tier when small-resident is reachable and no LiteLLM key
        with mock.patch("shared.llm_config._is_endpoint_reachable", return_value=True):
            fast_direct = resolve_local_tier(
                "fast",
                use_litellm=False,
                small_resident_url="http://127.0.0.1:8083",
                llama_url="http://127.0.0.1:8080",
            )
            self.assertEqual(fast_direct["tier"], "fast")
            self.assertEqual(fast_direct["model"], "local-fast")
            self.assertEqual(fast_direct["base_url"], "http://127.0.0.1:8083")
            self.assertFalse(fast_direct["via_litellm"])
            self.assertFalse(fast_direct["fallback_used"])

            deep_direct = resolve_local_tier(
                "deep",
                use_litellm=False,
                llama_url="http://127.0.0.1:8080",
            )
            self.assertEqual(deep_direct["tier"], "deep")
            self.assertEqual(deep_direct["model"], "local-default")
            self.assertEqual(deep_direct["base_url"], "http://127.0.0.1:8080")
            self.assertFalse(deep_direct["via_litellm"])

            # Via LiteLLM when explicitly enabled + reachable + key provided
            fast_litellm = resolve_local_tier(
                "fast",
                use_litellm=True,
                litellm_url="http://127.0.0.1:4000",
                api_key="sk-test-token",
            )
            self.assertTrue(fast_litellm["via_litellm"])
            self.assertEqual(fast_litellm["model"], "local-fast")
            self.assertEqual(fast_litellm["base_url"], "http://127.0.0.1:4000")
            self.assertEqual(fast_litellm["headers"]["Authorization"], "Bearer sk-test-token")

        # Fallback from fast -> deep when small-resident is unreachable
        with mock.patch("shared.llm_config._is_endpoint_reachable", return_value=False):
            fast_fallback = resolve_local_tier(
                "fast",
                use_litellm=False,
                small_resident_url="http://127.0.0.1:8083",
                llama_url="http://127.0.0.1:8080",
                check_reachable=True,
            )
            self.assertTrue(fast_fallback["fallback_used"])
            self.assertEqual(fast_fallback["base_url"], "http://127.0.0.1:8080")
            self.assertEqual(fast_fallback["model"], "local-default")

        with self.assertRaises(ValueError):
            resolve_local_tier("invalid-tier")

    def test_aq_llama_warm_prefix_matches_real_callers(self) -> None:
        mod = _load_aq_llama_warm()
        grounding_file = str(REPO_ROOT / "config" / "local-agent-grounding-micro.md")
        sys.path.insert(0, str(REPO_ROOT / "scripts" / "ai" / "lib"))
        import dispatch  # type: ignore[import-not-found]

        with mock.patch.dict(
            os.environ,
            {"HARNESS_GROUNDING_FILE": grounding_file},
            clear=False,
        ):
            os.environ.pop("AI_LOCAL_MODEL_ID", None)
            warm_payload = mod.build_warmup_payload(max_tokens=1)
            # Assemble exact DirectRunner messages (scripts/ai/lib/dispatch.py:602-610)
            with mock.patch.object(dispatch, "_GROUNDING_FILE", Path(grounding_file)):
                direct_msgs = dispatch._prepend_grounding([], None)
            direct_msgs.append({"role": "user", "content": "Hello"})
            real_payload = build_llama_payload(
                direct_msgs,
                max_tokens=256,
                task_type="code",
            )
            self.assertEqual(warm_payload["messages"][0]["role"], "system")
            self.assertEqual(real_payload["messages"][0]["role"], "system")
            self.assertEqual(warm_payload["messages"][0]["content"], real_payload["messages"][0]["content"])
            self.assertIn(canonical_system_prefix(), warm_payload["messages"][0]["content"])
            self.assertGreater(len(warm_payload["messages"][0]["content"]), 1000)
            fname = mod.default_kv_filename()
            self.assertTrue(fname.startswith("ouros-system-prefix-"))
            self.assertTrue(fname.endswith(".bin"))

    def test_aq_llama_warm_dry_run_cli(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "ai" / "aq-llama-warm"), "--dry-run", "--bench", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["dry_run"])
        self.assertTrue(data["filename"].startswith("ouros-system-prefix-"))
        self.assertTrue(data["filename"].endswith(".bin"))
        warm_payload = data["planned"]["warmup_payload"]
        self.assertIs(warm_payload["chat_template_kwargs"]["enable_thinking"], False)
        self.assertEqual(warm_payload["max_tokens"], 1)
        self.assertIn("/slots/0?action=save", data["planned"]["save_url"])

    def test_aq_llama_warm_mocked_save_and_bench(self) -> None:
        calls: list[tuple[str, dict]] = []

        class _MockLlamaHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8") if length else "{}"
                body = json.loads(raw)
                calls.append((self.path, body))
                if self.path.startswith("/v1/chat/completions"):
                    resp = {
                        "choices": [{"message": {"content": "OK"}}],
                        "timings": {
                            "prompt_per_second": 42.5,
                            "predicted_per_second": 6.4,
                            "cache_n": 64,
                        },
                    }
                elif self.path.startswith("/slots/0?action=save"):
                    resp = {"n_saved": 64, "filename": body.get("filename")}
                elif self.path.startswith("/slots/0?action=restore"):
                    resp = {"n_restored": 64, "filename": body.get("filename")}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                encoded = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, format: str, *args: object) -> None:
                return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockLlamaHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            mod = _load_aq_llama_warm()
            out = mod.run_warm(
                base_url=f"http://127.0.0.1:{port}",
                slot=0,
                filename="ouros-system-prefix.bin",
                do_restore=False,
                do_bench=True,
                dry_run=False,
                timeout=5.0,
            )
            self.assertTrue(out["ok"])
            self.assertTrue(out["kv_saved"])
            self.assertEqual(out["prompt_tps"], 42.5)
            self.assertEqual(out["gen_tps"], 6.4)
            self.assertEqual(out["cache_n"], 64)
            paths = [p for p, _ in calls]
            self.assertIn("/v1/chat/completions", paths)
            self.assertIn("/slots/0?action=save", paths)
            # Verify enable_thinking=False was sent in every chat completion
            for path, body in calls:
                if path == "/v1/chat/completions":
                    self.assertIs(body["chat_template_kwargs"]["enable_thinking"], False)
            # Also verify --restore-first restores saved slot without re-warming
            calls.clear()
            out_restore = mod.run_warm(
                base_url=f"http://127.0.0.1:{port}",
                slot=0,
                filename="ouros-system-prefix.bin",
                do_restore=False,
                restore_first=True,
                do_bench=False,
                dry_run=False,
                timeout=5.0,
            )
            self.assertTrue(out_restore["kv_restored"])
            self.assertEqual(out_restore["restore_tokens"], 64)
            self.assertEqual([p for p, _ in calls], ["/slots/0?action=restore"])
        finally:
            server.shutdown()
            server.server_close()

    def test_nix_config_assertions(self) -> None:
        litellm_nix = (REPO_ROOT / "nix" / "modules" / "services" / "litellm.nix").read_text(encoding="utf-8")
        self.assertIn('model_name = "local-fast";', litellm_nix)
        self.assertIn("config.mySystem.aiStack.smallResident.enable", litellm_nix)
        self.assertIn("config.mySystem.aiStack.smallResident.port", litellm_nix)
        self.assertIn('{"local-fast" = ["local-default"];}', litellm_nix)
        self.assertIn('model_name = "local-default";', litellm_nix)

        ai_stack_nix = (REPO_ROOT / "nix" / "modules" / "roles" / "ai-stack.nix").read_text(encoding="utf-8")
        self.assertIn("systemd.services.llama-cpp-kv-warm", ai_stack_nix)
        self.assertIn('CPUSchedulingPolicy = "idle";', ai_stack_nix)
        self.assertIn('IOSchedulingClass = "idle";', ai_stack_nix)
        self.assertIn("Nice = 19;", ai_stack_nix)
        self.assertIn("effectiveLlamaSpecType", ai_stack_nix)
        self.assertIn('"ngram-mod"', ai_stack_nix)

        branding_nix = (REPO_ROOT / "nix" / "modules" / "core" / "ouros-branding.nix").read_text(encoding="utf-8")
        self.assertIn("aq-llama-warm", branding_nix)

        facts_nix = (REPO_ROOT / "nix" / "hosts" / "hyperd" / "facts.nix").read_text(encoding="utf-8")
        self.assertIn('llamaCpp.specType = "ngram-mod";', facts_nix)

        models_py = (REPO_ROOT / "dashboard" / "backend" / "api" / "routes" / "models.py").read_text(encoding="utf-8")
        self.assertIn('@router.get("/models/local-perf")', models_py)
        # Ensure /models/local-perf is registered BEFORE /models/{model_id}
        self.assertLess(
            models_py.index('@router.get("/models/local-perf")'),
            models_py.index('@router.get("/models/{model_id}")'),
        )


if __name__ == "__main__":
    unittest.main()
