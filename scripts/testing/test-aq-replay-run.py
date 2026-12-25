#!/usr/bin/env python3
"""Tests for scripts/ai/lib/tape_recorder.py and scripts/ai/aq-replay-run.

Covers:
  1. Secret redaction during record (Bearer tokens, API keys, secret dict keys never hit disk)
  2. Hash-verified deterministic offline replay (<50ms, $0 API cost, token/tool stats, failure pinpointing)
  3. Tamper detection (mutated payload, mismatched input_sha256, seq gap -> fail closed)
  4. compile-eval output schema & deterministic fixture generation for aq-eval
  5. End-to-end CLI smoke tests (record-demo, replay, compile-eval)
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
LIB_DIR = ROOT / "scripts" / "ai" / "lib"
CLI = ROOT / "scripts" / "ai" / "aq-replay-run"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import tape_recorder


def _run_cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


class TapeRecorderTests(unittest.TestCase):
    def test_secret_redaction_during_record(self) -> None:
        sample_bearer = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.supersecret"
        sample_openai = "sk-proj-1234567890abcdefghijklmnop"
        sample_gh = "ghp_1234567890abcdefghij1234567890"
        sample_aws = "AKIAIOSFODNN7EXAMPLE"

        with tempfile.TemporaryDirectory(prefix="aq-replay-secret-") as tmp:
            tape = Path(tmp) / "secrets.jsonl"
            rec = tape_recorder.TapeRecorder(tape)
            frame = rec.record(
                "llm_call",
                payload={
                    "prompt": f"Use Authorization: Bearer {sample_bearer} and key {sample_openai}",
                    "headers": {"Authorization": f"Bearer {sample_bearer}"},
                    "api_key": sample_openai,
                    "nested": {"note": f"gh={sample_gh} aws={sample_aws}"},
                },
                output={
                    "text": f"echoed {sample_gh}",
                    "token": "top-secret-session-token",
                },
                ok=True,
            )

            self.assertGreaterEqual(rec.redactions_applied, 5)
            self.assertEqual(frame["schema_version"], 1)
            self.assertEqual(frame["seq"], 0)
            self.assertEqual(frame["kind"], "llm_call")

            raw = tape.read_text(encoding="utf-8")
            for forbidden in (
                sample_bearer,
                sample_openai,
                sample_gh,
                sample_aws,
                "top-secret-session-token",
            ):
                self.assertNotIn(forbidden, raw)
            self.assertIn(tape_recorder.REDACTED, raw)

            mode = stat.S_IMODE(os.stat(tape).st_mode)
            self.assertEqual(mode, 0o600)

            # Replaying the scrubbed tape still passes hash verification
            replay = tape_recorder.replay_tape(tape, verify_hashes=True)
            self.assertTrue(replay["integrity_ok"])
            self.assertTrue(replay["run_ok"])
            self.assertEqual(replay["stats"]["total_frames"], 1)

    def test_offline_hash_verified_replay_and_failure_pinpointing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-replay-ok-") as tmp:
            tape = Path(tmp) / "run.jsonl"
            rec = tape_recorder.TapeRecorder(tape)
            rec.record_llm_call(
                {"model": "qwen3-local", "prompt": "Deploy and verify service"},
                {"usage": {"prompt_tokens": 200, "completion_tokens": 50}},
                ok=True,
            )
            rec.record_tool_call(
                {"tool": "read_file", "path": "nix/modules/core/options.nix"},
                {"lines": 42},
                ok=True,
            )
            rec.record_tool_call(
                {"tool": "run_tests", "suite": "smoke"},
                {"exit_code": 1, "error": "port 8080 unreachable"},
                ok=False,
            )
            rec.record_verdict(
                {"gate": "smoke"},
                {"verdict": "FAIL"},
                ok=False,
            )

            replay = tape_recorder.replay_tape(tape, verify_hashes=True)
            self.assertTrue(replay["integrity_ok"])
            self.assertFalse(replay["run_ok"])
            self.assertFalse(replay["tampered"])
            self.assertEqual(replay["errors"], [])

            stats = replay["stats"]
            self.assertEqual(stats["total_frames"], 4)
            self.assertEqual(stats["llm_calls"], 1)
            self.assertEqual(stats["tool_calls"], 2)
            self.assertEqual(stats["verdicts"], 1)
            self.assertEqual(stats["failed_frames"], 2)
            self.assertEqual(stats["tools_used"], ["read_file", "run_tests"])
            self.assertEqual(stats["prompt_tokens"], 200)
            self.assertEqual(stats["completion_tokens"], 50)
            self.assertEqual(stats["total_tokens"], 250)
            self.assertEqual(stats["api_cost_usd"], 0.0)
            self.assertLess(stats["elapsed_ms"], 50.0)

            fp = replay["failure_point"]
            self.assertIsNotNone(fp)
            assert fp is not None
            self.assertEqual(fp["seq"], 2)
            self.assertEqual(fp["kind"], "tool_call")
            self.assertEqual(fp["tool"], "run_tests")
            self.assertIn("port 8080 unreachable", fp["error"])

    def test_tamper_detection_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-replay-tamper-") as tmp:
            tape = Path(tmp) / "tamper.jsonl"
            rec = tape_recorder.TapeRecorder(tape)
            rec.record_llm_call({"prompt": "orig prompt"}, {"text": "ok"}, ok=True)
            rec.record_tool_call({"tool": "git_status"}, {"clean": True}, ok=True)

            # Mutate payload of frame 1 without updating input_sha256
            lines = tape.read_text(encoding="utf-8").splitlines()
            frame1: dict[str, Any] = json.loads(lines[1])
            frame1["payload"]["tool"] = "rm_rf_tampered"
            lines[1] = json.dumps(frame1)
            tape.write_text("\n".join(lines) + "\n", encoding="utf-8")

            replay = tape_recorder.replay_tape(tape, verify_hashes=True)
            self.assertFalse(replay["integrity_ok"])
            self.assertFalse(replay["ok"])
            self.assertTrue(replay["tampered"])
            self.assertTrue(any("input_sha256 mismatch" in e for e in replay["errors"]))

            # compile_tape_to_eval must also fail closed on tampered tape
            out_eval = Path(tmp) / "eval.json"
            with self.assertRaises(tape_recorder.TapeIntegrityError):
                tape_recorder.compile_tape_to_eval(tape, out_eval)
            self.assertFalse(out_eval.exists())

            # CLI replay must exit 2 on tampered tape
            proc = _run_cli(["replay", str(tape), "--json"])
            self.assertEqual(proc.returncode, 2)
            parsed = json.loads(proc.stdout)
            self.assertFalse(parsed["integrity_ok"])

            # Sequence gap tampering must also fail closed
            seq_tape = Path(tmp) / "seq_gap.jsonl"
            frame0 = json.loads(lines[0])
            frame_bad_seq = json.loads(lines[0])
            frame_bad_seq["seq"] = 5
            seq_tape.write_text(
                json.dumps(frame0) + "\n" + json.dumps(frame_bad_seq) + "\n",
                encoding="utf-8",
            )
            seq_replay = tape_recorder.replay_tape(seq_tape, verify_hashes=True)
            self.assertFalse(seq_replay["integrity_ok"])
            self.assertTrue(any("sequence continuity" in e for e in seq_replay["errors"]))

    def test_compile_eval_schema_and_determinism(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-replay-eval-") as tmp:
            tape = Path(tmp) / "failed.jsonl"
            out1 = Path(tmp) / "eval1.json"
            out2 = Path(tmp) / "eval2.json"

            rec = tape_recorder.TapeRecorder(tape)
            rec.record_llm_call(
                {"model": "qwen3-local", "prompt": "Fix systemd hardening regression"},
                {"usage": {"prompt_tokens": 100, "completion_tokens": 30}},
                ok=True,
            )
            rec.record_tool_call(
                {"tool": "inspect_unit", "unit": "ai-hybrid-coordinator"},
                {"active": False, "error": "EACCES on /var/lib/ai-stack"},
                ok=False,
            )
            rec.record_verdict({"gate": "deploy"}, {"verdict": "FAIL"}, ok=False)

            fixture = tape_recorder.compile_tape_to_eval(tape, out1, case_id="case-eacces-01")
            tape_recorder.compile_tape_to_eval(tape, out2, case_id="case-eacces-01")

            self.assertEqual(out1.read_text(encoding="utf-8"), out2.read_text(encoding="utf-8"))
            for required_key in (
                "case_id",
                "input_prompt",
                "expected_tool_sequence",
                "regression_assertions",
                "source_tape_sha256",
                "provenance",
                "expected_keywords",
                "forbidden_keywords",
                "risk_tags",
            ):
                self.assertIn(required_key, fixture)

            self.assertEqual(fixture["case_id"], "case-eacces-01")
            self.assertEqual(fixture["input_prompt"], "Fix systemd hardening regression")
            self.assertEqual(fixture["expected_tool_sequence"], ["inspect_unit"])
            self.assertEqual(len(fixture["source_tape_sha256"]), 64)
            self.assertTrue(
                any(
                    a.get("type") == "no_failed_step" and a.get("at_seq") == 1
                    for a in fixture["regression_assertions"]
                )
            )
            self.assertIn("failure-regression", fixture["risk_tags"])

    def test_cli_end_to_end_demo_replay_and_compile(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-replay-cli-") as tmp:
            tape_ok = Path(tmp) / "demo-ok.jsonl"
            tape_fail = Path(tmp) / "demo-fail.jsonl"
            eval_out = Path(tmp) / "demo-eval.json"

            p1 = _run_cli(["record-demo", "--out", str(tape_ok), "--json"])
            self.assertEqual(p1.returncode, 0, msg=p1.stderr)
            d1 = json.loads(p1.stdout)
            self.assertTrue(d1["ok"])
            self.assertGreaterEqual(d1["redactions_applied"], 1)

            p2 = _run_cli(["replay", str(tape_ok), "--json"])
            self.assertEqual(p2.returncode, 0, msg=p2.stderr)
            d2 = json.loads(p2.stdout)
            self.assertTrue(d2["integrity_ok"])
            self.assertTrue(d2["run_ok"])

            p3 = _run_cli(["record-demo", "--out", str(tape_fail), "--include-failure", "--json"])
            self.assertEqual(p3.returncode, 0, msg=p3.stderr)

            p4 = _run_cli(["replay", str(tape_fail), "--json"])
            self.assertEqual(p4.returncode, 1, msg=p4.stderr)
            d4 = json.loads(p4.stdout)
            self.assertTrue(d4["integrity_ok"])
            self.assertFalse(d4["run_ok"])
            self.assertEqual(d4["failure_point"]["seq"], 2)

            p5 = _run_cli(
                [
                    "compile-eval",
                    str(tape_fail),
                    "--out",
                    str(eval_out),
                    "--case-id",
                    "demo-failure-case",
                    "--json",
                ]
            )
            self.assertEqual(p5.returncode, 0, msg=p5.stderr)
            d5 = json.loads(p5.stdout)
            self.assertEqual(d5["case_id"], "demo-failure-case")
            self.assertTrue(eval_out.is_file())


if __name__ == "__main__":
    unittest.main()
