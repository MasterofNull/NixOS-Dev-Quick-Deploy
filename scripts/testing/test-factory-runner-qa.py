#!/usr/bin/env python3
"""aq-qa check 0.10.72 (factory CI runner): configured-instance source, discovery errors, connectivity.

systemctl, journalctl and /etc are stubbed; no real service, journal or network is touched.
"""
from __future__ import annotations

import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LIB = Path(os.environ.get("FACTORY_RUNNER_QA_LIB", str(REPO / "scripts" / "ai" / "lib" / "factory_runner_qa.py")))
QA_BASH = REPO / "scripts" / "ai" / "_aq-qa-bash"
NIX = REPO / "nix" / "modules" / "roles" / "factory-runner.nix"


def load_lib():
    spec = importlib.util.spec_from_file_location("factory_runner_qa", LIB)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stub(path: Path, body: str) -> str:
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


class Scenario:
    """A tmp dir with an instances file and stub systemctl/journalctl."""

    def __init__(self, tmp: Path, instances: str | None, list_unit="ok", active="active", journal="up",
                 invocation="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", restart_mid_probe=False):
        self.instances = tmp / "runner-instances"
        if instances is not None:
            self.instances.write_text(instances)
        list_body = {
            "ok": 'echo "$2 enabled enabled"',
            "missing": "exit 0",
            "nonzero_names_unit": 'echo "Failed to list $2: Unit file $2 changed on disk" >&2; exit 5',
            "error": 'echo "Failed to list unit files: Bad message" >&2; exit 5',
            "denied": 'echo "Operation not permitted" >&2; exit 1',
            "perm": 'echo "Access denied" >&2; exit 1',
            "eperm_err": 'echo "Failed: EPERM" >&2; exit 1',
            "bus": 'echo "Failed to connect to bus: No such file or directory" >&2; exit 1',
        }[list_unit]
        active_body = {"active": "echo active", "inactive": "echo inactive; exit 3"}[active]
        if restart_mid_probe:
            # The first InvocationID read returns the id the journal is scoped to; every later read
            # returns a new one (the runner restarted while the journal was being read). Count file, no sleeps.
            counter = tmp / "show-count"
            show_body = (f'n=$(cat "{counter}" 2>/dev/null || echo 0); echo $((n+1)) > "{counter}"; '
                         f'if [ "$n" -eq 0 ]; then echo {invocation}; else echo cccccccccccccccccccccccccccccccc; fi')
        else:
            show_body = f"echo {invocation}"
        self.systemctl = stub(
            tmp / "systemctl",
            f'case "$1" in list-unit-files) {list_body};; is-active) {active_body};; show) {show_body};; esac',
        )
        journal_body = {
            "up": 'echo "Connected to GitHub"; echo "Listening for Jobs"',
            "down": 'echo "Listening for Jobs"; echo "Runner connect error: Http response code: 401"',
            "reconnected": 'echo "Runner connect error: Http response code: 401"; echo "Runner reconnected."',
            "reconnected_listening": 'echo "Runner connect error: Http response code: 401"; echo "Runner reconnected."; '
                                     'echo "Listening for Jobs"',
            "error_after_reconnect": 'echo "Runner connect error: Http response code: 401"; echo "Runner reconnected."; '
                                     'echo "Runner connect error: Http response code: 401"',
            "job_name_unauthorized": 'echo "Listening for Jobs"; echo "2026-12-10 12:00:00Z: Running job: Unauthorized-access-audit"',
            "status_unauthorized": 'echo "Listening for Jobs"; echo "2026-12-10 12:00:00Z: Runner connect error: Unauthorized"',
            "ambiguous": 'echo "Failed to connect; retrying before Listening for Jobs"',
            "timestamped_up": 'echo "2026-12-10 12:00:00Z: Listening for Jobs"',
            "empty": "exit 0",
            "fail": 'echo "Hint: not seeing messages" >&2; exit 1',
            "none": 'echo "starting"',
            # only the OLD invocation ever listened; the active one (invocation id above) has not
            "old_only": 'case "$*" in *_SYSTEMD_INVOCATION_ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa*) echo starting;; '
                        '*_SYSTEMD_INVOCATION_ID=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb*) echo "Listening for Jobs";; '
                        '*) exit 1;; esac',
        }[journal]
        # Reject any query lacking the requested invocation filter, so a dropped filter fails the test.
        self.journalctl = stub(
            tmp / "journalctl",
            f'case "$*" in *_SYSTEMD_INVOCATION_ID={invocation}*) {journal_body};; *) exit 1;; esac')

    def evaluate(self, mod):
        return mod.evaluate(str(self.instances), self.systemctl, self.journalctl)


