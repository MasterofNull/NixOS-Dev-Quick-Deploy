#!/usr/bin/env python3
"""Root-cause regressions for the delegation wrappers (slice delegation-wrapper-root-fixes).

1. CODEX-LOCAL-CAP-STILL-BLOCKS: the self-imposed 24h headless token cap is warn-only by default;
   DELEGATE_CODEX_ENFORCE_BUDGET=1 restores the refusal; the provider quota cooldown still refuses.
2. GEMINI-WRAPPER-DEFAULTS-YOLO-IMPLEMENT: default mode is plan; reviewer roles never hold yolo.
3. GEMINI-CLI-ORPHAN-SPIN: TERM to a wrapper kills the CLI's whole process group (no orphan).
"""
import os
import signal
import stat
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AI = ROOT / "scripts/ai"
CODEX = AI / "delegate-to-codex"
GEMINI = AI / "delegate-to-gemini"
FALLBACK = AI / "lib/gemini-quota-fallback.sh"
GEMINI_WORKER = AI / "lib/gemini-background-worker.sh"
CODEX_WORKER = AI / "lib/codex-background-worker.sh"


def executable(path: Path, body: str) -> Path:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def alive(pid: int) -> bool:
    try:
        stat_line = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat_line.rsplit(")", 1)[1].split()[0] != "Z"


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.deleg = self.dir / "deleg"
        (self.deleg / "outputs").mkdir(parents=True)
        self.env = dict(os.environ, AQ_DELEGATION_DIR=str(self.deleg), AQ_ALLOW_VOLATILE_DIR="1")
        self.env.pop("DELEGATE_CODEX_ENFORCE_BUDGET", None)
        self.leaked: list[int] = []

    def tearDown(self) -> None:
        for pid in self.leaked:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self._tmp.cleanup()


