#!/usr/bin/env python3
"""aq-land PR-level claim, local/remote head agreement and repair->land hand-off (fake gh, delegates, receipt tool and git origin; no network)."""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_aq_land", HERE / "test-aq-land.py")
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

# The fake gh acts on the work tree during the first check poll, i.e. while the landing waits for CI after the push.
POLL_HOOK = '''
if cmd == "pr view" and "statusCheckRollup" in (flag("--json") or "") and st.get("on_poll"):
    act = st.pop("on_poll")
    save()
    wd = st["wd"]
    if act == "commit":
        open(wd + "/follow.py", "w").write("x = 1\\n")
        subprocess.run(["git", "-C", wd, "add", "follow.py"], check=True)
        subprocess.run(["git", "-C", wd, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "-m", "follow-up fix"], check=True)
    elif act == "indexonly":
        orig = open(wd + "/scripts/foo.py").read()
        open(wd + "/scripts/foo.py", "a").write("# staged only\\n")
        subprocess.run(["git", "-C", wd, "add", "scripts/foo.py"], check=True)
        open(wd + "/scripts/foo.py", "w").write(orig)
    else:
        open(wd + "/scripts/foo.py", "a").write("# uncommitted\\n")
if cmd == "pr view" and flag("--json") == "headRefOid" and st.get("head_flaky", 0) > 0:
    st["head_flaky"] -= 1
    save()
    sys.stderr.write("error connecting to api.github.com\\nCheck your internet connection\\n")
    sys.exit(1)
'''


class ClaimBase(_mod.Base):
    KEY = "land-feat_x"

    def setUp(self):
        super().setUp()
        src = _mod.STUB_GH
        assert src.count('if cmd == "pr list":') == 1
        (self.S / "gh").write_text(src.replace('if cmd == "pr list":', POLL_HOOK + 'if cmd == "pr list":'))
        self.claims = self.S / "state" / "claims"
        self.env["AQ_LAND_REVIEW_TIMEOUT_S"] = "4"
        for k in ("AQ_LAND_NO_CLAIM", "AQ_LAND_CLAIM_TTL_S", "AQ_LAND_SLICE_CLAIM"):
            self.env.pop(k, None)

    def claim_path(self):
        return self.claims / f"{self.KEY}.claim"

    def put_claim(self, owner, pid, expires_in=3600):
        """Write a claim record exactly as aq-slice-claim stores it, as if another process had taken it."""
        self.claims.mkdir(parents=True, exist_ok=True)
        now = time.time()
        self.claim_path().write_text(json.dumps({
            "slice_id": self.KEY, "owner": owner, "pid": pid, "host": os.uname().nodename, "head": "x", "ts": "t",
            "acquired_at": now, "expires": now + expires_in, "ttl_seconds": 3600}))

    def dead_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        return p.pid

    def claim(self):
        try:
            return json.loads(self.claim_path().read_text())
        except OSError:
            return None

    def no_review_started(self):
        for lane in ("gemini", "codex", "local"):
            self.assertEqual(self.calls(lane), [], lane)

    def kinds(self):
        return [e["kind"] for e in self.failure_events()]