class FactoryRunnerQa(unittest.TestCase):
    def setUp(self):
        self.mod = load_lib()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    @staticmethod
    def statuses(rows):
        return {rid: status for status, rid, _d, _r in rows}

    def test_no_instances_file_is_disabled_skip(self):
        rows = Scenario(self.tmp, None).evaluate(self.mod)
        self.assertEqual([r[0] for r in rows], ["SKIP"])
        self.assertIn("disabled", rows[0][3])

    def test_zero_configured_is_skip(self):
        rows = Scenario(self.tmp, "\n").evaluate(self.mod)
        self.assertEqual([r[0] for r in rows], ["SKIP"])

    def test_configured_but_unit_missing_fails(self):
        rows = Scenario(self.tmp, "ouroboros\n", list_unit="missing").evaluate(self.mod)
        self.assertEqual(self.statuses(rows), {"0.10.72:ouroboros": "FAIL"})
        self.assertIn("no installed unit", rows[0][3])

    def test_discovery_error_is_reported_as_fail_with_diagnostic(self):
        rows = Scenario(self.tmp, "ouroboros\n", list_unit="error").evaluate(self.mod)
        self.assertEqual(rows[0][0], "FAIL")
        self.assertIn("unit discovery failed rc=5", rows[0][3])
        self.assertIn("Bad message", rows[0][3])

    def test_sandbox_denied_is_skip_not_fail(self):
        rows = Scenario(self.tmp, "ouroboros\n", list_unit="denied").evaluate(self.mod)
        self.assertEqual(rows[0][0], "SKIP")

    def test_inactive_unit_fails(self):
        rows = Scenario(self.tmp, "ouroboros\n", active="inactive").evaluate(self.mod)
        self.assertEqual(self.statuses(rows)["0.10.72:ouroboros"], "FAIL")
        self.assertNotIn("0.10.72:ouroboros:connected", self.statuses(rows))

    def test_active_and_listening_passes_both(self):
        rows = Scenario(self.tmp, "ouroboros\n").evaluate(self.mod)
        self.assertEqual(self.statuses(rows), {"0.10.72:ouroboros": "PASS", "0.10.72:ouroboros:connected": "PASS"})

    def test_active_but_registration_error_fails_connected(self):
        rows = Scenario(self.tmp, "ouroboros\n", journal="down").evaluate(self.mod)
        st = self.statuses(rows)
        self.assertEqual(st["0.10.72:ouroboros"], "PASS")
        self.assertEqual(st["0.10.72:ouroboros:connected"], "FAIL")

    def _connected(self, rows):
        return [r for r in rows if r[1].endswith(":connected")][0]

    def test_reconnect_after_connect_error_is_recovered(self):
        for journal in ("reconnected", "reconnected_listening"):
            rows = Scenario(self.tmp, "ouroboros\n", journal=journal).evaluate(self.mod)
            self.assertEqual(self._connected(rows)[0], "PASS", (journal, rows))

    def test_connect_error_after_reconnect_is_still_down(self):
        rows = Scenario(self.tmp, "ouroboros\n", journal="error_after_reconnect").evaluate(self.mod)
        self.assertEqual(self._connected(rows)[0], "FAIL", rows)

    def test_job_name_containing_error_word_is_not_a_disconnect(self):
        rows = Scenario(self.tmp, "ouroboros\n", journal="job_name_unauthorized").evaluate(self.mod)
        self.assertEqual(self._connected(rows)[0], "PASS", rows)

    def test_runner_prefixed_unauthorized_status_line_fails(self):
        rows = Scenario(self.tmp, "ouroboros\n", journal="status_unauthorized").evaluate(self.mod)
        self.assertEqual(self._connected(rows)[0], "FAIL", rows)

    def test_ambiguous_failure_line_mentioning_listening_is_never_connected(self):
        rows = Scenario(self.tmp, "ouroboros\n", journal="ambiguous").evaluate(self.mod)
        self.assertEqual(self._connected(rows)[0], "FAIL", rows)

    def test_timestamped_runner_status_record_is_connected(self):
        rows = Scenario(self.tmp, "ouroboros\n", journal="timestamped_up").evaluate(self.mod)
        self.assertEqual(self._connected(rows)[0], "PASS", rows)

    def test_nonzero_discovery_naming_the_unit_is_a_fail_not_installed(self):
        rows = Scenario(self.tmp, "ouroboros\n", list_unit="nonzero_names_unit").evaluate(self.mod)
        st = {r[1]: r[0] for r in rows}
        self.assertEqual(st["0.10.72:ouroboros"], "FAIL", rows)
        self.assertNotIn("0.10.72:ouroboros:connected", st)

    def test_invocation_change_during_probe_is_unverified_never_pass(self):
        rows = Scenario(self.tmp, "ouroboros\n", journal="up", restart_mid_probe=True).evaluate(self.mod)
        connected = self._connected(rows)
        self.assertEqual(connected[0], "SKIP", rows)
        self.assertIn("WARN unverified", connected[3])

    def test_unreadable_or_inconclusive_journal_is_unverified_warn_never_pass(self):
        for journal in ("fail", "empty", "none"):
            rows = Scenario(self.tmp, "ouroboros\n", journal=journal).evaluate(self.mod)
            connected = [r for r in rows if r[1].endswith(":connected")][0]
            self.assertEqual(connected[0], "SKIP", journal)
            self.assertIn("WARN unverified", connected[3], journal)

    def test_old_invocation_listening_does_not_pass_restarted_runner(self):
        # active invocation is "aaaa..."; a previous invocation "bbbb..." was the only one that listened.
        rows = Scenario(self.tmp, "ouroboros\n", journal="old_only").evaluate(self.mod)
        connected = [r for r in rows if r[1].endswith(":connected")][0]
        self.assertNotEqual(connected[0], "PASS", connected)
        self.assertIn("WARN unverified", connected[3])

    def test_journal_query_is_scoped_to_the_active_invocation(self):
        rows = Scenario(self.tmp, "ouroboros\n", journal="old_only", invocation="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb").evaluate(self.mod)
        connected = [r for r in rows if r[1].endswith(":connected")][0]
        self.assertEqual(connected[0], "PASS", connected)

    def test_instance_named_eperm_is_not_a_sandbox_denial(self):
        rows = Scenario(self.tmp, "eperm\n").evaluate(self.mod)
        self.assertEqual(self.statuses(rows), {"0.10.72:eperm": "PASS", "0.10.72:eperm:connected": "PASS"})

    def test_failed_command_with_eperm_stderr_is_denial(self):
        rows = Scenario(self.tmp, "ouroboros\n", list_unit="eperm_err").evaluate(self.mod)
        self.assertEqual(rows[0][0], "SKIP", rows)

    def test_bus_failure_is_a_discovery_fail_not_a_sandbox_skip(self):
        rows = Scenario(self.tmp, "ouroboros\n", list_unit="bus").evaluate(self.mod)
        self.assertEqual(rows[0][0], "FAIL")
        self.assertIn("Failed to connect to bus", rows[0][3])

    def test_explicit_permission_errors_are_sandbox_skips(self):
        for kind in ("denied", "perm"):
            rows = Scenario(self.tmp, "ouroboros\n", list_unit=kind).evaluate(self.mod)
            self.assertEqual(rows[0][0], "SKIP", kind)

    def test_each_configured_instance_checked_independently(self):
        rows = Scenario(self.tmp, "alpha\nbeta\n").evaluate(self.mod)
        self.assertEqual(sum(1 for r in rows if r[0] == "PASS"), 4)

    def test_invalid_instance_name_fails(self):
        rows = Scenario(self.tmp, "../evil\n").evaluate(self.mod)
        self.assertEqual(rows[0][0], "FAIL")

    def test_cli_output_is_pipe_delimited(self):
        sc = Scenario(self.tmp, "ouroboros\n")
        env = {**os.environ, "AQ_FACTORY_RUNNER_INSTANCES_FILE": str(sc.instances),
               "AQ_FACTORY_SYSTEMCTL": sc.systemctl, "AQ_FACTORY_JOURNALCTL": sc.journalctl}
        proc = subprocess.run([sys.executable, str(LIB)], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual([l.split("|")[1] for l in lines], ["0.10.72:ouroboros", "0.10.72:ouroboros:connected"])
        self.assertTrue(all(line.count("|") == 3 for line in lines))


class CanonicalPhase0Path(unittest.TestCase):
    """The python phase 0 (the normal `aq-qa 0` path) must carry the check."""

    def test_phase0_reports_fail_for_configured_runner_without_unit(self):
        sys.path.insert(0, str(REPO / "scripts" / "testing"))
        try:
            from harness_qa.phases import phase0  # type: ignore
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as raw:
            sc = Scenario(Path(raw), "ouroboros\n", list_unit="missing")
            env = {"AQ_FACTORY_RUNNER_INSTANCES_FILE": str(sc.instances),
                   "AQ_FACTORY_SYSTEMCTL": sc.systemctl, "AQ_FACTORY_JOURNALCTL": sc.journalctl}
            ctx = types.SimpleNamespace(repo_root=REPO)
            old = {k: os.environ.get(k) for k in env}
            os.environ.update(env)
            try:
                results = phase0._check_factory_ci_runner(ctx)  # type: ignore[arg-type]
            finally:
                for k, v in old.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
        self.assertEqual([r.status.value for r in results], ["FAIL"])
        self.assertEqual(results[0].id, "0.10.72:ouroboros")

    def test_phase0_plan_registers_the_check(self):
        text = (REPO / "scripts" / "testing" / "harness_qa" / "phases" / "phase0.py").read_text()
        self.assertIn("plan.append(_check_factory_ci_runner)", text)


class BashFallbackParityAndNix(unittest.TestCase):
    def test_bash_fallback_delegates_to_shared_module(self):
        text = QA_BASH.read_text()
        self.assertIn("scripts/ai/lib/factory_runner_qa.py", text)
        self.assertNotIn('list-unit-files "github-runner-*.service"', text)

    def test_nix_module_writes_declarative_instance_list(self):
        text = NIX.read_text()
        self.assertIn('environment.etc."aq-factory/runner-instances"', text)
        self.assertIn("builtins.attrNames cfg.instances", text)


if __name__ == "__main__":
    unittest.main()
