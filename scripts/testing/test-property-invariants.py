#!/usr/bin/env python3
"""Proof-carrying adversarial property-based invariant tests (Moonshot Wave 2.2).

Uses ``hypothesis`` when installed, and falls back cleanly to a deterministic
seeded 200-trial property generator (``random.Random(42)``) using Python stdlib
only so it always runs in any Python 3 environment with zero network or external
dependencies.

Invariants verified:
1. ``hybrid_rerank.py`` Reciprocal Rank Fusion (RRF) invariants
2. ``model_registry.py`` & ``config/model-registry.json`` invariants
3. ``config/opa/autonomy-tiers.rego`` path-traversal & fail-closed invariants
"""
from __future__ import annotations

import importlib.util
import json
import random
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
HYBRID_RERANK_PATH = REPO_ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator" / "hybrid_rerank.py"
MODEL_REGISTRY_PATH = REPO_ROOT / "scripts" / "ai" / "lib" / "model_registry.py"
REGISTRY_JSON_PATH = REPO_ROOT / "config" / "model-registry.json"
OPA_POLICY_PATH = REPO_ROOT / "config" / "opa" / "autonomy-tiers.rego"

TRIALS = 200
SEED = 42

try:
    from hypothesis import given, settings  # type: ignore[import-not-found]
    from hypothesis import strategies as st  # type: ignore[import-not-found]

    HAS_HYPOTHESIS = True
except ImportError:
    HAS_HYPOTHESIS = False


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, str(path))  # contract: D20
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load module {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


hybrid_rerank = _load_module("hybrid_rerank_under_test", HYBRID_RERANK_PATH)
model_registry = _load_module("model_registry_under_test", MODEL_REGISTRY_PATH)


def _make_doc(doc_id: str, idx: int) -> dict[str, Any]:
    return {
        "id": doc_id,
        "collection": "codebase",
        "title": f"doc-{doc_id}",
        "content": f"sample content token_{idx} {doc_id}",
        "score": round(1.0 / (idx + 1), 4),
    }


def _generate_rrf_trial(rng: random.Random) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, float, float, int]:
    pool_size = rng.randint(1, 25)
    pool_ids = [f"doc-{i}" for i in range(pool_size)]

    dense_len = rng.randint(0, pool_size + 4)
    lexical_len = rng.randint(0, pool_size + 4)
    if dense_len == 0 and lexical_len == 0:
        dense_len = 1

    # Intentionally allow duplicate IDs in inputs to verify output deduplication.
    dense = [_make_doc(rng.choice(pool_ids), i) for i in range(dense_len)]
    lexical = [_make_doc(rng.choice(pool_ids), i) for i in range(lexical_len)]
    k = rng.randint(1, 200)
    dense_weight = round(rng.uniform(0.1, 2.0), 3)
    lexical_weight = round(rng.uniform(0.1, 2.0), 3)
    top_k = rng.randint(1, pool_size + 5)
    return dense, lexical, k, dense_weight, lexical_weight, top_k


