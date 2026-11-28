#!/usr/bin/env python3
"""Friction and Preflight tests of aq-land (split from test-aq-land.py)."""
import importlib.util
import pathlib
import json
import subprocess
import sys
import unittest

_spec = importlib.util.spec_from_file_location("test_aq_land", pathlib.Path(__file__).resolve().parent / "test-aq-land.py")
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

BODY = _mod.BODY
Base = _mod.Base
TOOL = _mod.TOOL


class Friction(Base):
    """aq-land delivery-friction fixes of 2026-11-14 (issues-backlog, AQ-LAND)."""

    def raw(self, *args, cwd=None):
        r = subprocess.run([sys.executable, str(TOOL), "--worktree", str(self.wd), *args], capture_output=True, text=True,
                           env=self.env, cwd=cwd, timeout=120)
        self.assertNotIn("Traceback", r.stderr)
        return r

    def test_resume_without_body_file_uses_the_saved_body(self):
        self.gh_state({"required": ["never-reported"]})
        self.land(expect=1)  # PR created, reviewed, receipted; stops at checks
        r = self.raw("--title", "t")
        self.assertNotIn("IsADirectoryError", r.stderr)
        self.assertIn("STOP checks", r.stderr)  # got past the body stage
        self.assertIn("### Review record", self.pr_body())

    def test_no_body_file_and_no_saved_body_stops_before_review(self):
        r = self.raw("--title", "t")
        self.assertIn("no --body-file and no saved body", self.stop_line(r))
        self.assertEqual(self.calls("gemini"), [])

    def test_relative_body_commit_msg_and_criteria_paths_survive_the_chdir(self):
        (self.S / "msg.txt").write_text("feat: rel\n")
        (self.S / "crit.txt").write_text("CRITERIA-MARK\n")
        self.change("scripts/bar.py", "print(2)\n", commit=False)
        r = self.raw("--title", "t", "--body-file", "body.md", "--commit-msg-file", "msg.txt", "--criteria-file", "crit.txt", cwd=self.S)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("CRITERIA-MARK", (self.S / "prompt-gemini.txt").read_text())
        self.assertEqual(self.g("log", "-1", "--format=%s"), "feat: rel")

    def test_receipt_is_published_before_the_pr_body_is_edited(self):
        self.gh_state({"required": ["never-reported"]})
        self.land(expect=1)
        self.change("scripts/baz.py", "print(3)\n")
        (self.S / "body.md").write_text(BODY.replace("- scope", "- scope v2"))
        self.land(expect=1)
        calls = self.ghs()["calls"]
        publication = ["RECEIPT publish", "pr edit 77"]
        self.assertEqual([call for call in calls if call in publication], publication * 2)
        self.assertEqual(len(self.published()), 2)

    def test_draft_resumes_only_after_published_receipt_verifies(self):
        failure = self.S / "draft_verify_fail"
        failure.write_text("1")
        line = self.stop_line(self.land(expect=1))
        self.assertIn("published receipt could not be verified", line)
        state = self.ghs()
        self.assertTrue(state["prs"][0]["draft"])
        self.assertNotIn("pr ready 77", state["calls"])
        self.assertEqual(len(self.published()), 1)
        published_body = state["prs"][0]["body"]
        self.assertNotIn("Review receipt publication is in progress.", published_body)
        failure.unlink()
        result = self.raw()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state = self.ghs()
        self.assertEqual(state["prs"][0]["body"], published_body)
        calls = state["calls"]
        self.assertEqual(calls.count("pr edit 77"), 1)
        self.assertEqual(state["creates"], 1)
        self.assertEqual(calls.count("RECEIPT publish"), 1)
        self.assertLess(calls.index("RECEIPT publish"), calls.index("RECEIPT verify"))
        self.assertLess(calls.index("RECEIPT verify"), calls.index("pr ready 77"))
        self.assertEqual(calls.count("RECEIPT verify"), 2)
        self.assertEqual(len(self.calls("gemini")), 1)

    def test_changed_head_during_published_receipt_verification_stays_draft(self):
        self.gh_state({"move_head_on_verify": True})
        line = self.stop_line(self.land(expect=1))
        self.assertIn("changed during receipt verification", line)
        state = self.ghs()
        self.assertTrue(state["prs"][0]["draft"])
        self.assertNotIn("pr ready 77", state["calls"])

    def test_merge_is_refused_when_receipt_verify_fails(self):
        head = self.g("rev-parse", "HEAD")
        (self.S / "verify_fail").write_text("1")
        line = self.stop_line(self.land(expect=1))
        self.assertIn("merge", line)
        self.assertIn("receipt verify refused the merge", line)
        self.assertEqual(self.ghs().get("merges", 0), 0)
        receipt, = (self.S / "state").rglob(f"pr77-{head[:12]}.json")
        self.assertIn(f"verify --require-revocation-check {receipt} --pr 77 --head {head}",
                      (self.S / "receipt.log").read_text().splitlines())
        (self.S / "verify_fail").unlink()
        self.land(expect=0)  # a resume after the receipt verifies merges

    def test_resume_without_local_receipt_verifies_the_published_one_and_fails_closed(self):
        (self.S / "verify_fail").write_text("1")
        self.land(expect=1)
        gone = [f for f in (self.S / "state").rglob("pr*-*.json")]
        self.assertTrue(gone)
        for f in gone:
            f.unlink()
        (self.S / "receipt.log").write_text("")
        line = self.stop_line(self.land(expect=1))
        self.assertIn("receipt verify refused the merge", line)
        self.assertEqual(self.ghs().get("merges", 0), 0)
        self.assertRegex((self.S / "receipt.log").read_text(), r"verify --require-revocation-check --pr \d+ --head [0-9a-f]{40}")
        (self.S / "verify_fail").unlink()
        self.land(expect=0)

    def test_bad_body_format_stops_in_preflight_before_any_review_or_push(self):
        (self.S / "body.md").write_text(BODY.replace("## Details", "## Summary"))
        r = self.land(expect=1)
        line = self.stop_line(r)
        self.assertIn("preflight", line)
        self.assertIn("## Details", line)
        self.assertEqual(self.calls("gemini"), [])
        self.assertEqual(self.ghs()["prs"], [])

    def test_static_gates_failure_stops_in_preflight_and_a_pass_proceeds(self):
        gate = self.S / "static-gates.sh"
        gate.write_text('#!/bin/sh\necho "FAIL: no evidence file"\nexit 1\n')
        gate.chmod(0o755)
        self.env["AQ_LAND_STATIC_GATES"] = str(gate)
        line = self.stop_line(self.land(expect=1))
        self.assertIn("preflight", line)
        self.assertIn("no evidence file", line)
        self.assertEqual(self.calls("gemini"), [])
        gate.write_text("#!/bin/sh\nexit 0\n")
        self.land(expect=0)


