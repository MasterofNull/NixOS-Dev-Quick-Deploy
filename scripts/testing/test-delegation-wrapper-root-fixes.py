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

    def test_review_intent_after_a_long_preamble_still_defaults_to_plan(self):
        prompt = ("Context line about the repository layout. " * 20) + "Now please review this PR for bugs."
        self.assertGreater(prompt.index("please review"), 300)
        r = self.run_wrapper("--role", "implement", "--prompt", prompt)
        self.assertIn("defaulted to 'plan'", r.stdout + r.stderr)
        self.assertEqual(self.cli_mode(), "plan")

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
pgroup_launch {stubborn} >/dev/null 2>&1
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

    def stubborn_stub(self, ledger: Path | None = None) -> Path:
        return executable(self.dir / "stubborn-cli", f"""#!/usr/bin/env bash
trap '' TERM
sleep 300 &
echo $! >> {ledger or self.pids}
echo $$ >> {ledger or self.pids}
while :; do sleep 1; done
""")

    def provider_stub(self) -> Path:
        return executable(self.dir / "cli", f"#!/usr/bin/env bash\necho $$ >> {self.pids}\nsleep 300\n")

    def assert_cancel_leaves_nothing(self, make_argv, delays=(0.0, 0.01, 0.03, 0.08, 0.15, 0.3, 0.6)):
        """TERM the wrapper at staggered moments from launch onward: whenever it lands, once the wrapper
        has exited no provider process may be left running or start later."""
        for delay in delays:
            self.pids.unlink(missing_ok=True)
            proc = subprocess.Popen(make_argv(), env=self.env, cwd=self.dir, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            time.sleep(delay)
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=60)
            time.sleep(1.0)  # a provider started late by a lost cancel would be up by now
            pids = self.pid_list()
            self.leaked.extend(pids)
            self.assertEqual([p for p in pids if alive(p)], [], f"provider survived a cancel after {delay}s")

    def test_cancel_at_any_moment_leaves_no_provider_behind_fallback(self):
        self.assert_cancel_leaves_nothing(lambda: ["bash", str(FALLBACK), str(self.provider_stub()), "-p", "hi"])

    def test_cancel_at_any_moment_leaves_no_provider_behind_background_worker(self):
        reg = self.dir / "registry.jsonl"
        reg.write_text("")
        self.assert_cancel_leaves_nothing(lambda: [
            "bash", str(GEMINI_WORKER), str(self.dir / "out.log"), "/bin/true", "http://127.0.0.1:1", str(reg),
            "gemini-x", "reviewer", "hi", "500", str(self.dir / "model.json"), "--", str(self.provider_stub())])

    def test_cancel_at_any_moment_leaves_no_provider_behind_codex_worker(self):
        reg = self.dir / "registry.jsonl"
        reg.write_text("")
        self.assert_cancel_leaves_nothing(lambda: [
            "bash", str(CODEX_WORKER), str(self.dir / "c.log"), "/bin/true", "http://127.0.0.1:1", str(reg),
            "codex-x", "safe", "hi", str(CODEX), "", "", str(self.dir), "--", str(self.provider_stub())])

    def test_pgroup_launch_clears_pid_and_kill_escalates_when_only_the_leader_is_signalable(self):
        lib = AI / "lib/pgroup.sh"
        script = f"""source {lib}
_PGROUP_PID=99999999; _PGROUP_REAPED=1
pgroup_launch true
[[ "$_PGROUP_PID" != 99999999 && -z "$_PGROUP_REAPED" ]] || {{ echo STALE; exit 1; }}
wait "$_PGROUP_PID"
# no group exists for this child (no setsid): only the solo TERM/KILL path can stop a TERM-ignoring one
bash -c 'trap "" TERM; echo $$ > {self.dir}/solo.pid; while :; do sleep 1; done' &
_PGROUP_PID=$!; _PGROUP_REAPED=""; target=$_PGROUP_PID
sleep 0.5; (sleep 8; touch {self.dir}/guard.fired; kill -KILL $target 2>/dev/null) & guard=$!
pgroup_kill
wait $target; echo DEAD rc=$?; kill $guard 2>/dev/null
"""
        with open(self.dir / "unit.out", "w") as out:
            subprocess.run(["bash", "-c", script], stdout=out, stderr=subprocess.STDOUT, timeout=30, env=self.env)
        r = subprocess.CompletedProcess([], 0, stdout=(self.dir / "unit.out").read_text(), stderr="")
        self.assertNotIn("STALE", r.stdout + r.stderr)
        self.leaked.extend(int(f.read_text()) for f in self.dir.glob("solo*.pid") if f.read_text().strip())
        self.assertIn("DEAD rc=137", r.stdout, r.stdout + r.stderr)
        self.assertFalse((self.dir / "guard.fired").exists(), "pgroup_kill left the TERM-ignoring leader alive")

    def test_term_during_pgroup_launch_leaves_no_survivor(self):
        # TERM at millisecond-staggered moments around pgroup_launch, including between the spawn and
        # the `$!` capture: the deferred-signal replay must reap the provider in every interleaving.
        prov = executable(self.dir / "prov", f"#!/usr/bin/env bash\necho $$ >> {self.pids}\nsleep 300\n")
        driver = executable(self.dir / "drv", f"""#!/usr/bin/env bash
source {AI / "lib/pgroup.sh"}
pgroup_init
pgroup_launch {prov} >/dev/null 2>&1
pgroup_wait_provider
""")
        for nested in ("", "1"):
            env = dict(self.env)
            env.pop("AQ_PGROUP_LEADER", None)
            if nested:
                env["AQ_PGROUP_LEADER"] = "1"
            for i in range(25):
                self.pids.unlink(missing_ok=True)
                proc = subprocess.Popen(["bash", str(driver)], env=env, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                time.sleep(0.004 * i)
                proc.send_signal(signal.SIGTERM)
                proc.wait(timeout=30)
                time.sleep(0.4)
                pids = self.pid_list()
                self.leaked.extend(pids)
                self.assertEqual([p for p in pids if alive(p)], [],
                                 f"provider survived TERM at +{0.004 * i:.3f}s (nested={nested!r})")

    def test_nested_release_reaps_a_reparented_helper_and_never_hangs_on_the_sink(self):
        helper_pid = self.dir / "helper.pid"
        prov = executable(self.dir / "prov", f"""#!/usr/bin/env bash
# helper inherits stdout, is reparented when the provider exits
( setsid bash -c 'echo $$ > {helper_pid}; exec sleep 300' ) &
sleep 0.5
""")
        driver = executable(self.dir / "drv", f"""#!/usr/bin/env bash
source {AI / "lib/pgroup.sh"}
pgroup_init
exec {{fd}}> >(cat > {self.dir}/sink.out)
sink=$!
pgroup_launch {prov} >&"$fd" 2>&1 {{fd}}>&-
exec {{fd}}>&-
pgroup_wait_provider
pgroup_release
pgroup_wait_sink "$sink"
echo DONE
""")
        r = subprocess.run(["bash", str(driver)], env=dict(self.env, AQ_PGROUP_LEADER="1"),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        if helper_pid.exists():
            self.leaked.append(int(helper_pid.read_text()))
        self.assertIn("DONE", r.stdout, r.stdout + r.stderr)
        time.sleep(0.5)
        self.assertFalse(alive(int(helper_pid.read_text())), "reparented helper survived nested release")

    def test_nested_fallback_retry_uses_a_fresh_output_file(self):
        stub = executable(self.dir / "nested", f"""#!/usr/bin/env bash
n=$(( $(cat {self.dir}/cnt 2>/dev/null || echo 0) + 1 )); echo $n > {self.dir}/cnt
if [ "$n" = 1 ]; then ls -l /proc/$$/fd/1 | sed 's/.*-> //' > {self.dir}/fd1; echo "RESOURCE_EXHAUSTED"; exit 1; fi
ls -l /proc/$$/fd/1 | sed 's/.*-> //' > {self.dir}/fd2; echo ok
""")
        r = subprocess.run(["bash", str(FALLBACK), str(stub), "-p", "hi"], capture_output=True, text=True,
                           timeout=60, env=dict(self.env, AQ_PGROUP_LEADER="1"), cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotEqual((self.dir / "fd1").read_text(), (self.dir / "fd2").read_text())

    def test_fallback_retry_sweeps_attempt_one_and_cancel_kills_attempt_two(self):
        count = self.dir / "count"
        stub = executable(self.dir / "twice", f"""#!/usr/bin/env bash
n=$(( $(cat {count} 2>/dev/null || echo 0) + 1 )); echo $n > {count}
trap '' TERM
sleep 300 &
echo "$n $!" >> {self.pids}
echo "$n $$" >> {self.pids}
if [ "$n" = 1 ]; then echo "error: Individual quota reached. RESOURCE_EXHAUSTED"; exit 1; fi
while :; do sleep 1; done
""")
        proc = subprocess.Popen(["bash", str(FALLBACK), str(stub), "-p", "hi"], env=self.env, cwd=self.dir,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)

        def by_attempt(n: str) -> list[int]:
            rows = [ln.split() for ln in self.pids.read_text().splitlines()] if self.pids.exists() else []
            return [int(r[1]) for r in rows if r[0] == n]
        try:
            self.assertTrue(self.wait_for(lambda: len(by_attempt("2")) == 2), "retry attempt never started")
            first, second = by_attempt("1"), by_attempt("2")
            self.leaked.extend(first + second)
            self.assertEqual([p for p in first if alive(p)], [], "attempt 1's group was not swept before attempt 2")
            self.assertTrue(all(alive(p) for p in second))
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
        self.assertEqual([p for p in first + second if alive(p)], [], "attempt 2 survived the cancel")

    def test_wait_returns_when_the_leader_dies_before_doing_anything(self):
        suicidal = executable(self.dir / "suicide", "#!/usr/bin/env bash\nkill -9 $$\n")
        r = subprocess.run(["bash", str(FALLBACK), str(suicidal), "-p", "hi"], capture_output=True, text=True,
                           timeout=30, env=self.env)
        self.assertNotEqual(r.returncode, 0)
        # the tee'd wait mode must return too (a rc/pid-file poll used to spin when the leader vanished)
        r = subprocess.run(["bash", str(CODEX), "--shared", "--wait", "--role", "review", "--prompt", "hi"],
                           capture_output=True, text=True, timeout=60, cwd=self.dir,
                           env=dict(self.env, CODEX_BIN=str(suicidal)))
        self.assertIn("failed", r.stdout, r.stdout + r.stderr)  # returned (no spin) and reported the failure

    def test_detached_worker_that_inherited_the_group_marker_still_escalates_to_kill(self):
        reg = self.dir / "registry.jsonl"
        reg.write_text("")
        for worker, argv in (
            ("gemini", [str(GEMINI_WORKER), str(self.dir / "g.log"), "/bin/true", "http://127.0.0.1:1", str(reg),
                        "gemini-x", "reviewer", "hi", "500", str(self.dir / "model.json"), "--"]),
            ("codex", [str(CODEX_WORKER), str(self.dir / "c.log"), "/bin/true", "http://127.0.0.1:1", str(reg),
                       "codex-x", "safe", "hi", str(CODEX), "", "", str(self.dir), "--"]),
        ):
            with self.subTest(worker=worker):
                self.pids.unlink(missing_ok=True)
                proc = subprocess.Popen(["bash", *argv, str(self.stubborn_stub())], env=dict(self.env, AQ_PGROUP_LEADER="1"),
                                        cwd=self.dir, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=True)
                try:
                    self.assertTrue(self.wait_for(lambda: len(self.pid_list()) == 2), "provider never started")
                    pids = self.pid_list()
                    self.leaked.extend(pids)
                    proc.send_signal(signal.SIGTERM)
                    proc.wait(timeout=90)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                self.assertEqual([p for p in pids if alive(p)], [], f"{worker} worker left a TERM-ignoring provider alive")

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