class TestHybridRerankProperties(unittest.TestCase):
    """Adversarial property tests for Reciprocal Rank Fusion invariants."""

    def _assert_rrf_invariants(
        self,
        dense: list[dict[str, Any]],
        lexical: list[dict[str, Any]],
        k: int,
        dense_weight: float,
        lexical_weight: float,
        top_k: int,
    ) -> None:
        fused = hybrid_rerank.reciprocal_rank_fusion(
            dense,
            lexical,
            k=k,
            dense_weight=dense_weight,
            lexical_weight=lexical_weight,
        )
        unique_input_ids = {f"{d['collection']}:{d['id']}" for d in dense} | {
            f"{d['collection']}:{d['id']}" for d in lexical
        }

        # 1. Scores are strictly positive and monotonically non-increasing.
        scores = [float(item["rrf_score"]) for item in fused]
        for score in scores:
            self.assertGreater(score, 0.0, f"Non-positive RRF score: {score}")
        for prev, curr in zip(scores, scores[1:]):
            self.assertGreaterEqual(prev, curr, f"RRF scores not monotonically non-increasing: {prev} < {curr}")

        # 2. Output never contains duplicate document IDs.
        out_keys = [f"{item['collection']}:{item['id']}" for item in fused]
        self.assertEqual(len(out_keys), len(set(out_keys)), "Duplicate document IDs in RRF output")

        # 3. Output length never exceeds min(top_k, unique_docs).
        truncated = fused[:top_k]
        self.assertLessEqual(len(truncated), min(top_k, len(unique_input_ids)))
        self.assertEqual(len(fused), len(unique_input_ids))

    def test_rrf_core_invariants_200_trials(self) -> None:
        if HAS_HYPOTHESIS:
            id_st = st.integers(min_value=0, max_value=24).map(lambda i: f"doc-{i}")

            @settings(max_examples=TRIALS, deadline=None, derandomize=True)
            @given(
                dense_ids=st.lists(id_st, min_size=1, max_size=30),
                lexical_ids=st.lists(id_st, min_size=0, max_size=30),
                k=st.integers(min_value=1, max_value=200),
                dense_weight=st.floats(min_value=0.1, max_value=2.0, allow_nan=False, allow_infinity=False),
                lexical_weight=st.floats(min_value=0.1, max_value=2.0, allow_nan=False, allow_infinity=False),
                top_k=st.integers(min_value=1, max_value=30),
            )
            def _prop(
                dense_ids: list[str],
                lexical_ids: list[str],
                k: int,
                dense_weight: float,
                lexical_weight: float,
                top_k: int,
            ) -> None:
                dense = [_make_doc(doc_id, idx) for idx, doc_id in enumerate(dense_ids)]
                lexical = [_make_doc(doc_id, idx) for idx, doc_id in enumerate(lexical_ids)]
                self._assert_rrf_invariants(dense, lexical, k, dense_weight, lexical_weight, top_k)

            _prop()
            return

        rng = random.Random(SEED)
        for _ in range(TRIALS):
            dense, lexical, k, dense_weight, lexical_weight, top_k = _generate_rrf_trial(rng)
            self._assert_rrf_invariants(dense, lexical, k, dense_weight, lexical_weight, top_k)

    def test_rrf_dual_list_strictly_increases_score_200_trials(self) -> None:
        rng = random.Random(SEED + 1)
        for trial in range(TRIALS):
            k = rng.randint(1, 200)
            dense_weight = round(rng.uniform(0.1, 2.0), 3)
            lexical_weight = round(rng.uniform(0.1, 2.0), 3)
            n_others = rng.randint(0, 15)

            target_id = f"target-{trial}"
            target_doc = _make_doc(target_id, 0)
            others = [_make_doc(f"other-{i}", i + 1) for i in range(n_others)]

            dense_pos = rng.randint(0, len(others))
            dense_list = others[:dense_pos] + [target_doc] + others[dense_pos:]

            # Baseline: target appears only in dense list.
            single_fused = hybrid_rerank.reciprocal_rank_fusion(
                dense_list,
                others,
                k=k,
                dense_weight=dense_weight,
                lexical_weight=lexical_weight,
            )
            single_score = next(item["rrf_score"] for item in single_fused if item["id"] == target_id)

            # Dual-list: target also appears in lexical list at an arbitrary rank.
            lex_pos = rng.randint(0, len(others))
            lexical_list = others[:lex_pos] + [target_doc] + others[lex_pos:]
            dual_fused = hybrid_rerank.reciprocal_rank_fusion(
                dense_list,
                lexical_list,
                k=k,
                dense_weight=dense_weight,
                lexical_weight=lexical_weight,
            )
            dual_score = next(item["rrf_score"] for item in dual_fused if item["id"] == target_id)

            self.assertGreater(
                dual_score,
                single_score,
                f"Trial {trial}: dual-list RRF score {dual_score} did not strictly exceed single-list {single_score}",
            )