class Preflight(Base):
    def test_docs_only_change_is_refused_unless_allowed(self):
        self.g("reset", "-q", "--hard", "origin/main")
        self.change("docs/a.md", "x\n")
        self.change(".agent/notes.txt", "x\n")
        r = self.land(expect=1)
        self.assertIn("documentation-only", self.stop_line(r))
        self.assertEqual(self.calls("gemini"), [])
        r = self.land("--allow-docs-only", expect=0)

    def test_code_under_doc_dirs_is_code_but_docs_alone_are_refused(self):
        self.g("reset", "-q", "--hard", "origin/main")
        self.change(".agent/skills/x/scripts/a.py", "print(1)\n")
        self.land(expect=0)
        self.tearDown_state()
        self.g("reset", "-q", "--hard", "origin/main")
        self.change("docs/a.md", "x\n")
        self.assertIn("documentation-only", self.stop_line(self.land(expect=1)))

    def test_executable_file_under_doc_dirs_is_code(self):
        self.g("reset", "-q", "--hard", "origin/main")
        self.change(".agents/tool", "#!/bin/sh\n")
        self.g("update-index", "--chmod=+x", ".agents/tool")
        self.g("commit", "-qm", "exec")
        self.land(expect=0)

    def test_receipt_files_in_the_pr_are_refused(self):
        self.change(".agent/reviews/receipts/pr1-x.json", "{}\n")
        r = self.land(expect=1)
        self.assertIn("receipt files in the diff", self.stop_line(r))

    def test_tier0_gate_runs_before_commit_and_blocks_it(self):
        self.change("scripts/bar.py", "print(2)\n", commit=False)
        msg = self.S / "msg.txt"
        msg.write_text("feat(x): bar\n")
        (self.S / "tier0.fail").write_text("")
        before = self.g("rev-parse", "HEAD")
        r = self.land("--commit-msg-file", str(msg), expect=1)
        line = self.stop_line(r)
        self.assertIn("STOP tier0", line)
        self.assertIn("FAIL: stub gate", line)  # the blocker, never just "tier0 failed"
        log = line.split("full output ")[1]
        self.assertIn("FAIL: stub gate", pathlib.Path(log).read_text())
        event, = self.failure_events()
        self.assertEqual((event["kind"], event["head_sha"], event["log_path"]), ("tier0_failed", before, log))
        self.assertEqual(self.g("rev-parse", "HEAD"), before)
        (self.S / "tier0.fail").unlink()
        hook = self.wd / ".git/hooks/pre-commit"
        hook.write_text(f"#!/bin/sh\necho hook >> {self.S}/hook.log\n")
        hook.chmod(0o755)
        self.land("--commit-msg-file", str(msg), expect=0)
        self.assertNotEqual(self.g("rev-parse", "HEAD"), before)
        self.assertTrue((self.S / "hook.log").exists())  # hooks ran: no --no-verify

    def test_failed_gate_on_committed_head_reaches_the_outcome_receipt(self):
        marker = self.S / "tier0.fail"
        marker.write_text("")
        head = self.g("rev-parse", "HEAD")
        r = self.land(expect=1)
        line = self.stop_line(r)
        self.assertIn("STOP tier0", line)
        journal = self.S / "deleg/outputs/aq-land/failure-events.jsonl"
        self.assertEqual(journal.stat().st_mode & 0o777, 0o600)
        event, = self.failure_events()
        self.assertEqual((event["schema"], event["stage"], event["kind"]), (1, "tier0", "tier0_failed"))
        self.assertEqual((event["head_sha"], event["detail"]), (head, "exit 1"))
        self.assertEqual(event["log_path"], line.split("full output ")[1])
        output = pathlib.Path(event["log_path"]).read_text()
        for marker_text in ("FAIL: stub gate", "stub-secret-stderr"):
            self.assertIn(marker_text, output)
            self.assertNotIn(marker_text, journal.read_text())
        marker.rename(self.S / "tier0.fixed")
        self.land(expect=0)
        receipts = (self.S / "deleg/outcome-receipts.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(receipt)["tier0_failures"] for receipt in receipts], [1])

    def test_failing_commit_hook_shows_its_output_and_a_log(self):
        self.change("scripts/bar.py", "print(2)\n", commit=False)
        msg = self.S / "msg.txt"
        msg.write_text("feat(x): bar\n")
        hook = self.wd / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\necho 'ERROR: hook says no' >&2\nexit 1\n")
        hook.chmod(0o755)
        line = self.stop_line(self.land("--commit-msg-file", str(msg), expect=1))
        self.assertIn("STOP commit", line)
        self.assertIn("hook says no", line)
        self.assertTrue(pathlib.Path(line.split("full output ")[1]).is_file())

    def test_source_has_no_no_verify_or_force_push(self):
        src = TOOL.read_text()
        for bad in ("--no-verify", "--force", "force-with-lease", '"-f"'):
            self.assertNotIn(bad, src)
        self.assertNotIn("force-budget", src.replace("never --force", ""))


if __name__ == "__main__":
    unittest.main()