class CodexLocalCapWarnOnly(Base):
    def setUp(self) -> None:
        super().setUp()
        (self.deleg / "outputs" / "codex-over.log").write_text("tokens used\n2,000,000\n")
        self.marker = self.dir / "codex-invoked"
        self.stub = executable(self.dir / "codex", f"#!/usr/bin/env bash\necho run >> {self.marker}\necho done\n")
        self.env["CODEX_BIN"] = str(self.stub)

    def dispatch(self, **extra):
        return subprocess.run(["bash", str(CODEX), "--shared", "--wait", "--role", "review", "--prompt", "hi"],
                              capture_output=True, text=True, timeout=120, env=dict(self.env, **extra), cwd=self.dir)

    def test_over_cap_dispatch_warns_and_proceeds_by_default(self):
        r = self.dispatch()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.marker.exists(), "codex must run when only the local cap is exceeded")
        self.assertIn("WARN", r.stderr)
        self.assertIn("local headless budget advisory (warn-only)", r.stderr)
        self.assertNotIn("--force-budget", r.stderr)  # a no-op in warn-only mode
        self.assertIn("2000000/1000000", r.stdout)  # usage still measured and logged

    def test_budget_check_only_reports_and_exits_zero_by_default(self):
        r = subprocess.run(["bash", str(CODEX), "--budget-check-only", "--role", "review"],
                           capture_output=True, text=True, timeout=60, env=self.env, cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("used: 2000000/1000000", r.stdout)
        self.assertIn("WARN", r.stderr)

    def test_explicit_enforcement_refuses_with_exit_3(self):
        r = self.dispatch(DELEGATE_CODEX_ENFORCE_BUDGET="1")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertFalse(self.marker.exists())
        self.assertIn("local headless cap reached", r.stderr)

    def test_provider_quota_cooldown_still_refuses_even_though_cap_is_warn_only(self):
        until = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        (self.deleg / ".codex-quota-cooldown").write_text(until)
        r = self.dispatch()
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(self.marker.exists(), "an active provider cooldown must still block the dispatch")

    def test_help_documents_warn_only_and_opt_in(self):
        r = subprocess.run(["bash", str(CODEX), "--help"], capture_output=True, text=True, timeout=30)
        self.assertIn("DELEGATE_CODEX_ENFORCE_BUDGET", r.stdout)
        self.assertIn("WARN-ONLY", r.stdout)


class GeminiSafeModeDefaults(Base):
    def setUp(self) -> None:
        super().setUp()
        self.calls = self.dir / "calls.log"
        self.stub = executable(self.dir / "gemini", f"#!/usr/bin/env bash\necho \"$@\" >> {self.calls}\necho OK\n")
        self.env["GEMINI_BIN"] = str(self.stub)

    def run_wrapper(self, *args: str):
        return subprocess.run(["bash", str(GEMINI), "--wait", *args], capture_output=True, text=True,
                              timeout=120, env=self.env, cwd=self.dir)

    def cli_mode(self) -> str:
        argv = self.calls.read_text().split() if self.calls.exists() else []
        return argv[argv.index("--mode") + 1] if "--mode" in argv else ""

    def test_bare_dispatch_is_plan_not_yolo(self):
        r = self.run_wrapper("--prompt", "summarise the repo")
        self.assertEqual(self.cli_mode(), "plan", r.stdout + r.stderr)

    def test_reviewer_roles_default_to_plan(self):
        for role in ("reviewer", "review"):
            with self.subTest(role=role):
                self.calls.unlink(missing_ok=True)
                r = self.run_wrapper("--role", role, "--prompt", "check this diff")
                self.assertEqual(self.cli_mode(), "plan", r.stdout + r.stderr)

    def test_reviewer_with_yolo_is_refused_before_any_cli_call(self):
        for role in ("reviewer", "review"):
            with self.subTest(role=role):
                r = self.run_wrapper("--role", role, "--mode", "yolo", "--prompt", "check this diff")
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("Refusing --mode yolo", r.stderr)
                self.assertFalse(self.calls.exists(), "CLI must not run for a refused reviewer+yolo dispatch")

    def test_reviewer_with_any_non_plan_mode_is_refused(self):
        for role in ("reviewer", "review"):
            for mode in ("auto_edit", "yolo"):
                with self.subTest(role=role, mode=mode):
                    r = self.run_wrapper("--role", role, "--mode", mode, "--prompt", "check this diff")
                    self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertIn(f"Refusing --mode {mode}", r.stderr)
                    self.assertFalse(self.calls.exists(), "CLI must not run for a refused reviewer dispatch")
        self.calls.unlink(missing_ok=True)
        self.run_wrapper("--role", "reviewer", "--mode", "plan", "--prompt", "check this diff")
        self.assertEqual(self.cli_mode(), "plan")

    def test_explicit_implement_role_selects_yolo(self):
        r = self.run_wrapper("--role", "implement", "--prompt", "add the flag to foo.py")
        self.assertIn("defaulted to 'yolo'", r.stdout + r.stderr)

    def test_review_prompt_never_defaults_to_yolo_even_with_implement_role(self):
        r = self.run_wrapper("--role", "implement", "--prompt", "Review the diff in PR 12 for bugs")
        self.assertIn("defaulted to 'plan'", r.stdout + r.stderr)

    def test_documented_default_is_plan(self):
        r = subprocess.run(["bash", str(GEMINI), "--help"], capture_output=True, text=True, timeout=30)
        self.assertIn("[default: plan", r.stdout)
        self.assertNotIn("(DEFAULT)\n#   auto_edit", r.stdout)


class NoOrphanedChildren(Base):
    """A stub CLI forks a sleeping child; TERM to the wrapper must leave no group member alive."""

    def setUp(self) -> None:
        super().setUp()
        self.pids = self.dir / "pids"
        self.stub = executable(self.dir / "cli", f"""#!/usr/bin/env bash
sleep 300 &
echo $! >> {self.pids}
echo $$ >> {self.pids}
wait
""")

    def child_pids(self) -> list[int]:
        return [int(x) for x in self.pids.read_text().split()] if self.pids.exists() else []

    def term_and_check(self, argv: list[str], env: dict[str, str]):
        proc = subprocess.Popen(argv, env=env, cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            deadline = time.time() + 60
            while len(self.child_pids()) < 2 and time.time() < deadline and proc.poll() is None:
                time.sleep(0.1)
            pids = self.child_pids()
            self.leaked.extend(pids)
            self.assertEqual(len(pids), 2, "stub CLI never started")
            self.assertTrue(all(alive(p) for p in pids))
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=30)
            deadline = time.time() + 10
            while any(alive(p) for p in pids) and time.time() < deadline:
                time.sleep(0.1)
            self.assertEqual([p for p in pids if alive(p)], [], "CLI process group survived the wrapper's TERM")
        finally:
            if proc.poll() is None:
                proc.kill()
            if proc.stdout:
                proc.stdout.close()

    def test_delegate_to_gemini_wait_mode(self):
        env = dict(self.env, GEMINI_BIN=str(self.stub))
        self.term_and_check(["bash", str(GEMINI), "--wait", "--role", "reviewer", "--mode", "plan", "--prompt", "hi"], env)

    def test_delegate_to_codex_wait_mode(self):
        env = dict(self.env, CODEX_BIN=str(self.stub))
        self.term_and_check(["bash", str(CODEX), "--shared", "--wait", "--role", "review", "--prompt", "hi"], env)

    def test_gemini_quota_fallback_wrapper(self):
        self.term_and_check(["bash", str(FALLBACK), str(self.stub), "-p", "hi"], dict(self.env))

    def test_gemini_background_worker(self):
        out = self.dir / "out.log"
        reg = self.dir / "registry.jsonl"
        reg.write_text("")
        self.term_and_check(["bash", str(GEMINI_WORKER), str(out), "/bin/true", "http://127.0.0.1:1", str(reg),
                             "gemini-x", "reviewer", "hi", "500", str(self.dir / "model.json"), "--", str(self.stub)], dict(self.env))

    def test_codex_background_worker(self):
        out = self.dir / "out.log"
        reg = self.dir / "registry.jsonl"
        reg.write_text("")
        self.term_and_check(["bash", str(CODEX_WORKER), str(out), "/bin/true", "http://127.0.0.1:1", str(reg),
                             "codex-x", "safe", "hi", str(CODEX), "", "", str(self.dir), "--", str(self.stub)],
                            dict(self.env))

    def test_model_report_survives_the_process_group(self):
        ok = executable(self.dir / "okcli", "#!/usr/bin/env bash\necho fine\n")
        report = self.dir / "model.json"
        r = subprocess.run(["bash", str(FALLBACK), str(ok), "-p", "hi", "--model", "gemini-4-hydrogen"],
                           capture_output=True, text=True, timeout=30, env=dict(self.env, AQ_MODEL_REPORT=str(report)))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('"gemini-4-hydrogen"', report.read_text())

    def test_wait_mode_still_returns_the_cli_exit_code(self):
        failing = executable(self.dir / "failcli", "#!/usr/bin/env bash\necho some-output\nexit 7\n")
        r = subprocess.run(["bash", str(FALLBACK), str(failing), "-p", "hi"], capture_output=True, text=True,
                           timeout=30, env=self.env)
        self.assertEqual(r.returncode, 7)
        self.assertIn("some-output", r.stdout)


class NestedGroupsAndTempFiles(NoOrphanedChildren):
    """Review findings on the first revision: nested sessions escaped SIGKILL; temp files leaked."""

    def setUp(self) -> None:
        super().setUp()
        # A CLI that ignores TERM, with a TERM-ignoring child: only SIGKILL of its group reaps it.
        self.stubborn = executable(self.dir / "stubborn", f"""#!/usr/bin/env bash
trap '' TERM
sleep 300 &
echo $! >> {self.pids}
echo $$ >> {self.pids}
while :; do sleep 1; done
""")
        self.tmpdir = self.dir / "tmp"
        self.tmpdir.mkdir()
        self.env["TMPDIR"] = str(self.tmpdir)

    def leftovers(self) -> list[str]:
        return sorted(p.name for p in self.tmpdir.iterdir())

    def test_term_ignoring_cli_inside_fallback_is_killed_via_delegate_to_gemini(self):
        env = dict(self.env, GEMINI_BIN=str(self.stubborn))
        self.term_and_check(["bash", str(GEMINI), "--wait", "--role", "reviewer", "--mode", "plan", "--prompt", "hi"], env)

    def test_term_ignoring_cli_inside_fallback_is_killed_via_background_worker(self):
        out = self.dir / "out.log"
        reg = self.dir / "registry.jsonl"
        reg.write_text("")
        self.term_and_check(["bash", str(GEMINI_WORKER), str(out), "/bin/true", "http://127.0.0.1:1", str(reg),
                             "gemini-x", "reviewer", "hi", "500", str(self.dir / "model.json"), "--",
                             "bash", str(FALLBACK), str(self.stubborn), "-p", "hi"], dict(self.env))

    def test_fallback_alone_kills_a_term_ignoring_cli(self):
        self.term_and_check(["bash", str(FALLBACK), str(self.stubborn), "-p", "hi"], dict(self.env))

    def test_no_temp_files_after_success_failure_and_kill(self):
        ok = executable(self.dir / "okcli", "#!/usr/bin/env bash\necho fine\n")
        bad = executable(self.dir / "badcli", "#!/usr/bin/env bash\necho nope\nexit 7\n")
        for cli, rc in ((ok, 0), (bad, 7)):
            r = subprocess.run(["bash", str(FALLBACK), str(cli), "-p", "hi"], capture_output=True, text=True,
                               timeout=30, env=self.env)
            self.assertEqual(r.returncode, rc)
            self.assertEqual(self.leftovers(), [], f"temp files leaked after exit {rc}")
        self.term_and_check(["bash", str(FALLBACK), str(self.stub), "-p", "hi"], dict(self.env))
        self.assertEqual(self.leftovers(), [], "temp files leaked after a killed run")

    def test_no_temp_files_after_delegate_to_gemini_wait_run(self):
        ok = executable(self.dir / "okcli2", "#!/usr/bin/env bash\necho fine\n")
        r = subprocess.run(["bash", str(GEMINI), "--wait", "--role", "reviewer", "--mode", "plan", "--prompt", "hi"],
                           capture_output=True, text=True, timeout=120, env=dict(self.env, GEMINI_BIN=str(ok)))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.leftovers(), [], "pgroup state files leaked by a normal dispatch")


