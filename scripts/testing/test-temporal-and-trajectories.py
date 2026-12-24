#!/usr/bin/env python3
"""Unit and contract tests for Milestone A: Temporal Durable Runner & Trajectory Collector."""
from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AI_LIB_DIR = REPO_ROOT / "scripts" / "ai" / "lib"
HC_DIR = REPO_ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
for _p in (str(AI_LIB_DIR), str(HC_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import temporal_runner
import trajectory_collector
from telemetry.otel_genai import build_openlineage_learning_event


def _unused_loopback_address() -> str:
    """Bind and release an ephemeral port so tests have a guaranteed-closed loopback address."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"127.0.0.1:{port}"


class TemporalRunnerTests(unittest.TestCase):
    def test_resolve_address_prefers_env_and_reads_nix_ssot(self) -> None:
        old = os.environ.get("TEMPORAL_ADDRESS")
        try:
            os.environ["TEMPORAL_ADDRESS"] = "127.0.0.1:17233"
            self.assertEqual(temporal_runner.resolve_temporal_address(), "127.0.0.1:17233")
            os.environ.pop("TEMPORAL_ADDRESS", None)
            resolved = temporal_runner.resolve_temporal_address(repo_root=REPO_ROOT)
            self.assertTrue(resolved.startswith("127.0.0.1:"))
            self.assertEqual(resolved.split(":")[1], "7233")
        finally:
            if old is None:
                os.environ.pop("TEMPORAL_ADDRESS", None)
            else:
                os.environ["TEMPORAL_ADDRESS"] = old

    def test_offline_fallback_is_honest_and_fail_closed_raises(self) -> None:
        closed_addr = _unused_loopback_address()
        with tempfile.TemporaryDirectory() as tmp:
            jdir = Path(tmp) / "journals"
            runner = temporal_runner.TemporalAgentRunner(
                address=closed_addr,
                journal_dir=jdir,
                timeout_s=0.5,
            )
            st = runner.status()
            self.assertTrue(st["ok"])
            self.assertEqual(st["backend"], "durable_step_journal_fallback")
            self.assertFalse(st["temporal_reachable"])
            self.assertIsNotNone(st["fallback_reason"])

            with self.assertRaises(temporal_runner.TemporalUnavailableError):
                runner.submit(task="strict task", lane="codex", fail_closed=True)

            sub = runner.submit(task="offline durable task", lane="codex", workflow_id="wf-offline-1")
            self.assertTrue(sub["ok"])
            self.assertEqual(sub["backend"], "durable_step_journal_fallback")
            self.assertEqual(sub["status"], "JOURNALED_FALLBACK")
            self.assertEqual(sub["workflow_id"], "wf-offline-1")

            listed = runner.list_workflows()
            self.assertEqual(listed["backend"], "durable_step_journal_fallback")
            self.assertEqual(listed["count"], 1)
            self.assertEqual(listed["workflows"][0]["workflow_id"], "wf-offline-1")

            desc = runner.describe("wf-offline-1")
            self.assertTrue(desc["ok"])
            self.assertEqual(desc["backend"], "durable_step_journal_fallback")

    def test_execute_durable_step_is_idempotent(self) -> None:
        closed_addr = _unused_loopback_address()
        calls = 0

        def _work() -> dict[str, int]:
            nonlocal calls
            calls += 1
            return {"count": calls}

        with tempfile.TemporaryDirectory() as tmp:
            jdir = Path(tmp) / "journals"
            r1 = temporal_runner.execute_durable_step(
                "wf-step-1", "step-a", _work, journal_dir=jdir, address=closed_addr
            )
            r2 = temporal_runner.execute_durable_step(
                "wf-step-1", "step-a", _work, journal_dir=jdir, address=closed_addr
            )
            self.assertEqual(calls, 1)
            self.assertEqual(r1["backend"], "durable_step_journal_fallback")
            self.assertEqual(r1["result"], {"count": 1})
            self.assertEqual(r2["result"], {"count": 1})

    def test_cli_status_submit_list_reconcile_offline(self) -> None:
        closed_addr = _unused_loopback_address()
        cli = REPO_ROOT / "scripts" / "ai" / "aq-temporal-run"
        with tempfile.TemporaryDirectory() as tmp:
            jdir = Path(tmp) / "journals"
            # Seed an orphan running step to verify reconcile
            jdir.mkdir(parents=True, exist_ok=True)
            orphan = jdir / "wf-orphan.jsonl"
            orphan.write_text(
                json.dumps(
                    {
                        "ts": "2026-12-24T00:00:00+00:00",
                        "workflow_id": "wf-orphan",
                        "step_id": "run-1",
                        "status": "running",
                        "boot_id": "old-boot-id-0000",
                        "pid": 99999999,
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            base = [sys.executable, str(cli), "--address", closed_addr, "--journal-dir", str(jdir)]

            p_status = subprocess.run([*base, "status", "--json"], capture_output=True, text=True, check=True)
            st = json.loads(p_status.stdout)
            self.assertEqual(st["backend"], "durable_step_journal_fallback")

            p_fail = subprocess.run(
                [*base, "submit", "--task", "must fail", "--lane", "codex", "--fail-closed", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_fail.returncode, 2)

            p_sub = subprocess.run(
                [*base, "submit", "--task", "cli task", "--lane", "gemini", "--workflow-id", "wf-cli-1", "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            sub = json.loads(p_sub.stdout)
            self.assertEqual(sub["backend"], "durable_step_journal_fallback")
            self.assertEqual(sub["workflow_id"], "wf-cli-1")

            p_list = subprocess.run([*base, "list", "--json"], capture_output=True, text=True, check=True)
            listed = json.loads(p_list.stdout)
            self.assertGreaterEqual(listed["count"], 2)

            p_rec = subprocess.run([*base, "reconcile", "--json"], capture_output=True, text=True, check=True)
            rec = json.loads(p_rec.stdout)
            self.assertEqual(rec["journal_reconcile"]["reconciled_count"], 1)

    def test_live_temporal_cli_backend_path(self) -> None:
        """Simulate a reachable Temporal TCP port + stubbed temporal CLI binary."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", 0))
            srv.listen(5)
            port = srv.getsockname()[1]
            addr = f"127.0.0.1:{port}"

            with tempfile.TemporaryDirectory() as tmp:
                stub_cli = Path(tmp) / "temporal-stub"
                stub_cli.write_text(
                    "#!/usr/bin/env python3\n"
                    "import json, sys\n"
                    "args = sys.argv[1:]\n"
                    "if args[:2] == ['workflow', 'start']:\n"
                    "    print(json.dumps({'runId': 'run-live-1234'}))\n"
                    "elif args[:2] == ['workflow', 'list']:\n"
                    "    print(json.dumps([{'execution': {'workflowId': 'wf-live-1', 'runId': 'run-live-1234'}, 'type': {'name': 'DurableAgentWorkflow'}, 'status': 'RUNNING', 'taskQueue': 'ouros-agent-tasks'}]))\n"
                    "elif args[:2] == ['workflow', 'describe']:\n"
                    "    print(json.dumps({'workflowExecutionInfo': {'status': 'RUNNING'}}))\n"
                    "elif args[:3] == ['operator', 'namespace', 'describe']:\n"
                    "    print('NamespaceInfo.Name default')\n"
                    "else:\n"
                    "    print('{}')\n",
                    encoding="utf-8",
                )
                os.chmod(stub_cli, 0o700)
                old_cli = os.environ.get("TEMPORAL_CLI_BIN")
                os.environ["TEMPORAL_CLI_BIN"] = str(stub_cli)
                try:
                    runner = temporal_runner.TemporalAgentRunner(
                        address=addr,
                        journal_dir=Path(tmp) / "journals",
                    )
                    st = runner.status()
                    self.assertEqual(st["backend"], "temporal_cli")
                    self.assertTrue(st["temporal_reachable"])
                    self.assertTrue(st["namespace_registered"])

                    sub = runner.submit(task="live temporal task", lane="codex", workflow_id="wf-live-1")
                    self.assertEqual(sub["backend"], "temporal_cli")
                    self.assertEqual(sub["run_id"], "run-live-1234")

                    listed = runner.list_workflows()
                    self.assertEqual(listed["backend"], "temporal_cli")
                    self.assertEqual(listed["count"], 1)
                    self.assertEqual(listed["workflows"][0]["workflow_id"], "wf-live-1")
                finally:
                    if old_cli is None:
                        os.environ.pop("TEMPORAL_CLI_BIN", None)
                    else:
                        os.environ["TEMPORAL_CLI_BIN"] = old_cli