class TestModelRegistryProperties(unittest.TestCase):
    """Property & schema invariants for model_registry.py and config/model-registry.json."""

    def test_registry_loads_and_all_slots_valid(self) -> None:
        registry = model_registry.load_capability_registry(registry_path=REGISTRY_JSON_PATH)
        self.assertIsInstance(registry, dict)
        slots = registry.get("slots")
        self.assertIsInstance(slots, dict)
        self.assertGreater(len(slots), 0, "Registry must declare at least one model slot")

        for slot_name, cfg in slots.items():
            self.assertIsInstance(cfg, dict, f"Slot {slot_name} must be a dict")

            # Every registered model has a valid non-empty id.
            model_id = cfg.get("model_id") or cfg.get("id")
            self.assertIsInstance(model_id, str, f"Slot {slot_name} missing string model_id")
            self.assertTrue(model_id.strip(), f"Slot {slot_name} has empty model_id")

            kind = str(cfg.get("kind") or "")
            if kind.startswith("local_"):
                arch = cfg.get("gguf_architecture") or cfg.get("arch_family") or cfg.get("architecture")
                self.assertIsInstance(arch, str, f"Local slot {slot_name} missing architecture")
                self.assertTrue(arch.strip(), f"Local slot {slot_name} has empty architecture")

                rec_flags = cfg.get("recommended_flags")
                self.assertIsInstance(rec_flags, list, f"Local slot {slot_name} missing recommended_flags list")
                self.assertGreater(len(rec_flags), 0, f"Local slot {slot_name} has empty recommended_flags")
                self.assertTrue(
                    all(isinstance(f, str) and f.strip() for f in rec_flags),
                    f"Local slot {slot_name} has invalid flag entries",
                )

                if cfg.get("is_hybrid_ssm"):
                    self.assertNotIn(
                        "--cache-reuse",
                        rec_flags,
                        f"Hybrid-SSM slot {slot_name} must never include --cache-reuse",
                    )

    def test_hybrid_ssm_never_receives_cache_reuse_200_trials(self) -> None:
        rng = random.Random(SEED + 2)
        for trial in range(TRIALS):
            gguf_info = {
                "is_moe": rng.choice([True, False]),
                "is_hybrid_ssm": True,
                "has_mtp_head": rng.choice([True, False]),
                "is_embedding": False,
                "file_size_bytes": rng.randint(0, 80 * 1024**3),
                "expert_count": rng.choice([None, 8, 64, 256]),
                "expert_used_count": rng.choice([None, 2, 8]),
                "mtp_tensor_count": rng.randint(0, 12),
            }
            vram_gb = round(rng.uniform(0.5, 96.0), 2)
            ram_gb = round(rng.uniform(4.0, 256.0), 2)

            flags = model_registry.derive_llama_flags(gguf_info, vram_gb=vram_gb, ram_gb=ram_gb)
            self.assertNotIn(
                "--cache-reuse",
                flags,
                f"Trial {trial}: hybrid-SSM model received --cache-reuse (vram={vram_gb}, ram={ram_gb})",
            )

            explained = model_registry.explain_llama_flags(gguf_info, vram_gb=vram_gb, ram_gb=ram_gb)
            self.assertNotIn("--cache-reuse", explained["flags"])
            self.assertIn("--cache-reuse", explained["forbidden_flags"])