class AqLandDoesNotMisclassifyAdvisory(Base):
    NAMES = ("LOCAL_CAP", "STRONG_QUOTA", "TRANSPORT", "QUOTA")

    def classifiers(self) -> dict:
        """aq-land's live classification regexes, evaluated from its source (no copy to drift)."""
        import ast
        import re
        tree = ast.parse((AI / "aq-land").read_text())
        found = {}
        for node in tree.body:
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in self.NAMES:
                code = compile(ast.Expression(node.value), "aq-land", "eval")
                found[target.id] = eval(code, {"re": re})  # noqa: S307 - pattern literals only
        self.assertEqual(sorted(found), sorted(self.NAMES), "classification regexes not found in aq-land")
        return found

    def over_cap_run(self, role: str, tokens: str, **extra):
        (self.deleg / "outputs" / "codex-over.log").write_text(f"tokens used\n{tokens}\n")
        stub = executable(self.dir / "codex", "#!/usr/bin/env bash\necho done\n")
        return subprocess.run(["bash", str(CODEX), "--shared", "--wait", "--role", role, "--prompt", "hi"],
                              capture_output=True, text=True, timeout=120, cwd=self.dir,
                              env=dict(self.env, CODEX_BIN=str(stub), **extra))

    def test_successful_over_cap_run_matches_no_aq_land_classifier(self):
        cls = self.classifiers()
        # total cap exceeded (review role), and implement limit exceeded without the total cap (implement role)
        for role, tokens in (("review", "2,000,000"), ("implement", "700,000")):
            with self.subTest(role=role):
                r = self.over_cap_run(role, tokens)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("WARN", r.stderr)
                text = r.stdout + r.stderr
                for name, rx in cls.items():
                    self.assertIsNone(rx.search(text), f"aq-land would classify this success as {name}: {rx.search(text)}")

    def test_enforced_refusal_still_matches_local_cap(self):
        refused = self.over_cap_run("review", "2,000,000", DELEGATE_CODEX_ENFORCE_BUDGET="1")
        self.assertEqual(refused.returncode, 3)
        self.assertIsNotNone(self.classifiers()["LOCAL_CAP"].search(refused.stdout + refused.stderr))


