#!/usr/bin/env python3
"""Guards against sandbox processes leaking past their owner (AP: orphaned bwrap).

2026-12-17: the converge unit ended Result=timeout because 60 bwrap pid-namespace
inits outlived a nested timeout, ignored SIGTERM and held the cgroup for
TimeoutStopSec. Three layers must stay in place:
  1. every bwrap argv in scripts/ carries --die-with-parent;
  2. aq-report runs aq-qa in its own session and killpg()s it on timeout;
  3. the converge script reaps leaked cgroup processes, scoped to its own unit.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# A Python list literal that starts a bwrap argv: ["bwrap", "--...] or [bwrap, "--...].
# Requiring a following flag skips name lists such as ["bwrap", "mock", "process"].
BWRAP_ARGV = re.compile(r"""\[\s*(?:"bwrap"|'bwrap'|bwrap)\s*,\s*["']--""")


def _bwrap_argv_snippets(path: Path) -> list[tuple[int, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    hits = []
    for m in BWRAP_ARGV.finditer(text):
        # An argv literal may continue over a few lines (argv += [...] follow-ups).
        snippet = text[m.start(): m.start() + 600]
        hits.append((text.count("\n", 0, m.start()) + 1, snippet))
    return hits


class BwrapDieWithParent(unittest.TestCase):
    def test_every_bwrap_argv_dies_with_parent(self) -> None:
        offenders = []
        for path in sorted((REPO / "scripts").rglob("*.py")):
            if "testing" in path.parts and path.name == Path(__file__).name:
                continue
            for line, snippet in _bwrap_argv_snippets(path):
                if "--die-with-parent" not in snippet:
                    offenders.append(f"{path.relative_to(REPO)}:{line}")
        self.assertEqual(offenders, [], "bwrap argv without --die-with-parent")


class AqReportKillsProcessGroup(unittest.TestCase):
    def test_continue_editor_health_uses_own_session_and_killpg(self) -> None:
        src = (REPO / "scripts/ai/aq-report").read_text(encoding="utf-8")
        start = src.index("def continue_editor_health")
        body = src[start: start + 6000]
        self.assertIn("start_new_session=True", body)
        self.assertIn("os.killpg(proc.pid, signal.SIGKILL)", body)


class ConvergeReaperScoped(unittest.TestCase):
    def setUp(self) -> None:
        self.src = (REPO / "scripts/automation/post-deploy-converge.sh").read_text(encoding="utf-8")

    def test_reaper_only_runs_inside_converge_unit(self) -> None:
        start = self.src.index("reap_leaked_cgroup_procs() {")
        body = self.src[start: self.src.index("\n}\n", start)]
        self.assertIn('[[ -n "${INVOCATION_ID:-}" ]] || return 0', body)
        self.assertIn("*/ai-post-deploy-converge.service ]] || return 0", body)
        self.assertIn('"${pid}" != "$$"', body)
        self.assertIn('run_step "cgroup_reap_leaked"', self.src)

    def test_step_timeout_has_kill_after(self) -> None:
        self.assertIn('"${BASH_TIMEOUT_BIN}" --kill-after=', self.src)

    def test_unit_bounds_stop_wait(self) -> None:
        nix = (REPO / "nix/modules/services/mcp-servers.nix").read_text(encoding="utf-8")
        self.assertRegex(nix, r'TimeoutStopSec = "\d+s";')

    def test_converge_reuses_continue_editor_snapshot(self) -> None:
        # Without reuse each aq-report refresh nests a full aq-qa phase 0 (~75s, ~1GB),
        # which timed out converge steps and breached MemoryMax (2026-12-18).
        self.assertRegex(
            self.src,
            r'(?m)^export AQ_REPORT_CONTINUE_EDITOR_MAX_AGE_SECONDS="\$\{AQ_REPORT_CONTINUE_EDITOR_MAX_AGE_SECONDS:-[1-9]\d*\}"',
        )


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False, verbosity=1).result.wasSuccessful() else 1)
