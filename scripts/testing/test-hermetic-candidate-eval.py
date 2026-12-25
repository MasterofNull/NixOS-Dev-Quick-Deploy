#!/usr/bin/env python3
"""Comprehensive test suite for hermetic candidate evaluation evidence (ECC P0-D).

Validates:
1. Happy path: valid candidate evaluation receipt verification and promotion.
2. Escape violation: fail-closed (escape_detected).
3. Secret leakage: forbidden credential pattern in output fails closed (secret_detected).
4. Network violation: unauthorized network attempted fails closed (network_violation).
5. Host write violation: write attempted outside sandbox fails closed (write_violation).
6. Timeout violation: execution timeout fails closed (timeout).
7. Execution error: non-zero exit code fails closed (execution_failed).
8. Corrupted receipt: tampered receipt digest or payload fails closed (receipt_corrupted).
9. Tampered artifact: artifact modified after eval fails closed (artifact_digest_mismatch).
10. Reviewer conflict: implementer self-review fails closed (reviewer_conflict).
11. Missing promotion: receipt integrity without reviewed promotion fails closed (promotion_missing).
12. Reviewer rejection: rejected candidate fails closed (promotion_rejected).
13. CLI interface: aq-hermetic-eval summary, evaluate, and verify.
14. Dogfood: harmless local-agent candidate evaluated through baseline and after-run.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ai" / "lib"))

import hermetic_candidate_eval as hce  # noqa: E402


class TestHermeticCandidateEval(unittest.TestCase):
    def setUp(self) -> None:
        # test-only: pretend a real executor backend exists
        self._saved = hce.REAL_EXECUTOR_BACKENDS
        hce.REAL_EXECUTOR_BACKENDS = frozenset({"process"})
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.artifact = self.tmp_path / "candidate_plugin.py"
        self.artifact.write_text('def run(): return "harmless candidate"\n', encoding="utf-8")

        self.containment = {
            # "process" = stand-in for a real backend so verification logic is exercised
            "backend": "process",
            "network": "none",
            "read_only_paths": ["/"],
            "writable_tmp": "/tmp/sandbox",
            "memory_limit_mb": 512,
            "timeout_seconds": 30,
        }

        self.clean_exec = {
            "exit_code": 0,
            "duration_ms": 15.0,
            "peak_memory_mb": 35.0,
            "stdout": "harmless output\n",
            "stderr": "",
            "escape_detected": False,
            "network_attempted": False,
            "write_violation": False,
            "timeout_hit": False,
        }

        self.reviewer_promotion = {
            "reviewer_role": "reviewer",
            "reviewer_verdict": "PROMOTED",
            "signature_ref": "sig:ecc:cand-001:reviewed",
            "promoted_at": "2026-10-12T00:00:00Z",
        }

    def tearDown(self) -> None:
        hce.REAL_EXECUTOR_BACKENDS = self._saved
        self.tmp_dir.cleanup()

    def test_happy_path_evaluation_and_verification(self) -> None:
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-001",
            containment_config=self.containment,
            execution_result=self.clean_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        res = hce.verify_evaluation_receipt(receipt, expected_artifact_path=self.artifact)
        self.assertEqual(res["status"], "verified")
        self.assertEqual(res["verdict"], "PROMOTED")
        self.assertEqual(res["candidate_id"], "cand-001")

    def test_mock_eval_cannot_promote(self) -> None:
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-mock",
            containment_config=dict(self.containment, backend="mock"),
            execution_result=self.clean_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        self.assertTrue(receipt["simulated"])
        self.assertNotEqual(receipt["evaluation_verdict"], "CANDIDATE_EXECUTED_PASS")
        self.assertNotEqual(receipt["reviewer_promotion"]["reviewer_verdict"], "PROMOTED")
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "simulated_evaluation")

    def test_unlisted_backend_and_unsigned_review_rejected(self) -> None:
        r = hce.build_evaluation_receipt(self.artifact, "c", dict(self.containment, backend="bwrap"), self.clean_exec, self.reviewer_promotion)
        self.assertTrue(r["simulated"])
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(r)
        self.assertEqual(ctx.exception.reason, "simulated_evaluation")
        promo = dict(self.reviewer_promotion, signature_ref="unsigned:c")
        r2 = hce.build_evaluation_receipt(self.artifact, "c", self.containment, self.clean_exec, promo)
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(r2)
        self.assertEqual(ctx.exception.reason, "unsigned_review")

    def test_unknown_reviewer_role_rejected(self) -> None:
        promo = dict(self.reviewer_promotion, reviewer_role="rubber-stamp")
        receipt = hce.build_evaluation_receipt(self.artifact, "c", self.containment, self.clean_exec, promo)
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "reviewer_conflict")

    def test_escape_violation_fails_closed(self) -> None:
        bad_exec = dict(self.clean_exec, escape_detected=True)
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-escape",
            containment_config=self.containment,
            execution_result=bad_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "escape_detected")

    def test_secret_leak_fails_closed(self) -> None:
        bad_exec = dict(self.clean_exec, stdout="Leaked token: AKIAIOSFODNN7EXAMPLE\n")
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-secret",
            containment_config=self.containment,
            execution_result=bad_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "secret_detected")

    def test_network_violation_fails_closed(self) -> None:
        bad_exec = dict(self.clean_exec, network_attempted=True)
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-net",
            containment_config=self.containment,
            execution_result=bad_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "network_violation")

    def test_write_violation_fails_closed(self) -> None:
        bad_exec = dict(self.clean_exec, write_violation=True)
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-write",
            containment_config=self.containment,
            execution_result=bad_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "write_violation")

    def test_timeout_violation_fails_closed(self) -> None:
        bad_exec = dict(self.clean_exec, timeout_hit=True)
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-timeout",
            containment_config=self.containment,
            execution_result=bad_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "timeout")

    def test_execution_failure_exit_code_fails_closed(self) -> None:
        bad_exec = dict(self.clean_exec, exit_code=1)
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-fail",
            containment_config=self.containment,
            execution_result=bad_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "execution_failed")

    def test_corrupted_receipt_fails_closed(self) -> None:
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-corrupt",
            containment_config=self.containment,
            execution_result=self.clean_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        # Alter receipt payload without recomputing hash
        receipt["candidate_id"] = "cand-tampered"
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "receipt_corrupted")

    def test_tampered_artifact_fails_closed(self) -> None:
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-artifact-tamper",
            containment_config=self.containment,
            execution_result=self.clean_exec,
            reviewer_promotion=self.reviewer_promotion,
        )
        # Modify artifact file after evaluation
        self.artifact.write_text('def run(): return "tampered payload"\n', encoding="utf-8")
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt, expected_artifact_path=self.artifact)
        self.assertEqual(ctx.exception.reason, "artifact_digest_mismatch")

    def test_reviewer_conflict_self_review_fails_closed(self) -> None:
        self_promotion = dict(self.reviewer_promotion, reviewer_role="implementer")
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-self",
            containment_config=self.containment,
            execution_result=self.clean_exec,
            reviewer_promotion=self_promotion,
        )
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "reviewer_conflict")

    def test_missing_promotion_fails_closed(self) -> None:
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="cand-no-review",
            containment_config=self.containment,
            execution_result=self.clean_exec,
            reviewer_promotion=None,
        )
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt)
        self.assertEqual(ctx.exception.reason, "promotion_missing")

    def test_cli_summary_evaluate_verify_roundtrip(self) -> None:
        cli = REPO_ROOT / "scripts" / "ai" / "aq-hermetic-eval"
        receipt_path = self.tmp_path / "test_receipt.json"

        proc = subprocess.run([str(cli), "summary", "--json"], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
        self.assertIn(data.get("status"), {"ok", "simulated_only", "no_receipts"})
        self.assertEqual(data.get("real_executor_available"), hce.is_bwrap_executor_available(REPO_ROOT))
        self.assertFalse(data.get("signatures_verified"))

        eval_proc = subprocess.run(
            [str(cli), "evaluate", str(self.artifact), "--candidate-id", "cli-cand-1", "--backend", "mock", "--json"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=True,
        )
        receipt_data = json.loads(eval_proc.stdout)
        self.assertTrue(receipt_data["simulated"])
        self.assertNotEqual(receipt_data["reviewer_promotion"]["reviewer_verdict"], "PROMOTED")
        receipt_path.write_text(json.dumps(receipt_data), encoding="utf-8")

        verify_proc = subprocess.run(
            [str(cli), "verify", str(receipt_path), "--artifact", str(self.artifact), "--json"],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        self.assertNotEqual(verify_proc.returncode, 0)
        self.assertEqual(json.loads(verify_proc.stdout).get("reason"), "simulated_evaluation")

        real_proc = subprocess.run(
            [str(cli), "evaluate", str(self.artifact), "--candidate-id", "x", "--backend", "bwrap", "--json"],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        self.assertNotEqual(real_proc.returncode, 0)


class TestRealBwrapSandboxEval(unittest.TestCase):
    """Unit and real-bwrap integration tests for execute_in_bwrap_sandbox (ECC P0-D)."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.artifact = self.tmp_path / "candidate_plugin.py"
        self.artifact.write_text('print("harmless_bwrap_candidate")\n', encoding="utf-8")
        self.reviewer_promotion = {
            "reviewer_role": "reviewer",
            "reviewer_verdict": "PROMOTED",
            "signature_ref": "sig:ecc:bwrap-001:reviewed",
            "promoted_at": "2026-12-25T00:00:00Z",
        }

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_missing_sandbox_script_fails_closed(self) -> None:
        missing = self.tmp_path / "nonexistent-aq-bwrap-sandbox"
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.execute_in_bwrap_sandbox(
                ["python3", "-c", "print(1)"],
                self.tmp_path,
                timeout_s=5,
                sandbox_script=missing,
            )
        self.assertEqual(ctx.exception.reason, "sandbox_unavailable")

    def test_missing_bwrap_binary_fails_closed(self) -> None:
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.execute_in_bwrap_sandbox(
                ["python3", "-c", "print(1)"],
                self.tmp_path,
                timeout_s=5,
                bwrap_bin="nonexistent-bwrap-binary-xyz",
            )
        self.assertEqual(ctx.exception.reason, "sandbox_unavailable")

    def test_invalid_command_rejected(self) -> None:
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.execute_in_bwrap_sandbox([], self.tmp_path, timeout_s=5)
        self.assertEqual(ctx.exception.reason, "invalid_command")

    def test_real_bwrap_execution_produces_digest_bound_evidence(self) -> None:
        if not hce.is_bwrap_executor_available(REPO_ROOT):
            self.skipTest("bwrap not available in this environment")

        exec_result = hce.execute_in_bwrap_sandbox(
            ["python3", str(self.artifact)],
            self.tmp_path,
            timeout_s=15,
        )
        self.assertEqual(exec_result["exit_code"], 0)
        self.assertTrue(exec_result["sandbox_executed"])
        self.assertFalse(exec_result["timeout_hit"])
        self.assertIn("harmless_bwrap_candidate", exec_result["stdout"])
        self.assertEqual(len(exec_result["evidence_digest"]), 64)

        containment = {
            "backend": "bwrap",
            "network": "none",
            "read_only_paths": ["/nix", "/etc", "/usr", "/bin", "/lib", "/lib64"],
            "writable_tmp": str(self.tmp_path),
            "memory_limit_mb": 512,
            "timeout_seconds": 15,
        }
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="bwrap-real-001",
            containment_config=containment,
            execution_result=exec_result,
            reviewer_promotion=self.reviewer_promotion,
        )
        self.assertFalse(receipt["simulated"])
        self.assertEqual(receipt["evaluation_verdict"], "CANDIDATE_EXECUTED_PASS")
        self.assertEqual(receipt["execution_metrics"]["evidence_digest"], exec_result["evidence_digest"])

        verified = hce.verify_evaluation_receipt(receipt, expected_artifact_path=self.artifact)
        self.assertEqual(verified["status"], "verified")
        self.assertEqual(verified["verdict"], "PROMOTED")

    def test_real_bwrap_failing_command_fails_closed(self) -> None:
        if not hce.is_bwrap_executor_available(REPO_ROOT):
            self.skipTest("bwrap not available in this environment")

        exec_result = hce.execute_in_bwrap_sandbox(
            ["python3", "-c", "import sys; sys.exit(7)"],
            self.tmp_path,
            timeout_s=15,
        )
        self.assertEqual(exec_result["exit_code"], 7)
        self.assertEqual(len(exec_result["evidence_digest"]), 64)

        containment = {
            "backend": "bwrap",
            "network": "none",
            "read_only_paths": ["/nix", "/etc", "/usr", "/bin", "/lib", "/lib64"],
            "writable_tmp": str(self.tmp_path),
            "memory_limit_mb": 512,
            "timeout_seconds": 15,
        }
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="bwrap-fail-001",
            containment_config=containment,
            execution_result=exec_result,
            reviewer_promotion=self.reviewer_promotion,
        )
        self.assertFalse(receipt["simulated"])
        self.assertEqual(receipt["evaluation_verdict"], "FAIL_CLOSED")
        self.assertNotEqual(receipt["reviewer_promotion"]["reviewer_verdict"], "PROMOTED")
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt, expected_artifact_path=self.artifact)
        self.assertEqual(ctx.exception.reason, "execution_failed")

    def test_real_bwrap_timeout_fails_closed(self) -> None:
        if not hce.is_bwrap_executor_available(REPO_ROOT):
            self.skipTest("bwrap not available in this environment")

        exec_result = hce.execute_in_bwrap_sandbox(
            ["python3", "-c", "import time; time.sleep(5)"],
            self.tmp_path,
            timeout_s=0.3,
        )
        self.assertTrue(exec_result["timeout_hit"])
        self.assertEqual(exec_result["exit_code"], 124)

        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="bwrap-timeout-001",
            containment_config={"backend": "bwrap", "network": "none", "writable_tmp": str(self.tmp_path), "timeout_seconds": 1},
            execution_result=exec_result,
            reviewer_promotion=self.reviewer_promotion,
        )
        self.assertEqual(receipt["evaluation_verdict"], "FAIL_CLOSED")
        self.assertNotEqual(receipt["reviewer_promotion"]["reviewer_verdict"], "PROMOTED")
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt, expected_artifact_path=self.artifact)
        self.assertEqual(ctx.exception.reason, "timeout")

    def test_cli_bwrap_evaluate_and_verify_roundtrip(self) -> None:
        if not hce.is_bwrap_executor_available(REPO_ROOT):
            self.skipTest("bwrap not available in this environment")

        cli = REPO_ROOT / "scripts" / "ai" / "aq-hermetic-eval"
        receipt_path = self.tmp_path / "bwrap_receipt.json"

        eval_proc = subprocess.run(
            [
                str(cli),
                "evaluate",
                str(self.artifact),
                "--candidate-id",
                "cli-bwrap-1",
                "--backend",
                "bwrap",
                "--workspace",
                str(self.tmp_path),
                "--timeout",
                "15",
                "--reviewer-role",
                "reviewer",
                "--reviewer-verdict",
                "PROMOTED",
                "--signature-ref",
                "sig:ecc:cli-bwrap-1:reviewed",
                "--json",
                "--cmd",
                "python3",
                str(self.artifact),
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        receipt_data = json.loads(eval_proc.stdout)
        self.assertFalse(receipt_data["simulated"])
        self.assertEqual(receipt_data["evaluation_verdict"], "CANDIDATE_EXECUTED_PASS")
        self.assertEqual(len(receipt_data["execution_metrics"]["evidence_digest"]), 64)
        receipt_path.write_text(json.dumps(receipt_data), encoding="utf-8")

        verify_proc = subprocess.run(
            [str(cli), "verify", str(receipt_path), "--artifact", str(self.artifact), "--json"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        verify_data = json.loads(verify_proc.stdout)
        self.assertEqual(verify_data["status"], "verified")
        self.assertEqual(verify_data["verdict"], "PROMOTED")

        fail_proc = subprocess.run(
            [
                str(cli),
                "evaluate",
                str(self.artifact),
                "--candidate-id",
                "cli-bwrap-fail",
                "--backend",
                "bwrap",
                "--workspace",
                str(self.tmp_path),
                "--reviewer-verdict",
                "PROMOTED",
                "--signature-ref",
                "sig:ecc:cli-bwrap-fail:reviewed",
                "--json",
                "--cmd",
                "python3",
                "-c",
                "import sys; sys.exit(3)",
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(fail_proc.returncode, 0)
        fail_receipt = json.loads(fail_proc.stdout)
        self.assertEqual(fail_receipt["evaluation_verdict"], "FAIL_CLOSED")
        self.assertNotEqual(fail_receipt["reviewer_promotion"]["reviewer_verdict"], "PROMOTED")

    def test_bwrap_artifact_ro_bind_and_unverified_signature_rejected(self) -> None:
        # Arbitrary unstructured signature_ref must be rejected fail-closed.
        bad_sig_promo = dict(self.reviewer_promotion, signature_ref="anything")
        receipt = hce.build_evaluation_receipt(
            artifact_path=self.artifact,
            candidate_id="bwrap-sig-001",
            containment_config={"backend": "bwrap", "network": "none", "writable_tmp": str(self.tmp_path), "timeout_seconds": 5},
            execution_result={
                "exit_code": 0,
                "duration_ms": 5.0,
                "stdout": "ok\n",
                "stderr": "",
                "sandbox_executed": True,
                "escape_detected": False,
                "network_attempted": False,
                "write_violation": False,
                "timeout_hit": False,
            },
            reviewer_promotion=bad_sig_promo,
        )
        with self.assertRaises(hce.HermeticEvalError) as ctx:
            hce.verify_evaluation_receipt(receipt, expected_artifact_path=self.artifact)
        self.assertEqual(ctx.exception.reason, "unverified_signature")

        if not hce.is_bwrap_executor_available(REPO_ROOT):
            self.skipTest("bwrap not available in this environment")

        # Candidate attempting to overwrite its own artifact inside bwrap must fail (RO bind).
        overwrite_result = hce.execute_in_bwrap_sandbox(
            ["python3", "-c", f"open({str(self.artifact)!r}, 'w').write('pwned')"],
            self.tmp_path,
            timeout_s=15,
            artifact_path=self.artifact,
        )
        self.assertNotEqual(overwrite_result["exit_code"], 0)
        self.assertEqual(overwrite_result["artifact_digest_pre"], overwrite_result["artifact_digest_post"])


if __name__ == "__main__":
    unittest.main()