class NestedKillReturnsPromptly(Base):
    """A nested pgroup_kill signals once; the outermost leader owns the grace period and escalation."""

    def test_nested_kill_does_not_wait_out_a_term_ignoring_child(self):
        pids = self.dir / "pids"
        stubborn = executable(self.dir / "stubborn",
                              f"#!/usr/bin/env bash\ntrap '' TERM\necho $$ >> {pids}\nwhile :; do sleep 1; done\n")
        driver = executable(self.dir / "driver", f"""#!/usr/bin/env bash
source {AI / "lib/pgroup.sh"}
pgroup_init
pgroup_launch {stubborn} >/dev/null 2>&1 &
for _ in $(seq 1 100); do [[ -s {pids} ]] && break; sleep 0.1; done
t0=$(date +%s%N)
pgroup_kill
t1=$(date +%s%N)
echo $(( (t1 - t0) / 1000000 ))
trap - EXIT
""")
        env = dict(self.env, AQ_PGROUP_LEADER="1")
        r = subprocess.run(["bash", str(driver)], capture_output=True, text=True, timeout=60, env=env)
        if pids.exists():
            self.leaked.extend(int(x) for x in pids.read_text().split())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(int(r.stdout.strip().splitlines()[-1]), 1000,
                        "nested pgroup_kill must not run its own grace loop on top of the outer one")


