p = "scripts/testing/test-pr972-exhaustive-fixes.py"
s = open(p).read()

block = '''class EvalAccountingHonest(unittest.TestCase):
    """AP-10: eval accounting must never hide failures (planned denominators, no empty-set pass,
    no zero-run success). run_single_query is stubbed; the real claude CLI is never invoked.
    PR972_SKILL_CREATOR_DIR points the tests at another copy (used to prove they fail on old code)."""

    DRIVER = r"""
import json, sys
from concurrent.futures import ThreadPoolExecutor
mode = sys.argv[1]
import scripts.run_eval as re_mod
re_mod.ProcessPoolExecutor = ThreadPoolExecutor

def stub(query, *a, **k):
    if query == "q0":
        return True
    raise RuntimeError("worker error")

re_mod.run_single_query = stub
out = {}
if mode == "summary":
    cases = [{"query": f"q{i}", "should_trigger": True} for i in range(10)]
    r = re_mod.run_eval(cases, "s", "d", 2, 5, __import__("pathlib").Path("."), runs_per_query=1)
    out = r["summary"]
elif mode == "zero_runs":
    cases = [{"query": "q0", "should_trigger": True}]
    try:
        r = re_mod.run_eval(cases, "s", "d", 1, 5, __import__("pathlib").Path("."), runs_per_query=0)
        out = {"raised": False, "summary": r["summary"]}
    except ValueError as e:
        out = {"raised": True}
elif mode == "empty_eval":
    try:
        r = re_mod.run_eval([], "s", "d", 1, 5, __import__("pathlib").Path("."), runs_per_query=1)
        out = {"raised": False, "summary": r["summary"]}
    except ValueError:
        out = {"raised": True}
elif mode == "loop_empty":
    import scripts.run_loop as rl
    scored = []
    def fake_run_eval(**kw):
        scored.append(1)
        return {"results": [], "incomplete": [], "summary": {}}
    rl.run_eval = fake_run_eval
    rl.improve_description = lambda **kw: "x"
    try:
        r = rl.run_loop([], __import__("pathlib").Path(sys.argv[2]), None, 1, 5, 1, 1, 0.5, 0.0, "m", False)
        out = {"raised": False, "exit_reason": r["exit_reason"], "scored": bool(scored)}
    except ValueError:
        out = {"raised": True, "scored": bool(scored)}
elif mode == "cli_verbose":
    sys.argv = ["run_eval.py", "--eval-set", sys.argv[2], "--skill-path", sys.argv[3],
                "--runs-per-query", "1", "--num-workers", "2", "--verbose"]
    re_mod.main()
    sys.exit(0)
print(json.dumps(out))
"""

    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ.get("PR972_SKILL_CREATOR_DIR", str(SKILLS / "skill-creator")))

    def _run(self, *args: str, expect_ok: bool = True) -> subprocess.CompletedProcess:
        proc = subprocess.run([sys.executable, "-c", self.DRIVER, *args], cwd=self.root,
                              capture_output=True, text=True, timeout=120)
        if expect_ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def _skill(self, tmp: Path) -> Path:
        skill = tmp / "demo"
        skill.mkdir()
        (skill / "SKILL.md").write_text("---\\nname: demo\\ndescription: Demo skill.\\n---\\n")
        return skill

    def test_summary_total_is_planned_count_not_completed(self):
        summary = json.loads(self._run("summary").stdout)
        self.assertEqual(summary["total"], 10)
        self.assertEqual(summary["passed"], 1)
        self.assertEqual(summary["incomplete"], 9)
        self.assertEqual(summary["failed"], 0)

    def test_zero_runs_per_query_rejected_at_run_eval(self):
        self.assertTrue(json.loads(self._run("zero_runs").stdout)["raised"])

    def test_zero_runs_per_query_rejected_by_cli(self):
        for script in ("run_eval", "run_loop"):
            proc = subprocess.run([sys.executable, "-m", f"scripts.{script}", "--eval-set", "x.json", "--skill-path", ".",
                                   "--model", "m", "--runs-per-query", "0"],
                                  cwd=self.root, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 2, f"{script}: {proc.stderr}")

    def test_empty_eval_set_rejected(self):
        self.assertTrue(json.loads(self._run("empty_eval").stdout)["raised"])

    def test_empty_eval_set_with_zero_holdout_never_all_passed(self):
        with tempfile.TemporaryDirectory() as raw:
            result = json.loads(self._run("loop_empty", str(self._skill(Path(raw)))).stdout)
        self.assertTrue(result["raised"], result)
        self.assertFalse(result["scored"])

    def test_cli_verbose_reports_incomplete(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cases = tmp / "cases.json"
            cases.write_text(json.dumps([{"query": f"q{i}", "should_trigger": True} for i in range(10)]))
            proc = self._run("cli_verbose", str(cases), str(self._skill(tmp)))
        self.assertIn("1/10 passed", proc.stderr)
        self.assertIn("9 incomplete", proc.stderr)


'''
marker = "if __name__ == \"__main__\":"
assert s.count(marker) == 1
open(p, "w").write(s.replace(marker, block + marker))
print("ok")