class PrClaim(ClaimBase):
    def test_second_land_on_the_same_pr_is_refused_with_a_typed_reason(self):
        self.put_claim("aq-land:codex", os.getpid())  # another lane's land, still running
        line = self.stop_line(self.land(expect=1))
        self.assertIn("STOP claim", line)
        self.assertIn("claimed by aq-land:codex", line)
        self.assertEqual(self.kinds()[-1], "land_claim_held")
        self.no_review_started()
        self.assertEqual(self.ghs().get("creates", 0), 0)
        self.assertEqual((self.claim() or {})["owner"], "aq-land:codex")  # the refused land never releases the holder's claim

    def test_same_lane_second_process_is_refused_while_the_first_is_alive(self):
        self.put_claim("aq-land:claude", os.getpid())
        self.assertIn("STOP claim", self.stop_line(self.land(expect=1)))
        self.assertEqual((self.claim() or {})["pid"], os.getpid())

    def test_concurrent_lands_only_one_proceeds(self):
        self.cfg({"gemini": {"mode": "silent"}, "codex": {"mode": "ok"}})
        first = subprocess.Popen([sys.executable, str(_mod.TOOL), "--worktree", str(self.wd), "--title", "t", "--body-file", str(self.S / "body.md")],
                                 env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if self.claim_path().exists():
                    break
                time.sleep(0.1)
            self.assertTrue(self.claim_path().exists(), "the first land never took the claim")
            line = self.stop_line(self.land("--author-lane", "claude", expect=1))
            self.assertIn("STOP claim", line)
            self.assertEqual((self.claim() or {})["pid"], first.pid)
        finally:
            first.kill()
            first.wait()

    def test_claim_is_released_on_success_and_on_terminal_failure(self):
        self.assertIn("claim land-feat_x: acquired", self.land(expect=0).stdout)  # held during the land, not vacuously absent
        self.assertIsNone(self.claim())
        self.tearDown_state()
        self.gh_state({})
        self.cfg({"gemini": {"mode": "negative"}, "codex": {"mode": "negative"}, "local": {"mode": "negative"}})
        self.assertIn("claim land-feat_x: acquired", self.land(expect=1).stdout)
        self.assertIsNone(self.claim())

    def test_resume_by_the_same_lane_after_a_crash_is_allowed(self):
        self.put_claim("aq-land:claude", self.dead_pid())
        r = self.land(expect=0)
        self.assertIn("claim land-feat_x: re-entered", r.stdout)
        self.assertIsNone(self.claim())

    def test_another_lane_cannot_take_a_crashed_holders_unexpired_claim(self):
        self.put_claim("aq-land:codex", self.dead_pid())
        self.assertIn("STOP claim", self.stop_line(self.land(expect=1)))

    def test_a_stale_claim_expires(self):
        self.put_claim("aq-land:codex", os.getpid(), expires_in=-5)
        r = self.land(expect=0)
        self.assertIn("acquired-after-stale-reclaim", r.stdout)
        self.assertIsNone(self.claim())

    def test_claim_ttl_follows_the_land_deadlines(self):
        self.land("--enqueue-land", "--author-lane", "codex", expect=0)
        env ={k: int(self.env[k]) for k in ("AQ_LAND_LOCK_WAIT_S", "AQ_LAND_CHECKS_TIMEOUT_S", "AQ_LAND_REVIEW_TIMEOUT_S")}
        want = env["AQ_LAND_LOCK_WAIT_S"] + 5 * env["AQ_LAND_REVIEW_TIMEOUT_S"] + env["AQ_LAND_CHECKS_TIMEOUT_S"] + 300 + 2 * 300
        self.assertEqual((self.claim() or {})["ttl_seconds"], want)


class ClaimTool(unittest.TestCase):
    """aq-slice-claim release: under the lock, owner AND pid AND host."""
    TOOL = str(HERE.parent / "ai" / "aq-slice-claim")

    def setUp(self):
        import tempfile
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.env = {**os.environ, "AQ_SLICE_CLAIMS_DIR": self.d.name}

    def tool(self, *a):
        r = subprocess.run([self.TOOL, *a, "--json"], capture_output=True, text=True, env=self.env)
        return json.loads(r.stdout)

    def test_stalled_first_process_cannot_release_the_second_processs_claim(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()  # the first process: its pid is gone, as if it had stalled past the TTL and been superseded
        self.assertTrue(self.tool("acquire", "s1", "--owner", "aq-land:claude", "--holder-pid", str(p.pid), "--reenter")["ok"])
        self.assertTrue(self.tool("acquire", "s1", "--owner", "aq-land:claude", "--holder-pid", str(os.getpid()), "--reenter")["ok"])
        stale = self.tool("release", "s1", "--owner", "aq-land:claude", "--holder-pid", str(p.pid), "--host", os.uname().nodename)
        self.assertEqual(stale["reason"], "not-holder-process")
        self.assertEqual(json.load(open(os.path.join(self.d.name, "s1.claim")))["pid"], os.getpid())
        wrong_host = self.tool("release", "s1", "--owner", "aq-land:claude", "--holder-pid", str(os.getpid()), "--host", "other-host")
        self.assertEqual(wrong_host["reason"], "not-holder-process")
        self.assertTrue(self.tool("release", "s1", "--owner", "aq-land:claude", "--holder-pid", str(os.getpid()))["ok"])

    def test_release_is_serialized_with_the_claim_lock(self):
        import fcntl
        self.assertTrue(self.tool("acquire", "s2", "--owner", "o", "--holder-pid", str(os.getpid()))["ok"])
        fd = os.open(os.path.join(self.d.name, ".s2.claim.lock"), os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            proc = subprocess.Popen([self.TOOL, "release", "s2", "--owner", "o", "--json"], env=self.env, stdout=subprocess.PIPE, text=True)
            with self.assertRaises(subprocess.TimeoutExpired):
                proc.wait(timeout=1)  # blocked on the lock held by a concurrent mutator
            self.assertTrue(os.path.exists(os.path.join(self.d.name, "s2.claim")))
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(proc.wait(timeout=10), 0)

    def test_pid_dead_rejects_non_positive_and_bool_and_reenter_checks_host(self):
        from importlib.machinery import SourceFileLoader
        m = SourceFileLoader("aq_slice_claim", self.TOOL).load_module()
        host = os.uname().nodename
        for bad in (0, -1, True, False):
            self.assertFalse(m._pid_dead({"pid": bad, "host": host}), bad)
        path = pathlib.Path(self.d.name) / "s3.claim"
        base = {"owner": "o", "pid": os.getpid()}
        path.write_text(json.dumps({**base, "host": "other-host"}))
        self.assertIsNone(m._reenter(path, {**base, "host": host}))  # same pid number on another host is a different holder
        path.write_text(json.dumps({**base, "host": host}))
        self.assertIsNotNone(m._reenter(path, {**base, "host": host}))


class HeadAgreement(ClaimBase):
    def test_local_head_ahead_of_the_pr_head_at_merge_is_refused(self):
        self.gh_state({"wd": str(self.wd), "on_poll": "commit"})
        line = self.stop_line(self.land(expect=1))
        self.assertIn("STOP guard", line)
        self.assertIn("is ahead of PR #77 head", line)
        self.assertIn("commit, push", line)
        self.assertEqual(self.kinds()[-1], "land_head_mismatch")
        self.assertEqual(self.ghs().get("merges", 0), 0)

    def test_dirty_tracked_tree_at_merge_is_refused(self):
        self.gh_state({"wd": str(self.wd), "on_poll": "dirty"})
        line = self.stop_line(self.land(expect=1))
        self.assertIn("STOP guard", line)
        self.assertIn("before merge", line)
        self.assertIn("scripts/foo.py", line)
        self.assertEqual(self.kinds()[-1], "land_dirty_tree")
        self.assertEqual(self.ghs().get("merges", 0), 0)

    def test_dirty_tracked_tree_before_review_is_refused(self):
        (self.wd / "scripts/foo.py").write_text("print('edited, not committed')\n")
        line = self.stop_line(self.land(expect=1))
        self.assertIn("STOP guard", line)
        self.assertIn("before review", line)
        self.assertEqual(self.kinds()[-1], "land_dirty_tree")
        self.no_review_started()
        self.assertEqual(self.ghs().get("creates", 0), 0)

    def test_index_only_divergence_at_merge_is_refused(self):
        self.gh_state({"wd": str(self.wd), "on_poll": "indexonly"})
        line = self.stop_line(self.land(expect=1))
        self.assertIn("STOP guard", line)
        self.assertIn("scripts/foo.py", line)
        self.assertEqual(self.kinds()[-1], "land_dirty_tree")
        self.assertEqual(self.ghs().get("merges", 0), 0)

    def test_transient_error_reading_the_pr_head_is_retried(self):
        self.env["AQ_LAND_RETRY_S"] = "0.05"
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "30"
        self.gh_state({"head_flaky": 2})
        r = self.land(expect=0)
        self.assertIn("transient gh error", r.stdout)
        self.assertEqual(self.ghs().get("merges", 0), 1)

    def test_staged_uncommitted_change_before_review_is_refused(self):
        self.change("scripts/bar.py", "print(2)\n", commit=False)
        self.assertIn("STOP guard", self.stop_line(self.land(expect=1)))
        self.no_review_started()


class RepairHandoff(ClaimBase):
    def test_repair_enqueues_a_land_item_with_an_owner_and_it_lands_later(self):
        r = self.land("--enqueue-land", "--author-lane", "codex", expect=0)
        self.assertIn("queued land item", r.stdout)
        item = json.loads((self.S / "state/land-queue/feat_x.json").read_text())
        self.assertEqual((item["owner"], item["branch"], item["status"], item["head"]), ("codex", "feat/x", "queued", self.g("rev-parse", "HEAD")))
        self.assertEqual((self.claim() or {})["owner"], "aq-land:codex")  # the recovery lane keeps its claim until it lands
        self.no_review_started()
        self.assertEqual(self.ghs().get("creates", 0), 0)
        self.assertIn("STOP claim", self.stop_line(self.land("--author-lane", "claude", expect=1)))  # nobody else lands it meanwhile
        r = self.land("--author-lane", "codex", expect=0)
        self.assertIn("landing the queued item", r.stdout)
        self.assertEqual(json.loads((self.S / "state/land-queue/feat_x.json").read_text())["status"], "landed")
        self.assertIsNone(self.claim())

    def test_non_owner_cannot_land_a_queued_item_even_after_the_claim_expired(self):
        self.land("--enqueue-land", "--author-lane", "codex", expect=0)
        self.claim_path().unlink()  # the owner's claim TTL ran out
        line = self.stop_line(self.land("--author-lane", "claude", expect=1))
        self.assertIn("STOP queue", line)
        self.assertEqual(self.kinds()[-1], "land_queue_not_owner")
        self.no_review_started()
        self.assertEqual(self.ghs().get("creates", 0), 0)
        self.assertEqual(json.loads((self.S / "state/land-queue/feat_x.json").read_text())["status"], "queued")
        self.assertIsNone(self.claim())  # the refused non-owner leaves no claim behind

    def test_failed_land_of_an_owned_queued_item_keeps_the_owners_claim(self):
        self.land("--enqueue-land", "--author-lane", "codex", expect=0)
        self.cfg({"gemini": {"mode": "negative"}, "codex": {"mode": "negative"}, "local": {"mode": "negative"}})
        self.land("--author-lane", "codex", expect=1)
        self.assertEqual((self.claim() or {})["owner"], "aq-land:codex")
        self.assertEqual(json.loads((self.S / "state/land-queue/feat_x.json").read_text())["status"], "queued")
        self.assertIn("STOP claim", self.stop_line(self.land("--author-lane", "claude", expect=1)))

    def test_owner_cancel_releases_the_claim_and_closes_the_item(self):
        self.land("--enqueue-land", "--author-lane", "codex", expect=0)
        self.assertIn("STOP claim", self.stop_line(self.land("--cancel-queued", "--author-lane", "claude", expect=1)))
        self.assertEqual(json.loads((self.S / "state/land-queue/feat_x.json").read_text())["status"], "queued")
        self.assertIn("cancelled", self.land("--cancel-queued", "--author-lane", "codex", expect=0).stdout)
        self.assertEqual(json.loads((self.S / "state/land-queue/feat_x.json").read_text())["status"], "cancelled")
        self.assertIsNone(self.claim())

    def test_enqueue_refuses_a_dirty_tree(self):
        (self.wd / "scripts/foo.py").write_text("print('edited')\n")
        self.assertIn("STOP guard", self.stop_line(self.land("--enqueue-land", "--author-lane", "codex", expect=1)))
        self.assertFalse((self.S / "state/land-queue").exists())


class ReleaseFailClosed(unittest.TestCase):
    def test_release_with_unwritable_claims_dir_emits_json_not_a_traceback(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            blocker = pathlib.Path(d) / "not-a-dir"
            blocker.write_text("x")  # a file where the claims dir must be: the lock dir cannot be created
            env = {**os.environ, "AQ_SLICE_CLAIMS_DIR": str(blocker / "claims")}
            p = subprocess.run([sys.executable, str(HERE.parent / "ai" / "aq-slice-claim"), "release", "k", "--owner", "o", "--json"],
                               env=env, text=True, capture_output=True)
            self.assertNotIn("Traceback", p.stderr)
            self.assertEqual(json.loads(p.stdout)["reason"], "cas-error")


if __name__ == "__main__":
    unittest.main()