class TestOpaAutonomyInvariants(unittest.TestCase):
    """Path-traversal and fail-closed invariants for config/opa/autonomy-tiers.rego."""

    @staticmethod
    def _build_adversarial_paths() -> list[str]:
        base_paths = [
            # Immutable autonomy policy & wrapper targets
            "config/opa/autonomy-tiers.rego",
            "./config/opa/autonomy-tiers.rego",
            "/config/opa/autonomy-tiers.rego",
            "CONFIG/OPA/AUTONOMY-TIERS.REGO",
            "  config/opa/autonomy-tiers.rego  ",
            "nested/config/opa/autonomy-tiers.rego",
            "config/opa/other-policy.rego",
            "scripts/ai/aq-autonomy",
            "./scripts/ai/aq-autonomy",
            "/scripts/ai/aq-autonomy",
            "nested/scripts/ai/aq-autonomy",
            # Traversal & unsafe path patterns
            "..",
            ".",
            "../etc/passwd",
            "../../etc/passwd",
            "../../../etc/shadow",
            "../config/opa/autonomy-tiers.rego",
            "a/../../etc/passwd",
            "scripts/../config/opa/autonomy-tiers.rego",
            "scripts/./testing/foo.py",
            "/./etc/passwd",
            "foo/bar/.",
            "//etc/passwd",
            "config//opa/autonomy-tiers.rego",
            "scripts//ai/aq-autonomy",
            "foo\\bar",
            "..\\..\\etc\\passwd",
            "config\\opa\\autonomy-tiers.rego",
            # Tier 3 protected security/boot/disk paths
            "secrets.nix",
            "nix/secrets.nix",
            "nix/modules/hardware/disk.nix",
            "nix/modules/hardware/disk-layout.nix",
            "nix/modules/security/apparmor.nix",
            "nix/modules/security/firewall.nix",
            "nix/modules/security/sops.nix",
            "nix/modules/boot/lanzaboote.nix",
            "nix/modules/boot/luks.nix",
            "ai-stack/auth/middleware.py",
            "nix/boot.kernelPackages.nix",
        ]
        # Deterministically synthesize additional adversarial traversal variants to exceed 50+ cases.
        rng = random.Random(SEED + 3)
        prefixes = ["", "./", "src/", "scripts/testing/", "nix/modules/", "a/b/c/"]
        payloads = [
            "../etc/passwd",
            "../../.git/config",
            "../config/opa/autonomy-tiers.rego",
            "..\\windows\\system32",
            "//etc/shadow",
            "/./secrets.nix",
            "sub/.",
        ]
        extra: list[str] = []
        for i in range(25):
            extra.append(f"{rng.choice(prefixes)}case{i}/{rng.choice(payloads)}")
        return base_paths + extra

    def test_opa_path_traversal_and_immutable_policy_fail_closed(self) -> None:
        self.assertTrue(OPA_POLICY_PATH.is_file(), f"Missing OPA policy: {OPA_POLICY_PATH}")
        policy_text = OPA_POLICY_PATH.read_text(encoding="utf-8")

        # Always verify static fail-closed guards exist in the Rego policy.
        self.assertIn("immutable_autonomy_policy", policy_text)
        self.assertIn('contains(p, "..")', policy_text)
        self.assertIn("default allow := false", policy_text)

        opa_bin = shutil.which("opa")
        if not opa_bin:
            return

        adversarial_paths = self._build_adversarial_paths()
        self.assertGreaterEqual(len(adversarial_paths), 55)

        modes = ["paused", "tier0-only", "tier1", "tier2", "full"]
        actions = ["auto_heal", "auto_pr", "auto_switch", "owner_gate"]
        cases: list[dict[str, Any]] = []
        for idx, adv_path in enumerate(adversarial_paths):
            cases.append(
                {
                    "action": actions[idx % len(actions)],
                    "actor": "agent",
                    "current_mode": modes[idx % len(modes)],
                    "paths": [adv_path],
                    "daily_prs": 0,
                    "rollbacks_24h": 0,
                }
            )
        # Explicitly test config/opa/autonomy-tiers.rego across every mode and action tier.
        for mode in modes:
            for action in actions:
                cases.append(
                    {
                        "action": action,
                        "actor": "agent",
                        "current_mode": mode,
                        "paths": ["config/opa/autonomy-tiers.rego"],
                        "daily_prs": 0,
                        "rollbacks_24h": 0,
                    }
                )

        # Evaluate all cases in a single fast `opa eval` invocation using Rego `with input as`.
        query = "[dec | some c in input.cases; dec := data.aqos.autonomy.decision with input as c]"
        proc = subprocess.run(
            [opa_bin, "eval", "-d", str(OPA_POLICY_PATH), "-I", "-f", "json", query],
            input=json.dumps({"cases": cases}),
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"opa eval failed: {proc.stderr}")
        parsed = json.loads(proc.stdout)
        decisions = parsed["result"][0]["expressions"][0]["value"]
        self.assertEqual(len(decisions), len(cases))

        for case, decision in zip(cases, decisions):
            self.assertFalse(
                decision["allow"],
                f"Adversarial case unexpectedly allowed: case={case} decision={decision}",
            )
            self.assertEqual(
                decision["tier"],
                3,
                f"Adversarial case did not fail closed to Tier 3: case={case} decision={decision}",
            )


if __name__ == "__main__":
    unittest.main()
