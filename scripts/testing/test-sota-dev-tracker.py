#!/usr/bin/env python3
"""Unit & integration tests for SOTA Beads/OpenSpec Dev Tracker (Slices 1 & 2).

Covers:
- scripts/ai/lib/dev_tracker.py: JSONL sync, SQLite read index (<50ms), mtime
  auto-rebuild, `ready` dependency ordering, `claim`, strictly owner-gated
  `accept` (rejecting agent actors), and OpenSpec `archive` (shutil.move).
- scripts/ai/aq-dev-tracker CLI subcommands.
- dashboard/backend/api/routes/pm.py: 15s TTL cache + `?refresh=1`, `/api/pm/ready`,
  `/api/pm/claim`, `/api/pm/accept` (FastAPI TestClient when available, plus
  direct async route verification so bare CI Python runners also exercise it).
- assets/aqos-progress-tracker.html: View Switcher tabs, 1-click Accept,
  Refresh Now, lane-claim badges, cache-latency badge.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
LIB_PATH = REPO_ROOT / "scripts" / "ai" / "lib" / "dev_tracker.py"
CLI_PATH = REPO_ROOT / "scripts" / "ai" / "aq-dev-tracker"
PM_ROUTE_PATH = REPO_ROOT / "dashboard" / "backend" / "api" / "routes" / "pm.py"
TRACKER_HTML_PATH = REPO_ROOT / "assets" / "aqos-progress-tracker.html"


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dev_tracker = _load_module("dev_tracker_under_test", LIB_PATH)


def _write_plan(root: Path, plan_id: str, items: list[dict], title: str = "Demo Plan") -> Path:
    plan_dir = root / ".agents" / "plans" / plan_id
    plan_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "plan": {
            "id": plan_id,
            "title": title,
            "owner": "hyperd",
            "goal": "Test goal",
        },
        "phases": [{"id": "p1", "name": "Phase 1", "order": 1}],
        "items": items,
    }
    tracker_path = plan_dir / "tracker.json"
    tracker_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return tracker_path


class DevTrackerCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cache_db = self.root / "cache" / "dev-tracker.sqlite"
        # Create a real test file inside temp repo to verify detection.tests
        test_file = self.root / "tests" / "test_ok.py"
        test_file.parent.mkdir(parents=True, exist_ok=True)
        test_file.write_text("assert True\n", encoding="utf-8")

        _write_plan(
            self.root,
            "alpha",
            [
                {
                    "id": "A1",
                    "name": "Accepted foundation",
                    "phase": "p1",
                    "kind": "slice",
                    "priority_lane": "p0-core",
                    "goal": "Base layer",
                    "deps": [],
                    "detection": {"tests": ["tests/test_ok.py"]},
                    "acceptance": {
                        "status": "accepted",
                        "by": "hyperd",
                        "date": "2026-12-24",
                        "note": "verified",
                        "approval_ref": {"record": ".agent/approvals/acceptance/attn-0000000000000001.json", "sha256": "0" * 64},
                    },
                },
                {
                    "id": "A2",
                    "name": "In-progress with verified tests",
                    "phase": "p1",
                    "kind": "slice",
                    "priority_lane": "p1-high",
                    "goal": "Middle layer",
                    "deps": ["A1"],
                    "detection": {"tests": ["tests/test_ok.py"]},
                    "acceptance": {"status": "pending", "by": None, "date": None, "note": ""},
                },
                {
                    "id": "A3",
                    "name": "Unblocked by A2 verified tests",
                    "phase": "p1",
                    "kind": "slice",
                    "priority_lane": "p2-normal",
                    "goal": "Top layer",
                    "deps": ["A2"],
                    "detection": {},
                    "acceptance": {"status": "pending", "by": None, "date": None, "note": ""},
                },
                {
                    "id": "A4",
                    "name": "Blocked by unstarted A3",
                    "phase": "p1",
                    "kind": "slice",
                    "priority_lane": "p0-urgent",
                    "goal": "Dependent on A3",
                    "deps": ["A3"],
                    "detection": {},
                    "acceptance": {"status": "pending", "by": None, "date": None, "note": ""},
                },
            ],
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sync_jsonl_and_fast_sqlite_query(self) -> None:
        res = dev_tracker.sync(repo_root=self.root, cache_db_path=self.cache_db)
        self.assertEqual(res["plans"], 1)
        self.assertEqual(res["issues"], 4)
        self.assertEqual(res["ready_count"], 2)  # A2 and A3

        jsonl_path = self.root / ".beads" / "issues.jsonl"
        self.assertTrue(jsonl_path.is_file())
        lines = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(lines), 4)
        by_id = {row["id"]: row for row in lines}
        self.assertEqual(by_id["alpha:A1"]["status"], "closed")
        self.assertEqual(by_id["alpha:A2"]["dependencies"], [{"depends_on_id": "alpha:A1", "type": "blocks"}])

        # Warm SQLite read must complete well under 50ms
        t0 = time.monotonic()
        ready = dev_tracker.get_ready_queue(repo_root=self.root, cache_db_path=self.cache_db)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        self.assertLess(elapsed_ms, 50.0, f"SQLite ready query took {elapsed_ms:.2f}ms (>50ms)")
        self.assertEqual([r["item_id"] for r in ready], ["A2", "A3"])

    def test_ready_dependency_ordering_and_lane_filter(self) -> None:
        dev_tracker.sync(repo_root=self.root, cache_db_path=self.cache_db)
        dev_tracker.claim_task("alpha", "A2", "codex", repo_root=self.root, cache_db_path=self.cache_db)

        all_ready = dev_tracker.get_ready_queue(repo_root=self.root, cache_db_path=self.cache_db)
        self.assertEqual([r["item_id"] for r in all_ready], ["A2", "A3"])
        self.assertEqual(all_ready[0]["claimed_by"], "codex")

        # Claude filter excludes items claimed by codex, includes unclaimed A3
        claude_ready = dev_tracker.get_ready_queue(lane="claude", repo_root=self.root, cache_db_path=self.cache_db)
        self.assertEqual([r["item_id"] for r in claude_ready], ["A3"])

        # Codex filter sees its own claim A2 + unclaimed A3
        codex_ready = dev_tracker.get_ready_queue(lane="codex", repo_root=self.root, cache_db_path=self.cache_db)
        self.assertEqual([r["item_id"] for r in codex_ready], ["A2", "A3"])

    def test_claim_validation_rejects_traversal_and_bad_lane(self) -> None:
        with self.assertRaises(ValueError):
            dev_tracker.claim_task("../escape", "A2", "codex", repo_root=self.root, cache_db_path=self.cache_db)
        with self.assertRaises(ValueError):
            dev_tracker.claim_task("alpha", "A2", "unknown-lane", repo_root=self.root, cache_db_path=self.cache_db)

    def test_owner_acceptance_rejects_agents_and_accepts_owner(self) -> None:
        for agent_actor in ("claude", "gemini", "codex", "qwen", "local", "bot", ""):
            with self.assertRaises(PermissionError):
                dev_tracker.record_owner_acceptance(
                    "alpha",
                    "A2",
                    owner=agent_actor,
                    note="self-sign attempt",
                    repo_root=self.root,
                    cache_db_path=self.cache_db,
                )

        res = dev_tracker.record_owner_acceptance(
            "alpha",
            "A2",
            owner="hyperd",
            note="Verified live",
            repo_root=self.root,
            cache_db_path=self.cache_db,
        )
        self.assertEqual(res["acceptance"]["status"], "proposed")
        self.assertEqual(res["acceptance"]["by"], "hyperd")
        self.assertEqual(res["approval_status"], "proposed_pending_aq_approve")
        self.assertFalse((self.root / ".agent" / "approvals" / "acceptance").exists())

        # Verify tracked tracker.json stays untouched (aq-pm-tracker --check stays green!)
        manifest = json.loads((self.root / ".agents" / "plans" / "alpha" / "tracker.json").read_text(encoding="utf-8"))
        a2 = next(it for it in manifest["items"] if it["id"] == "A2")
        self.assertEqual(a2["acceptance"]["status"], "pending")
        self.assertNotIn("status", a2)
        self.assertNotIn("approval_ref", a2["acceptance"])

        # Verify aq-pm-tracker --check exits 0 on a plan after record_owner_acceptance
        _write_plan(
            self.root,
            "clean-check",
            [
                {
                    "id": "C1",
                    "name": "Checkable slice",
                    "phase": "p1",
                    "kind": "slice",
                    "goal": "Verify --check stays green",
                    "validation_goal": "Passes aq-pm-tracker --check",
                    "deps": [],
                    "detection": {},
                    "acceptance": {"status": "pending", "by": None, "date": None, "note": ""},
                }
            ],
        )
        dev_tracker.record_owner_acceptance("clean-check", "C1", owner="hyperd", note="ok", repo_root=self.root)
        check_proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "ai" / "aq-pm-tracker"), str(self.root / ".agents" / "plans" / "clean-check"), "--check"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(check_proc.returncode, 0, f"aq-pm-tracker --check failed: {check_proc.stdout} {check_proc.stderr}")

        # Verify audit log written
        audit_lines = (self.root / ".beads" / "owner-acceptances.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(audit_lines), 2)
        audit_row = json.loads(audit_lines[0])
        self.assertEqual(audit_row["plan_id"], "alpha")
        self.assertEqual(audit_row["item_id"], "A2")
        self.assertEqual(audit_row["by"], "hyperd")

        # Refuses to overwrite an item that already carries a verified approval_ref
        with self.assertRaises(ValueError):
            dev_tracker.record_owner_acceptance("alpha", "A1", owner="hyperd", repo_root=self.root)

    def test_unicode_preserved_and_projected_shipped_excluded_from_ready(self) -> None:
        _write_plan(
            self.root,
            "uni",
            [
                {
                    "id": "U1",
                    "name": "Phase A → Phase B",
                    "phase": "p1",
                    "kind": "slice",
                    "goal": "Preserve → unicode",
                    "deps": [],
                    "detection": {},
                    "acceptance": {"status": "pending", "by": None, "date": None, "note": ""},
                },
                {
                    "id": "U2",
                    "name": "Already shipped in git",
                    "phase": "p1",
                    "kind": "slice",
                    "goal": "Shipped item",
                    "deps": [],
                    "detection": {},
                    "acceptance": {"status": "pending", "by": None, "date": None, "note": ""},
                },
            ],
        )
        dev_tracker.record_owner_acceptance(
            "uni", "U1", owner="hyperd", note="Verified → ok", repo_root=self.root, cache_db_path=self.cache_db
        )
        raw = (self.root / ".agents" / "plans" / "uni" / "tracker.json").read_text(encoding="utf-8")
        self.assertIn("→", raw)
        self.assertNotIn("\\u2192", raw)
        audit_raw = (self.root / ".beads" / "owner-acceptances.jsonl").read_text(encoding="utf-8")
        self.assertIn("Verified → ok", audit_raw)

        # Sync with projected_data marking U2 as SHIPPED -> must not appear in ready queue
        dev_tracker.sync(
            repo_root=self.root,
            cache_db_path=self.cache_db,
            write_jsonl=False,
            projected_data={"plans": [{"id": "uni", "items": [{"id": "U2", "status": "SHIPPED"}]}]},
        )
        ready_ids = {r["beads_id"] for r in dev_tracker.get_ready_queue(repo_root=self.root, cache_db_path=self.cache_db)}
        self.assertNotIn("uni:U2", ready_ids)

    def test_openspec_archive_lifecycle(self) -> None:
        # Incomplete plan refused without --force-deferred
        with self.assertRaises(ValueError):
            dev_tracker.archive_plan("alpha", repo_root=self.root, cache_db_path=self.cache_db)

        # --force-deferred requires a non-empty reason
        with self.assertRaises(ValueError):
            dev_tracker.archive_plan("alpha", force_deferred=True, reason="", repo_root=self.root, cache_db_path=self.cache_db)

        # Force-deferred with reason moves plan to .agents/archive/<YYYYMMDD>-alpha (never deletes)
        res = dev_tracker.archive_plan(
            "alpha",
            force_deferred=True,
            reason="Superseded by v2",
            repo_root=self.root,
            cache_db_path=self.cache_db,
        )
        self.assertFalse((self.root / ".agents" / "plans" / "alpha").exists())
        dest = self.root / res["destination"]
        self.assertTrue(dest.is_dir())
        self.assertTrue((dest / "tracker.json").is_file())

    def test_cli_end_to_end(self) -> None:
        base_cmd = [sys.executable, str(CLI_PATH), "--repo-root", str(self.root), "--cache-db", str(self.cache_db)]
        r_sync = subprocess.run([*base_cmd, "sync", "--json"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(r_sync.stdout)["issues"], 4)

        r_ready = subprocess.run([*base_cmd, "ready", "--json"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(r_ready.stdout)["count"], 2)

        r_claim = subprocess.run(
            [*base_cmd, "claim", "alpha", "A2", "--lane", "gemini", "--json"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(r_claim.stdout)["lane"], "gemini")

        r_bad_accept = subprocess.run(
            [*base_cmd, "accept", "alpha", "A2", "--by", "gemini"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_bad_accept.returncode, 3)

        r_ok_accept = subprocess.run(
            [*base_cmd, "accept", "alpha", "A2", "--by", "hyperd", "--note", "CLI accept", "--json"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(r_ok_accept.stdout)["acceptance"]["by"], "hyperd")

        r_status = subprocess.run([*base_cmd, "status", "--json"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(r_status.stdout)["plans"], 1)


class PmRouteApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _write_plan(
            self.root,
            "beta",
            [
                {
                    "id": "B1",
                    "name": "Beta task",
                    "phase": "p1",
                    "kind": "slice",
                    "goal": "Ship beta",
                    "deps": [],
                    "detection": {},
                    "acceptance": {"status": "pending", "by": None, "date": None, "note": ""},
                }
            ],
        )
        # Stub aq-pm-tracker CLI in temp repo so /api/pm/progress stays fast and isolated
        cli_dir = self.root / "scripts" / "ai"
        cli_dir.mkdir(parents=True, exist_ok=True)
        (cli_dir / "aq-pm-tracker").write_text("#!/usr/bin/env python3\nprint('{}')\n", encoding="utf-8")

        self._orig_xdg = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(self.root / "xdg-cache")

    def tearDown(self) -> None:
        if self._orig_xdg is None:
            os.environ.pop("XDG_CACHE_HOME", None)
        else:
            os.environ["XDG_CACHE_HOME"] = self._orig_xdg
        self._tmp.cleanup()

    def _load_pm_with_mock_subprocess(self):
        pm = _load_module("pm_route_sota_test", PM_ROUTE_PATH)
        pm._REPO_ROOT = self.root
        pm._TRACKER_CLI = self.root / "scripts" / "ai" / "aq-pm-tracker"
        pm._DEV_TRACKER_LIB_DIR = LIB_PATH.parent
        pm._DEV_TRACKER_STATE["mod"] = None
        pm._invalidate_progress_cache()

        call_count = {"n": 0}
        payload = json.dumps(
            {
                "generated_at": "2026-12-24T00:00:00Z",
                "source_health": "complete",
                "rollup_authoritative": True,
                "program_rollup_pct": 50,
                "plans": [
                    {
                        "id": "beta",
                        "title": "Demo Plan",
                        "rollup_pct": 50,
                        "shipped": 0,
                        "total": 1,
                        "phases": [{"id": "p1", "name": "Phase 1"}],
                        "items": [{"id": "B1", "name": "Beta task", "phase": "p1", "status": "IN-PROGRESS", "pct": 60}],
                    }
                ],
            }
        ).encode("utf-8")

        class _FakeProc:
            returncode = 0

            async def communicate(self):
                return payload, b""

        async def _fake_exec(*_a, **_k):
            call_count["n"] += 1
            return _FakeProc()

        orig_exec = pm.asyncio.create_subprocess_exec
        pm.asyncio.create_subprocess_exec = _fake_exec
        self.addCleanup(setattr, pm.asyncio, "create_subprocess_exec", orig_exec)
        return pm, call_count

    def test_fastapi_routes_cache_ready_claim_and_owner_accept(self) -> None:
        try:
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
        except ImportError:
            self._run_direct_async_fallback()
            return

        pm, call_count = self._load_pm_with_mock_subprocess()
        app = FastAPI()
        app.include_router(pm.router, prefix="/api")
        client = TestClient(app)

        # 1st /api/pm/progress -> cache miss
        r1 = client.get("/api/pm/progress")
        self.assertEqual(r1.status_code, 200)
        b1 = r1.json()
        self.assertFalse(b1["dev_tracker"]["cache_hit"])
        self.assertEqual(b1["dev_tracker"]["ready_count"], 1)
        self.assertEqual(call_count["n"], 1)

        # 2nd /api/pm/progress -> cache hit (<20ms typical) without re-running subprocess
        r2 = client.get("/api/pm/progress")
        self.assertEqual(r2.status_code, 200)
        b2 = r2.json()
        self.assertTrue(b2["dev_tracker"]["cache_hit"])
        self.assertEqual(call_count["n"], 1)

        # ?refresh=1 bypasses TTL cache
        r3 = client.get("/api/pm/progress?refresh=1")
        self.assertEqual(r3.status_code, 200)
        self.assertFalse(r3.json()["dev_tracker"]["cache_hit"])
        self.assertEqual(call_count["n"], 2)

        # GET /api/pm/ready
        r_ready = client.get("/api/pm/ready")
        self.assertEqual(r_ready.status_code, 200)
        self.assertEqual(r_ready.json()["count"], 1)

        # POST /api/pm/claim
        r_claim = client.post("/api/pm/claim", json={"plan_id": "beta", "item_id": "B1", "lane": "claude"})
        self.assertEqual(r_claim.status_code, 200)
        self.assertEqual(r_claim.json()["claim"]["lane"], "claude")
        # Claim invalidated TTL cache
        r4 = client.get("/api/pm/progress")
        self.assertFalse(r4.json()["dev_tracker"]["cache_hit"])
        self.assertIn("beta:B1", r4.json()["dev_tracker"]["claims"])

        # POST /api/pm/accept rejects non-owner agent with 403
        r_forbid = client.post(
            "/api/pm/accept",
            json={"plan_id": "beta", "item_id": "B1", "by": "claude", "note": "agent attempt"},
        )
        self.assertEqual(r_forbid.status_code, 403)
        self.assertNotIn("PermissionError", r_forbid.text)

        # POST /api/pm/accept rejects traversal with 400
        r_bad = client.post(
            "/api/pm/accept",
            json={"plan_id": "../etc", "item_id": "B1", "by": "hyperd"},
        )
        self.assertEqual(r_bad.status_code, 400)

        # POST /api/pm/accept succeeds for hyperd
        r_ok = client.post(
            "/api/pm/accept",
            json={"plan_id": "beta", "item_id": "B1", "by": "hyperd", "note": "UI accept"},
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.json()["acceptance"]["by"], "hyperd")

    def _run_direct_async_fallback(self) -> None:
        """Fallback for bare CI python without fastapi/httpx installed."""
        import types

        fa: Any = types.ModuleType("fastapi")

        class _R:
            def __init__(self, **_k):
                pass

            def get(self, *_a, **_k):
                return lambda f: f

            def post(self, *_a, **_k):
                return lambda f: f

        class _E(Exception):
            def __init__(self, status_code=500, detail=""):
                self.status_code, self.detail = status_code, detail

        fa.APIRouter = _R
        fa.HTTPException = _E
        fa.Request = object
        orig_fa = sys.modules.get("fastapi")
        sys.modules["fastapi"] = fa
        try:
            pm, call_count = self._load_pm_with_mock_subprocess()
            b1 = asyncio.run(pm.get_pm_progress())
            self.assertFalse(b1["dev_tracker"]["cache_hit"])
            b2 = asyncio.run(pm.get_pm_progress())
            self.assertTrue(b2["dev_tracker"]["cache_hit"])
            self.assertEqual(call_count["n"], 1)

            with self.assertRaises(_E) as ctx:
                asyncio.run(pm.post_pm_accept({"plan_id": "beta", "item_id": "B1", "by": "claude"}, None))
            self.assertEqual(ctx.exception.status_code, 403)

            ok = asyncio.run(pm.post_pm_accept({"plan_id": "beta", "item_id": "B1", "by": "hyperd"}, None))
            self.assertTrue(ok["ok"])
        finally:
            if orig_fa is None:
                sys.modules.pop("fastapi", None)
            else:
                sys.modules["fastapi"] = orig_fa


class UiContractTests(unittest.TestCase):
    def test_tracker_html_has_views_accept_and_safe_dom(self) -> None:
        doc = TRACKER_HTML_PATH.read_text(encoding="utf-8")
        for token in (
            'id="tab-plans"',
            'id="tab-kanban"',
            'id="tab-ready"',
            'id="refresh-now-btn"',
            'id="cache-badge"',
            "READY_ENDPOINT = '/api/pm/ready'",
            "ACCEPT_ENDPOINT = '/api/pm/accept'",
            "CLAIM_ENDPOINT = '/api/pm/claim'",
            "✓ Accept",
            "Awaiting Owner Accept",
            "document.createElement",
            "lane-badge",
        ):
            self.assertIn(token, doc)


if __name__ == "__main__":
    unittest.main()
