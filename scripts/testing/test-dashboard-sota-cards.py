#!/usr/bin/env python3
"""Contract tests for the SOTA Dashboard Monitoring Cards Redesign & Dead-Card Fix."""

from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DASHBOARD_HTML = ROOT / "dashboard.html"
DASHBOARD_JS = ROOT / "assets" / "dashboard.js"


def _extract_js_function(source: str, func_name: str) -> str:
    """Extract a top-level JS function body by brace matching."""
    pattern = re.compile(rf"(?:async\s+)?function\s+{re.escape(func_name)}\s*\([^)]*\)\s*\{{")
    match = pattern.search(source)
    if not match:
        raise AssertionError(f"Function {func_name!r} not found in assets/dashboard.js")
    start = match.start()
    depth = 0
    for idx in range(match.end() - 1, len(source)):
        ch = source[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[start : idx + 1]
    raise AssertionError(f"Unclosed braces for function {func_name!r}")


class DashboardSotaCardsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = DASHBOARD_HTML.read_text(encoding="utf-8")
        cls.js = DASHBOARD_JS.read_text(encoding="utf-8")

    def test_dashboard_js_node_syntax_check(self) -> None:
        proc = subprocess.run(
            ["node", "--check", str(DASHBOARD_JS)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"node --check assets/dashboard.js failed: {proc.stderr or proc.stdout}",
        )

    def test_golden_signals_strip_present_and_compliant(self) -> None:
        self.assertIn('id="section-agentic-golden-signals"', self.html)
        for tile_id in (
            "agsCardTraffic",
            "agsCardLatency",
            "agsCardHealth",
            "agsCardThermal",
            "agsOverallBadge",
        ):
            self.assertEqual(
                self.html.count(f'id="{tile_id}"'),
                1,
                f"Expected exactly one element with id={tile_id!r}",
            )
        # Ensure no hardcoded loopback hrefs were introduced in dashboard.html
        self.assertIsNone(
            re.search(r'href\s*=\s*["\']http://127\.0\.0\.1:', self.html),
            "dashboard.html must not contain hardcoded http://127.0.0.1: href attributes",
        )

    def test_progressive_disclosure_toggles_present(self) -> None:
        self.assertIn('id="swimlaneToggleIdleBtn"', self.html)
        self.assertIn('id="raceToggleInactiveBtn"', self.html)

        swimlane_fn = _extract_js_function(self.js, "loadSwimlane")
        self.assertIn("activeLanes", swimlane_fn)
        self.assertIn("idleLanes", swimlane_fn)
        self.assertIn("Show idle lanes", swimlane_fn)
        self.assertIn('idleWrap.style.display = "none"', swimlane_fn)

        race_fn = _extract_js_function(self.js, "loadRaceComparison")
        self.assertIn("activeRuns", race_fn)
        self.assertIn("inactiveRuns", race_fn)
        self.assertIn("no_data", race_fn)
        self.assertIn("No active spec-variant races yet", race_fn)
        self.assertIn("Show inactive / no_data rows", race_fn)
        self.assertIn('inactiveWrap.style.display = "none"', race_fn)

    def test_local_perf_wired_and_unavailable_not_observed_removed(self) -> None:
        self.assertIn('"/models/local-perf"', self.js)
        slots_fn = _extract_js_function(self.js, "loadInferenceSlots")
        self.assertIn("fetchLocalModelPerf", slots_fn)
        self.assertIn("memory_swap_current_bytes", slots_fn)
        self.assertIn("kv_cache", slots_fn)
        self.assertIn("speculative", slots_fn)

        monitor_fn = _extract_js_function(self.js, "loadLocalAgentMonitor")
        self.assertIn("fetchLocalModelPerf", monitor_fn)
        self.assertNotIn("unavailable (not observed)", monitor_fn)
        self.assertIn("Live Slot Queue", monitor_fn)

    def test_loading_watchdog_and_network_resilience_compact_fallback(self) -> None:
        self.assertIn("_LOADING_WATCHDOG_TARGETS", self.js)
        for target_id in (
            "svcGrid",
            "remediationList",
            "auditList",
            "slotBody",
            "agentTaskBody",
            "collabObjective",
            "collabTodo",
            "collabPulse",
        ):
            self.assertIn(f'"{target_id}"', self.js)

        watchdog_fn = _extract_js_function(self.js, "sweepStuckLoadingCards")
        self.assertIn("loading...", watchdog_fn)
        self.assertIn("scheduleLoadingWatchdog(5000)", self.js)

        net_compact_fn = _extract_js_function(self.js, "_renderNetworkResilienceCompact")
        self.assertIn("Unconfigured — default loopback profile", net_compact_fn)

        net_update_fn = _extract_js_function(self.js, "updateNetworkResilience")
        self.assertIn("_renderNetworkResilienceCompact", net_update_fn)
        self.assertIn('"unavailable"', net_update_fn)

    def test_zero_unsafe_innerhtml_in_redesigned_functions(self) -> None:
        safe_functions = [
            "loadServices",
            "loadRemediations",
            "loadAuditLog",
            "loadInferenceSlots",
            "loadActiveAgentTasks",
            "loadAgentCollabState",
            "sweepStuckLoadingCards",
            "loadLocalAgentMonitor",
            "_buildSwimlaneRowDom",
            "loadSwimlane",
            "_buildRaceRowDom",
            "loadRaceComparison",
            "loadAgenticGoldenSignals",
            "_ensureNetworkResilienceCard",
            "_renderNetworkResilienceCompact",
            "updateNetworkResilience",
        ]
        for fn_name in safe_functions:
            body = _extract_js_function(self.js, fn_name)
            self.assertNotIn(
                ".innerHTML",
                body,
                f"Unsafe .innerHTML found in redesigned function {fn_name}()",
            )
            self.assertNotIn(
                "setHtml(",
                body,
                f"Unsafe setHtml() found in redesigned function {fn_name}()",
            )


if __name__ == "__main__":
    unittest.main()
