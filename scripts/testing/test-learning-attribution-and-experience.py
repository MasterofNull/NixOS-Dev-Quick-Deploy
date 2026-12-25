#!/usr/bin/env python3
"""
scripts/testing/test-learning-attribution-and-experience.py

Bucket D Wave 2 unit tests for learning-attribution (LA-2..LA-4) and
experience-capture-20261119 (EC-C1, EC-C2, EC-M3) via OTel GenAI + OpenLineage.
"""
from __future__ import annotations

import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HC_DIR = REPO_ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
if str(HC_DIR) not in sys.path:
    sys.path.insert(0, str(HC_DIR))

from telemetry.otel_genai import (
    OPENLINEAGE_SCHEMA_URL,
    build_openlineage_learning_event,
    compute_experience_yield_card,
    emit_experience_yield_span,
    evaluate_learning_sink_gate,
)


class TestLearningAttributionAndExperience(unittest.TestCase):
    def test_la2_and_la3_openlineage_sink_gating(self) -> None:
        # Eligible verified positive observation -> learning sinks populated
        ok_ev = build_openlineage_learning_event(
            run_id="run-pos-1",
            job_name="hybrid.interaction",
            model="qwen3.6-35b",
            model_version="2026-12",
            role="implementer",
            outcome="success",
            verified=True,
            poisoned=False,
            input_tokens=500,
            output_tokens=200,
        )
        self.assertEqual(ok_ev["schemaURL"], OPENLINEAGE_SCHEMA_URL)
        self.assertEqual(ok_ev["eventType"], "COMPLETE")
        self.assertTrue(ok_ev["run"]["facets"]["genai_attribution"]["learning_eligible"])
        self.assertEqual(len(ok_ev["outputs"]), 3)

        # Poisoned output -> strictly blocked even on outcome=success
        poison_ev = build_openlineage_learning_event(
            run_id="run-poison-1",
            job_name="hybrid.interaction",
            model="qwen3.6-35b",
            outcome="success",
            verified=True,
            poisoned=True,
        )
        self.assertFalse(poison_ev["run"]["facets"]["genai_attribution"]["learning_eligible"])
        self.assertEqual(poison_ev["run"]["facets"]["genai_attribution"]["sink_gate_decision"], "blocked_poisoned_output")
        self.assertEqual(poison_ev["outputs"], [])

        # Unverified output -> strictly blocked
        unverified_ev = build_openlineage_learning_event(
            run_id="run-unver-1",
            job_name="hybrid.interaction",
            model="qwen3.6-35b",
            outcome="success",
            verified=False,
        )
        self.assertFalse(unverified_ev["run"]["facets"]["genai_attribution"]["learning_eligible"])
        self.assertEqual(unverified_ev["outputs"], [])

        # Non-agent & unknown attribution classes -> blocked
        for attr in ("infrastructure_error", "infeasible", "cancelled", "unknown"):
            gate = evaluate_learning_sink_gate(
                outcome="failure",
                attribution=attr,
                attribution_supplied=True,
                user_feedback=-1,
            )
            self.assertFalse(gate["learning_eligible"], f"{attr} must not be learning_eligible")

        # Verified agent_error + failure -> eligible negative feedback
        agent_err = evaluate_learning_sink_gate(
            outcome="failure",
            attribution="agent_error",
            attribution_supplied=True,
            user_feedback=-1,
            verified=True,
        )
        self.assertTrue(agent_err["learning_eligible"])
        self.assertTrue(agent_err["negative"])
        self.assertFalse(agent_err["positive"])

    def test_ec_c1_c2_otel_genai_experience_spool_and_receipt_join(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-exp-c1-") as tmp:
            spool = Path(tmp) / "experience.jsonl"
            res = emit_experience_yield_span(
                run_id="run-join-1",
                model="gpt-5.3-codex",
                model_version="2026-12-01",
                role="implementer",
                outcome="success",
                duration_ms=1450.5,
                input_tokens=1200,
                output_tokens=400,
                author_run_ids=["author-1", "author-1", "author-2"],
                reviewed_run_ids=["rev-1", "rev-1"],
                spool_path=spool,
                note="token=supersecret12345 Bearer eyJabc123",
            )
            self.assertTrue(res["otel"]["ok"])
            attrs = res["otel"]["attributes"]
            self.assertEqual(attrs["gen_ai.request.model"], "gpt-5.3-codex")
            self.assertEqual(attrs["aq.experience.model_version"], "2026-12-01")
            self.assertEqual(attrs["aq.experience.role"], "implementer")
            self.assertEqual(attrs["aq.experience.author_run_ids"], "author-1,author-2")
            self.assertEqual(attrs["aq.experience.reviewed_run_ids"], "rev-1")
            self.assertNotIn("supersecret12345", attrs["aq.experience.note"])
            self.assertNotIn("eyJabc123", attrs["aq.experience.note"])

            # Verify 0600 spool permissions and redacted JSONL line
            mode = stat.S_IMODE(spool.stat().st_mode)
            self.assertEqual(mode, 0o600)
            raw_line = spool.read_text(encoding="utf-8").strip()
            self.assertNotIn("supersecret12345", raw_line)
            parsed = json.loads(raw_line)
            self.assertEqual(parsed["openlineage"]["run"]["facets"]["genai_attribution"]["author_run_ids"], ["author-1", "author-2"])

    def test_ec_m3_yield_cards_ignore_ineligible_observations(self) -> None:
        ev1 = emit_experience_yield_span(
            run_id="r1",
            model="qwen3.6-35b",
            model_version="v1",
            role="implementer",
            outcome="success",
            duration_ms=500,
            input_tokens=600,
            output_tokens=400,
        )
        ev2 = emit_experience_yield_span(
            run_id="r2",
            model="qwen3.6-35b",
            model_version="v1",
            role="implementer",
            outcome="failure",
            attribution="agent_error",
            attribution_supplied=True,
            duration_ms=500,
            input_tokens=500,
            output_tokens=500,
        )
        ev_ignored_infra = emit_experience_yield_span(
            run_id="r3",
            model="qwen3.6-35b",
            model_version="v1",
            role="implementer",
            outcome="failure",
            attribution="infrastructure_error",
            attribution_supplied=True,
            duration_ms=100,
            input_tokens=9999,
            output_tokens=9999,
        )
        ev_ignored_poison = emit_experience_yield_span(
            run_id="r4",
            model="qwen3.6-35b",
            model_version="v1",
            role="implementer",
            outcome="success",
            poisoned=True,
            duration_ms=100,
            input_tokens=9999,
            output_tokens=9999,
        )

        cards = compute_experience_yield_card([ev1, ev2, ev_ignored_infra, ev_ignored_poison])
        card = cards["qwen3.6-35b@v1:implementer"]
        self.assertEqual(card["eligible_runs"], 2)
        self.assertEqual(card["passed_runs"], 1)
        self.assertEqual(card["failed_runs"], 1)
        self.assertEqual(card["ignored_ineligible"], 2)
        self.assertEqual(card["yield_ratio"], 0.5)
        self.assertEqual(card["tokens_per_pass"], 2000.0)

    def test_la4_existing_interaction_tracker_regression_suite(self) -> None:
        test_file = HC_DIR / "tests" / "test_interaction_tracker_attribution.py"
        self.assertTrue(test_file.is_file())
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", str(test_file), "-q"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"interaction_tracker tests failed:\n{proc.stdout}\n{proc.stderr}")

    def test_live_interaction_tracker_emits_lineage_and_experience_spool(self) -> None:
        """Rule 23: verify track_interaction() + update_interaction_outcome() invoke live telemetry hooks."""
        import asyncio
        import importlib.util
        import os
        import types

        with tempfile.TemporaryDirectory(prefix="aq-exp-live-") as tmp:
            spool = Path(tmp) / "live-experience.jsonl"
            old_spool = os.environ.get("AQ_EXPERIENCE_SPOOL_PATH")
            os.environ["AQ_EXPERIENCE_SPOOL_PATH"] = str(spool)
            saved_modules = {
                k: sys.modules.get(k)
                for k in ("config", "qdrant_client", "qdrant_client.models", "shared.llm_config")
            }
            try:
                class _Pt:
                    def __init__(self, **kw: object) -> None:
                        self.__dict__.update(kw)

                class _Qdrant:
                    def __init__(self) -> None:
                        self.store: dict[str, dict] = {}

                    def upsert(self, *, collection_name: str, points: list) -> None:
                        for pt in points:
                            self.store[str(pt.id)] = dict(pt.payload)

                    def retrieve(self, *, collection_name: str, ids: list[str]) -> list:
                        return [
                            types.SimpleNamespace(id=i, payload=self.store[i])
                            for i in ids
                            if i in self.store
                        ]

                    def set_payload(self, *, collection_name: str, payload: dict, points: list[str]) -> None:
                        for p in points:
                            self.store[p] = dict(payload)

                models = types.ModuleType("qdrant_client.models")
                models.FieldCondition = _Pt  # type: ignore[attr-defined]
                models.Filter = _Pt  # type: ignore[attr-defined]
                models.MatchValue = _Pt  # type: ignore[attr-defined]
                models.PointStruct = _Pt  # type: ignore[attr-defined]
                models.Range = _Pt  # type: ignore[attr-defined]

                cfg_mod = types.ModuleType("config")
                cfg_mod.Config = types.SimpleNamespace(  # type: ignore[attr-defined]
                    AI_MEMORY_ENABLED=False,
                    HIGH_VALUE_THRESHOLD=0.9,
                    PATTERN_EXTRACTION_ENABLED=False,
                    FINETUNE_DATA_PATH=str(Path(tmp) / "ft.jsonl"),
                )
                qc_mod = types.ModuleType("qdrant_client")
                qc_mod.models = models  # type: ignore[attr-defined]
                llm_mod = types.ModuleType("shared.llm_config")
                llm_mod.build_llama_payload = lambda *a, **k: {}  # type: ignore[attr-defined]

                sys.modules["config"] = cfg_mod
                sys.modules["qdrant_client"] = qc_mod
                sys.modules["qdrant_client.models"] = models
                sys.modules["shared.llm_config"] = llm_mod

                spec = importlib.util.spec_from_file_location(
                    "interaction_tracker_live_wire_test",
                    HC_DIR / "extensions" / "interaction_tracker.py",
                )
                assert spec is not None and spec.loader is not None
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)

                qdrant = _Qdrant()
                telemetry_events: list[tuple[str, dict]] = []

                async def _embed(_t: str) -> list[float]:
                    return [0.1]

                async def _store(*_a: object, **_k: object) -> None:
                    return None

                mod.init(
                    qdrant_client=qdrant,
                    postgres_client=None,
                    llama_cpp_client=None,
                    embed_fn=_embed,
                    store_memory_fn=_store,
                    record_telemetry_fn=lambda name, data: telemetry_events.append((name, data)),
                    performance_window=object(),
                    collections={},
                )

                iid = asyncio.run(
                    mod.track_interaction(
                        "how to wire telemetry",
                        "wire it fail-open",
                        "implementer",
                        "qwen3.6-35b",
                        [],
                        outcome="success",
                        tokens_used=120,
                        latency_ms=42,
                    )
                )
                self.assertTrue(iid)
                asyncio.run(mod.update_interaction_outcome(iid, "success", user_feedback=1))

                self.assertTrue(spool.is_file(), "live interaction_tracker must spool experience yield spans")
                lines = [json.loads(line) for line in spool.read_text(encoding="utf-8").splitlines() if line.strip()]
                self.assertGreaterEqual(len(lines), 2)
                self.assertEqual(
                    lines[-1]["openlineage"]["run"]["facets"]["genai_attribution"]["model"],
                    "qwen3.6-35b",
                )
                lineage_events = [d for name, d in telemetry_events if name == "learning_lineage_emitted"]
                self.assertGreaterEqual(len(lineage_events), 2)
                self.assertTrue(lineage_events[-1]["learning_eligible"])
            finally:
                if old_spool is None:
                    os.environ.pop("AQ_EXPERIENCE_SPOOL_PATH", None)
                else:
                    os.environ["AQ_EXPERIENCE_SPOOL_PATH"] = old_spool
                for k, v in saved_modules.items():
                    if v is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = v


if __name__ == "__main__":
    unittest.main()
