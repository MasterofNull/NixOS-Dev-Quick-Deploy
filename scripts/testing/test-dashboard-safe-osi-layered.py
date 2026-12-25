#!/usr/bin/env python3
"""Regression guard for dashboard-safe phase 0 OSI-layer health checks.

Ensures host-only repo-fixture checks are cleanly gated out of dashboard-safe
execution (with matching SKIP entries in _dashboard_safe_host_only_skips),
while host mode and live runtime OSI probes remain intact.
"""

from __future__ import annotations

import inspect
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "testing"))

from harness_qa.core.context import RunContext
from harness_qa.phases import phase0

_CHECK_ID_RE = re.compile(r'["\'](\d+(?:\.\d+)+)["\']')

_HOST_ONLY_FIXTURE_CHECKS = {
    phase0._check_token_usage_coverage,
    phase0._check_aq_eval_harness,
    phase0._check_round_decision_authorization,
    phase0._check_registry_lookup_compatibility,
    phase0._check_local_direct_health_contract,
    phase0._check_factory_gate_install,
    phase0._check_factory_gate_retrofit,
    phase0._check_factory_readiness_preflight,
    phase0._check_capability_outcome_resolver,
    phase0._check_factory_ci_pack,
    phase0._check_herdr_presentation_projection,
    phase0._check_hermetic_candidate_eval,
    phase0._check_ecc_p2_approval_gated_cd,
    phase0._check_durable_triage_engine,
    phase0._check_pi_agent_streaming_canvas,
}

_REQUIRED_LIVE_OSI_CHECKS = {
    phase0._check_services,
    phase0._check_no_failed_units,
    phase0._check_timers,
    phase0._check_ports,
    phase0._check_grafana_port,
    phase0._check_qdrant_docs,
    phase0._check_apparmor,
    phase0._check_inference,
    phase0._check_routing,
    phase0._check_dag_executor,
    phase0._check_dashboard_program_progress,
}


class DashboardSafeOsiLayeredTests(unittest.TestCase):
    def setUp(self) -> None:
        self.host_ctx = RunContext(repo_root=ROOT, dashboard_safe=False)
        self.safe_ctx = RunContext(repo_root=ROOT, dashboard_safe=True)
        self.host_plan = phase0._plan(self.host_ctx)
        self.safe_plan = phase0._plan(self.safe_ctx)

    def test_host_plan_preserves_all_host_fixture_checks(self) -> None:
        host_set = set(self.host_plan)
        missing = sorted(fn.__name__ for fn in _HOST_ONLY_FIXTURE_CHECKS - host_set)
        self.assertEqual(missing, [], f"host mode must keep all host-fixture checks: {missing}")

    def test_dashboard_safe_gates_host_fixture_checks(self) -> None:
        safe_set = set(self.safe_plan)
        leaked = sorted(fn.__name__ for fn in _HOST_ONLY_FIXTURE_CHECKS & safe_set)
        self.assertEqual(leaked, [], f"dashboard-safe plan must gate host-only fixtures: {leaked}")

    def test_dashboard_safe_preserves_live_runtime_osi_probes(self) -> None:
        safe_set = set(self.safe_plan)
        missing = sorted(fn.__name__ for fn in _REQUIRED_LIVE_OSI_CHECKS - safe_set)
        self.assertEqual(missing, [], f"dashboard-safe plan must never skip live OSI probes: {missing}")

    def test_every_gated_check_has_matching_skip_entry(self) -> None:
        skips = phase0._dashboard_safe_host_only_skips()
        skip_ids = [item.id for item in skips]
        self.assertEqual(len(skip_ids), len(set(skip_ids)), "duplicate check IDs in _dashboard_safe_host_only_skips()")
        self.assertTrue(
            all(item.status.value == "SKIP" for item in skips),
            "all host-only skip entries must have SKIP status",
        )

        skip_id_set = set(skip_ids)
        gated_out = [fn for fn in self.host_plan if fn not in self.safe_plan]
        self.assertTrue(gated_out, "expected host-only checks gated out of dashboard-safe plan")

        missing_skips: list[str] = []
        for fn in gated_out:
            src = inspect.getsource(fn)
            emitted_ids = set(_CHECK_ID_RE.findall(src))
            if not (emitted_ids & skip_id_set):
                missing_skips.append(f"{fn.__name__} (ids={sorted(emitted_ids)})")
        self.assertEqual(
            missing_skips,
            [],
            f"every check gated by `if not ctx.dashboard_safe:` needs a matching SKIP entry: {missing_skips}",
        )

    def test_dashboard_safe_plan_forbids_bwrap_require_checks(self) -> None:
        offenders: list[str] = []
        for fn in self.safe_plan:
            src = inspect.getsource(fn)
            if "AQ_CONFINE_REQUIRE" in src:
                offenders.append(fn.__name__)
        self.assertEqual(
            offenders,
            [],
            f"checks requiring bwrap confinement (AQ_CONFINE_REQUIRE) cannot run under dashboard AppArmor: {offenders}",
        )

    def test_0_10_40_runs_live_http_without_host_subprocess_in_dashboard_safe(self) -> None:
        def fake_http_get(url: str, timeout: int = 5):
            if url.endswith("/assets/aqos-progress-tracker.html"):
                return 200, "<html>/api/pm/progress</html>"
            return 200, '<html><button id="tab-program">Program</button></html>'

        with (
            mock.patch.object(
                phase0.subprocess,
                "run",
                side_effect=AssertionError("host subprocess must not run in dashboard_safe"),
            ),
            mock.patch.object(phase0, "http_get", side_effect=fake_http_get) as patched_get,
        ):
            results = phase0._check_dashboard_program_progress(self.safe_ctx)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].id, "0.10.40")
        self.assertEqual(results[0].status.value, "PASS")
        self.assertEqual(patched_get.call_count, 2)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(DashboardSafeOsiLayeredTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