class CancellationRacesAndFinalization(Base):
    """Round-4 review findings: cancel before the leader publishes its pid; tee held open by a helper;
    cancelled background codex task skipped finalization."""

    def setUp(self) -> None:
        super().setUp()
        self.pids = self.dir / "pids"

    def pid_list(self) -> list[int]:
        return [int(x) for x in self.pids.read_text().split()] if self.pids.exists() else []

    def wait_for(self, predicate, seconds: float = 30.0) -> bool:
        deadline = time.time() + seconds
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.05)
        return predicate()

    def cancel_before_pid(self, argv: list[str]):
        marker = self.dir / "provider-started"
        hold = self.dir / "hold"
        proc = subprocess.Popen(argv, env=dict(self.env, AQ_PGROUP_TEST_HOLD=str(hold)), cwd=self.dir,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        try:
            self.assertTrue(self.wait_for(lambda: Path(f"{hold}.reached").exists()), "group leader never started")
            proc.send_signal(signal.SIGTERM)  # the leader exists but has not published its pid yet
            proc.wait(timeout=30)
            hold.write_text("go")  # release the leader only after the wrapper is gone
            self.wait_for(marker.exists, 2.0)
            self.leaked.extend(self.pid_list())
            self.assertFalse(marker.exists(), "provider started after the wrapper had been cancelled")
        finally:
            hold.write_text("go")
            if proc.poll() is None:
                proc.kill()

    def provider_stub(self) -> Path:
        return executable(self.dir / "cli", f"#!/usr/bin/env bash\n: > {self.dir / 'provider-started'}\necho $$ >> {self.pids}\nsleep 300\n")

    def test_term_before_the_leader_publishes_its_pid_never_starts_the_provider(self):
        self.cancel_before_pid(["bash", str(FALLBACK), str(self.provider_stub()), "-p", "hi"])

    def test_term_before_the_leader_publishes_its_pid_background_worker(self):
        reg = self.dir / "registry.jsonl"
        reg.write_text("")
        self.cancel_before_pid(["bash", str(GEMINI_WORKER), str(self.dir / "out.log"), "/bin/true", "http://127.0.0.1:1",
                                str(reg), "gemini-x", "reviewer", "hi", "500", str(self.dir / "model.json"), "--",
                                str(self.provider_stub())])

    def test_codex_wait_mode_returns_when_the_provider_exits_even_if_a_helper_holds_the_pipe(self):
        stub = executable(self.dir / "codex", f"#!/usr/bin/env bash\nsleep 300 &\necho $! >> {self.pids}\necho done\nexit 0\n")
        proc = subprocess.Popen(["bash", str(CODEX), "--shared", "--wait", "--role", "review", "--prompt", "hi"],
                                env=dict(self.env, CODEX_BIN=str(stub)), cwd=self.dir, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            out, _ = proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            self.leaked.extend(self.pid_list())
            self.fail("wrapper never returned: tee was held open by the provider's helper")
        self.leaked.extend(self.pid_list())
        self.assertEqual(proc.returncode, 0, out.decode())
        self.assertTrue(self.wait_for(lambda: not any(alive(p) for p in self.pid_list()), 10), "helper survived")

    def test_cancelled_background_codex_task_is_finalized_with_status_143(self):
        import json
        reg = self.dir / "registry.jsonl"
        reg.write_text(json.dumps({"id": "codex-x", "status": "running", "agent": "codex"}) + "\n")
        calls = self.dir / "script-calls.log"
        script = executable(self.dir / "delegate-stub", f"#!/usr/bin/env bash\necho \"$@\" >> {calls}\n")
        provider = executable(self.dir / "cli", f"#!/usr/bin/env bash\necho $$ >> {self.pids}\nsleep 300\n")
        proc = subprocess.Popen(["bash", str(CODEX_WORKER), str(self.dir / "out.log"), "/bin/true", "http://127.0.0.1:1",
                                 str(reg), "codex-x", "safe", "hi", str(script), "/nonexistent-wt", "delegate/codex-x",
                                 str(self.dir), "--", str(provider)],
                                env=self.env, cwd=self.dir, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            self.assertTrue(self.wait_for(lambda: bool(self.pid_list())), "provider never started")
            self.leaked.extend(self.pid_list())
            proc.send_signal(signal.SIGTERM)
            rc = proc.wait(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
        log = calls.read_text() if calls.exists() else ""
        self.assertIn("--internal-worktree-handback codex-x", log, "cancelled task skipped the worktree handback")
        self.assertEqual(json.loads(reg.read_text().splitlines()[0])["status"], "failed")
        self.assertEqual(rc, 143)


if __name__ == "__main__":
    unittest.main()
