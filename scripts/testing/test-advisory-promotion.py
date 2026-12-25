#!/usr/bin/env python3
"""Unit and CLI tests for SAC-S4 advisory lesson promotion, reconciliation, and revocation."""
from __future__ import annotations

import hashlib
import http.server
import json
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "security" / "aq-advisory-sync"
sys.path.insert(0, str(REPO / "scripts" / "ai" / "lib"))

from advisory_records import (
    AdvisoryPromotionLedger,
    build_memory_broker_fact,
    compute_lesson_digest,
    lesson_rag_point_id,
    validate_promotion_candidate,
)


class _MockMemoryBroker:
    """Local loopback HTTP mock for POST /api/memory/facts."""

    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []
        outer = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.received.append({"path": self.path, "body": body})
                resp = json.dumps({"stored": len(body.get("facts", [])), "rejected": 0}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = socketserver.TCPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/api/memory/facts"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class TestAdvisoryPromotion(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.lesson_file = self.tmp / "docs" / "security" / "lesson-001.md"
        self.lesson_file.parent.mkdir(parents=True, exist_ok=True)
        self.lesson_file.write_text("# Lesson 001\nPin MCP tool schemas.\n", encoding="utf-8")
        self.digest = hashlib.sha256(self.lesson_file.read_bytes()).hexdigest()
        self.ledger_path = self.tmp / "ledger.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _valid_lesson(self) -> dict[str, Any]:
        return {
            "lesson_id": "LESSON-2026-001",
            "aq_id": "AQ-2026-0001",
            "state": "approved",
            "digest": self.digest,
            "repo_path": "docs/security/lesson-001.md",
            "summary": "Fail closed on unpinned MCP tool schemas.",
            "author": "codex",
        }

    def _valid_receipt(self) -> dict[str, Any]:
        return {
            "receipt_id": "rcpt-20261225-001",
            "verdict": "APPROVED",
            "reviewer": "claude",
            "author": "codex",
            "merge_commit": "9dc426c0a",
            "lesson_digest": self.digest,
            "guard_passed": True,
            "revoked": False,
        }

    def test_validate_and_promote_pass_and_idempotent_replay(self) -> None:
        ledger = AdvisoryPromotionLedger(self.ledger_path)
        rec1, changed1 = ledger.promote(
            self._valid_lesson(),
            self._valid_receipt(),
            lesson_path=self.lesson_file,
        )
        self.assertTrue(changed1)
        self.assertEqual(rec1["state"], "promoted")
        self.assertEqual(rec1["digest"], self.digest)
        self.assertEqual(rec1["rag_point_id"], lesson_rag_point_id("LESSON-2026-001", "error-solutions"))

        # Replay with identical receipt & digest is a no-op.
        rec2, changed2 = ledger.promote(
            self._valid_lesson(),
            self._valid_receipt(),
            lesson_path=self.lesson_file,
        )
        self.assertFalse(changed2)
        self.assertEqual(rec2["digest"], rec1["digest"])

        fact = build_memory_broker_fact(rec1, revoked=False)
        self.assertLessEqual(len(str(fact["fact"])), 500)
        self.assertEqual(fact["fact_key"], "advisory-lesson:LESSON-2026-001")
        self.assertEqual(fact["scope"], "security-advisory")

    def test_fail_closed_on_draft_bad_receipt_self_review_and_failed_guard(self) -> None:
        # 1. Draft state rejected.
        draft = self._valid_lesson()
        draft["state"] = "draft"
        with self.assertRaisesRegex(ValueError, "draft"):
            validate_promotion_candidate(draft, self._valid_receipt(), lesson_path=self.lesson_file)

        # 2. Digest mismatch rejected.
        bad_receipt = self._valid_receipt()
        bad_receipt["lesson_digest"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "mismatch"):
            validate_promotion_candidate(self._valid_lesson(), bad_receipt, lesson_path=self.lesson_file)

        # 3. Revoked receipt rejected.
        revoked_receipt = self._valid_receipt()
        revoked_receipt["revoked"] = True
        with self.assertRaisesRegex(ValueError, "revoked"):
            validate_promotion_candidate(self._valid_lesson(), revoked_receipt, lesson_path=self.lesson_file)

        # 4. Self-review rejected.
        self_review = self._valid_receipt()
        self_review["reviewer"] = "codex"
        with self.assertRaisesRegex(ValueError, "Self-review"):
            validate_promotion_candidate(self._valid_lesson(), self_review, lesson_path=self.lesson_file)

        # 5. Failed guard rejected.
        failed_guard = self._valid_receipt()
        failed_guard["guard_passed"] = False
        with self.assertRaisesRegex(ValueError, "guard_passed"):
            validate_promotion_candidate(self._valid_lesson(), failed_guard, lesson_path=self.lesson_file)

        # 6. Non-approved verdict rejected.
        rejected_verdict = self._valid_receipt()
        rejected_verdict["verdict"] = "REQUEST_CHANGES"
        with self.assertRaisesRegex(ValueError, "verdict"):
            validate_promotion_candidate(self._valid_lesson(), rejected_verdict, lesson_path=self.lesson_file)

    def test_cli_promote_reconcile_revoke_with_mock_broker_and_offline_mode(self) -> None:
        broker = _MockMemoryBroker()
        try:
            lesson_json = self.tmp / "lesson.json"
            receipt_json = self.tmp / "receipt.json"
            lesson_json.write_text(json.dumps(self._valid_lesson()), encoding="utf-8")
            receipt_json.write_text(json.dumps(self._valid_receipt()), encoding="utf-8")

            # Promote against live mock MemoryBroker.
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "promote",
                    "--lesson",
                    str(lesson_json),
                    "--receipt",
                    str(receipt_json),
                    "--lesson-file",
                    str(self.lesson_file),
                    "--ledger",
                    str(self.ledger_path),
                    "--memory-url",
                    broker.url,
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            out = json.loads(proc.stdout)
            self.assertTrue(out["ok"])
            self.assertTrue(out["changed"])
            self.assertTrue(out["memory_broker"]["delivered"])
            self.assertEqual(len(broker.received), 1)
            self.assertEqual(broker.received[0]["path"], "/api/memory/facts")

            # Reconcile passes when on-disk lesson matches digest.
            rec_proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "reconcile",
                    "--ledger",
                    str(self.ledger_path),
                    "--repo-root",
                    str(self.tmp),
                    "--memory-url",
                    broker.url,
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            rec_out = json.loads(rec_proc.stdout)
            self.assertTrue(rec_out["ok"])
            self.assertEqual(rec_out["promoted"], ["LESSON-2026-001"])
            self.assertEqual(rec_out["drifted"], [])

            # Tamper with on-disk lesson -> reconcile fails closed.
            self.lesson_file.write_text("# Tampered content\n", encoding="utf-8")
            drift_proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "reconcile",
                    "--ledger",
                    str(self.ledger_path),
                    "--repo-root",
                    str(self.tmp),
                    "--memory-url",
                    broker.url,
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(drift_proc.returncode, 1)
            drift_out = json.loads(drift_proc.stdout)
            self.assertFalse(drift_out["ok"])
            self.assertEqual(len(drift_out["drifted"]), 1)

            # Revoke emits superseding fact with valid_until and preserves ledger entry.
            rev_proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "revoke",
                    "--lesson-id",
                    "LESSON-2026-001",
                    "--reason",
                    "Superseded by upstream fix",
                    "--actor",
                    "security-reviewer",
                    "--ledger",
                    str(self.ledger_path),
                    "--memory-url",
                    broker.url,
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            rev_out = json.loads(rev_proc.stdout)
            self.assertTrue(rev_out["ok"])
            self.assertEqual(rev_out["record"]["state"], "revoked")
            self.assertTrue(rev_out["memory_broker"]["delivered"])
            last_fact = broker.received[-1]["body"]["facts"][0]
            self.assertIn("[REVOKED]", last_fact["fact"])
            self.assertIn("valid_until", last_fact)

            # Re-promoting revoked lesson with same receipt fails closed.
            self.lesson_file.write_text("# Lesson 001\nPin MCP tool schemas.\n", encoding="utf-8")
            self.assertEqual(compute_lesson_digest(self.lesson_file), self.digest)
            re_proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "promote",
                    "--lesson",
                    str(lesson_json),
                    "--receipt",
                    str(receipt_json),
                    "--lesson-file",
                    str(self.lesson_file),
                    "--ledger",
                    str(self.ledger_path),
                    "--memory-url",
                    broker.url,
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(re_proc.returncode, 1)
        finally:
            broker.close()

        # Graceful offline reporting when MemoryBroker port is unreachable.
        offline_ledger = self.tmp / "offline-ledger.json"
        lesson_json = self.tmp / "lesson.json"
        receipt_json = self.tmp / "receipt.json"
        offline_proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "promote",
                "--lesson",
                str(lesson_json),
                "--receipt",
                str(receipt_json),
                "--lesson-file",
                str(self.lesson_file),
                "--ledger",
                str(offline_ledger),
                "--memory-url",
                "http://127.0.0.1:1/api/memory/facts",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        offline_out = json.loads(offline_proc.stdout)
        self.assertTrue(offline_out["ok"])
        self.assertTrue(offline_out["memory_broker"]["offline"])
        self.assertFalse(offline_out["memory_broker"]["delivered"])

    def test_fail_closed_missing_author_guard_fake_commit_dry_run_and_batching(self) -> None:
        # Missing author rejected.
        no_author_lesson = self._valid_lesson()
        no_author_lesson.pop("author", None)
        no_author_receipt = self._valid_receipt()
        no_author_receipt.pop("author", None)
        with self.assertRaisesRegex(ValueError, "author"):
            validate_promotion_candidate(no_author_lesson, no_author_receipt, lesson_path=self.lesson_file)

        # Missing guard_passed rejected.
        no_guard_receipt = self._valid_receipt()
        no_guard_receipt.pop("guard_passed", None)
        with self.assertRaisesRegex(ValueError, "guard_passed"):
            validate_promotion_candidate(self._valid_lesson(), no_guard_receipt, lesson_path=self.lesson_file)

        # Non-SHA merge_commit rejected.
        bad_commit_receipt = self._valid_receipt()
        bad_commit_receipt["merge_commit"] = "not-a-commit"
        with self.assertRaisesRegex(ValueError, "merge_commit"):
            validate_promotion_candidate(self._valid_lesson(), bad_commit_receipt, lesson_path=self.lesson_file)

        # --dry-run must NOT write the ledger file.
        dry_ledger = self.tmp / "dry-ledger.json"
        lesson_json = self.tmp / "dry-lesson.json"
        receipt_json = self.tmp / "dry-receipt.json"
        lesson_json.write_text(json.dumps(self._valid_lesson()), encoding="utf-8")
        receipt_json.write_text(json.dumps(self._valid_receipt()), encoding="utf-8")
        dry_proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "promote",
                "--lesson",
                str(lesson_json),
                "--receipt",
                str(receipt_json),
                "--lesson-file",
                str(self.lesson_file),
                "--ledger",
                str(dry_ledger),
                "--dry-run",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertTrue(json.loads(dry_proc.stdout)["ok"])
        self.assertFalse(dry_ledger.exists())

        # Reconcile with >8 facts sends multiple batches and delivers all of them.
        broker = _MockMemoryBroker()
        try:
            batch_ledger_path = self.tmp / "batch-ledger.json"
            ledger = AdvisoryPromotionLedger(batch_ledger_path)
            for i in range(10):
                lf = self.tmp / "docs" / "security" / f"lesson-{i:03d}.md"
                lf.write_text(f"# Lesson {i}\n", encoding="utf-8")
                dg = hashlib.sha256(lf.read_bytes()).hexdigest()
                ls = self._valid_lesson()
                ls["lesson_id"] = f"LESSON-2026-{i:03d}"
                ls["digest"] = dg
                ls["repo_path"] = f"docs/security/lesson-{i:03d}.md"
                rc = self._valid_receipt()
                rc["receipt_id"] = f"rcpt-20261225-{i:03d}"
                rc["lesson_digest"] = dg
                ledger.promote(ls, rc, lesson_path=lf)
            rec_proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "reconcile",
                    "--ledger",
                    str(batch_ledger_path),
                    "--repo-root",
                    str(self.tmp),
                    "--memory-url",
                    broker.url,
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            rec_out = json.loads(rec_proc.stdout)
            self.assertTrue(rec_out["memory_broker"]["delivered"])
            self.assertEqual(rec_out["memory_broker"]["count"], 10)
            self.assertEqual(len(broker.received), 2)
        finally:
            broker.close()


if __name__ == "__main__":
    unittest.main()