class TrajectoryCollectorTests(unittest.TestCase):
    def test_gate_rejects_poisoned_unverified_self_reviewed_and_accepts_verified_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rdir = root / "receipts"
            revdir = rdir / "revocations"
            sdir = root / "spools"
            out_jsonl = root / "out" / "trajectories.jsonl"
            rdir.mkdir(parents=True)
            revdir.mkdir(parents=True)
            sdir.mkdir(parents=True)

            # 1. Valid independently reviewed PASS receipt
            (rdir / "valid.json").write_text(
                json.dumps(
                    {
                        "pr": 1001,
                        "reviewed_head_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                        "author_lane": "gemini",
                        "reviewer_lane": "claude",
                        "verdict": "PASS",
                    }
                ),
                encoding="utf-8",
            )
            # 2. Self-reviewed receipt (must be REJECTED)
            (rdir / "self_reviewed.json").write_text(
                json.dumps(
                    {
                        "pr": 1002,
                        "reviewed_head_sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                        "author_lane": "gemini",
                        "reviewer_lane": "gemini",
                        "verdict": "PASS",
                    }
                ),
                encoding="utf-8",
            )
            # 3. Poisoned receipt (must be REJECTED)
            (rdir / "poisoned.json").write_text(
                json.dumps(
                    {
                        "pr": 1003,
                        "reviewed_head_sha": "cccccccccccccccccccccccccccccccccccccccc",
                        "author_lane": "codex",
                        "reviewer_lane": "claude",
                        "verdict": "PASS",
                        "poisoned": True,
                    }
                ),
                encoding="utf-8",
            )
            # 4. Unverified receipt (must be REJECTED)
            (rdir / "unverified.json").write_text(
                json.dumps(
                    {
                        "pr": 1004,
                        "reviewed_head_sha": "dddddddddddddddddddddddddddddddddddddddd",
                        "author_lane": "codex",
                        "reviewer_lane": "gemini",
                        "verdict": "PASS",
                        "verified": False,
                    }
                ),
                encoding="utf-8",
            )
            # 5. Revoked receipt (must be REJECTED)
            (rdir / "revoked_candidate.json").write_text(
                json.dumps(
                    {
                        "pr": 1005,
                        "reviewed_head_sha": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                        "author_lane": "codex",
                        "reviewer_lane": "claude",
                        "verdict": "PASS",
                    }
                ),
                encoding="utf-8",
            )
            (revdir / "pr1005.json").write_text(
                json.dumps(
                    {
                        "pr": 1005,
                        "reviewed_head_sha": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                        "reason": "hand-minted",
                        "revoked_at": "2026-12-24T00:00:00Z",
                    }
                ),
                encoding="utf-8",
            )
            # 6. Non-PASS verdict (must be REJECTED)
            (rdir / "rejected_verdict.json").write_text(
                json.dumps(
                    {
                        "pr": 1006,
                        "reviewed_head_sha": "ffffffffffffffffffffffffffffffffffffffff",
                        "author_lane": "codex",
                        "reviewer_lane": "claude",
                        "verdict": "REQUEST_CHANGES",
                    }
                ),
                encoding="utf-8",
            )

            # Spool entries: one clean positive with secrets to scrub, plus 4 rejected classes
            spool_lines = [
                {
                    "openlineage": build_openlineage_learning_event(
                        run_id="run-good-1",
                        job_name="experience.implementer",
                        model="qwen-local",
                        outcome="success",
                        verified=True,
                        poisoned=False,
                        author_run_ids=["run-good-1"],
                        reviewed_run_ids=["rev-claude-1"],
                    ),
                    "author_lane": "qwen",
                    "reviewer_lane": "claude",
                    "prompt": "Rotate api_key=supersecret123 and Bearer abcdefghijklmno12345",
                    "response": "Removed sk-proj-1234567890abcdef and ghp_123456789012345678901234567890123456 safely.",
                },
                {
                    "openlineage": build_openlineage_learning_event(
                        run_id="run-infra-err",
                        job_name="experience.implementer",
                        model="qwen-local",
                        outcome="failure",
                        attribution="infrastructure_error",
                        attribution_supplied=True,
                        verified=True,
                        author_run_ids=["run-infra-err"],
                        reviewed_run_ids=["rev-1"],
                    ),
                    "author_lane": "qwen",
                    "reviewer_lane": "claude",
                },
                {
                    "openlineage": build_openlineage_learning_event(
                        run_id="run-infeasible",
                        job_name="experience.implementer",
                        model="qwen-local",
                        outcome="failure",
                        attribution="infeasible",
                        attribution_supplied=True,
                        verified=True,
                        author_run_ids=["run-infeasible"],
                        reviewed_run_ids=["rev-2"],
                    ),
                    "author_lane": "qwen",
                    "reviewer_lane": "claude",
                },
                {
                    "openlineage": build_openlineage_learning_event(
                        run_id="run-cancelled",
                        job_name="experience.implementer",
                        model="qwen-local",
                        outcome="failure",
                        attribution="cancelled",
                        attribution_supplied=True,
                        verified=True,
                        author_run_ids=["run-cancelled"],
                        reviewed_run_ids=["rev-3"],
                    ),
                    "author_lane": "qwen",
                    "reviewer_lane": "claude",
                },
                {
                    "openlineage": build_openlineage_learning_event(
                        run_id="run-self-rev",
                        job_name="experience.implementer",
                        model="qwen-local",
                        outcome="success",
                        verified=True,
                        author_run_ids=["run-self-rev"],
                        reviewed_run_ids=["run-self-rev"],
                    ),
                    "author_lane": "qwen",
                    "reviewer_lane": "qwen",
                },
            ]
            (sdir / "exp.jsonl").write_text(
                "\n".join(json.dumps(x) for x in spool_lines) + "\n",
                encoding="utf-8",
            )

            res = trajectory_collector.collect_verified_trajectories(
                repo_root=root,
                output_path=out_jsonl,
                receipts_dir=rdir,
                receipts_ref=None,
                spool_dir=sdir,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["exported"], 2)
            self.assertEqual(res["rejected"], 9)
            self.assertGreaterEqual(res["secrets_scrubbed"], 4)

            # Verify strict 0600 permissions
            mode = stat.S_IMODE(out_jsonl.stat().st_mode)
            self.assertEqual(mode, 0o600)

            rows = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertIn("messages", row)
                self.assertIn("metadata", row)
                self.assertNotEqual(row["metadata"]["author_lane"], row["metadata"]["reviewer_lane"])

            raw_export = out_jsonl.read_text(encoding="utf-8")
            self.assertNotIn("supersecret123", raw_export)
            self.assertNotIn("abcdefghijklmno12345", raw_export)
            self.assertNotIn("sk-proj-1234567890abcdef", raw_export)
            self.assertNotIn("ghp_123456789012345678901234567890123456", raw_export)
            self.assertIn("[REDACTED]", raw_export)


class NixTimerAndPackagingContractTests(unittest.TestCase):
    def test_ai_stack_idle_weekly_timer_contract(self) -> None:
        text = (REPO_ROOT / "nix" / "modules" / "roles" / "ai-stack.nix").read_text(encoding="utf-8")
        self.assertIn("systemd.services.ai-trajectory-collect", text)
        self.assertIn("systemd.timers.ai-trajectory-collect", text)
        idx = text.index("systemd.services.ai-trajectory-collect")
        block = text[idx : idx + 1200]
        self.assertIn('CPUSchedulingPolicy = "idle";', block)
        self.assertIn('IOSchedulingClass = "idle";', block)
        self.assertIn("Nice = 19;", block)
        self.assertIn('wantedBy = ["timers.target"];', block)

    def test_ouros_branding_packages_clis(self) -> None:
        text = (REPO_ROOT / "nix" / "modules" / "core" / "ouros-branding.nix").read_text(encoding="utf-8")
        self.assertIn("aq-temporal-run", text)
        self.assertIn("temporal_runner.py", text)
        self.assertIn("aq-trajectory-collect", text)
        self.assertIn("trajectory_collector.py", text)


if __name__ == "__main__":
    unittest.main()
