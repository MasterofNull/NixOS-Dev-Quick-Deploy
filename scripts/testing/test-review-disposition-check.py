#!/usr/bin/env python3
"""Tests for scripts/governance/check-review-disposition.py (review-disposition required PR check)."""
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/governance/check-review-disposition.py"
spec = importlib.util.spec_from_file_location("crd", SCRIPT)
crd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crd)

HEAD = "a" * 40
BODY = (
    "Author-lane: claude\nReview-Disposition: PASS\n"
    f"Reviewed-subject-sha256: {'b' * 64}\nReviewed-head-sha: {HEAD}\nReviewed-by: codex\n"
)
TREE = "d" * 40


def receipt(**kw):
    r = {"schema": 2, "repo": "o/r", "pr": 1, "reviewed_head_sha": HEAD, "tree": TREE, "base_commit": "e" * 40,
         "policy_version": crd.POLICY_VERSION, "run_id": "r1", "reviewer_lane": "codex", "author_lane": "claude",
         "verdict": "PASS", "output_file": "x.log", "output_sha256": "c" * 64, "created_at": "2026-11-06T00:00:00Z",
         "registry_output_sha256": "c" * 64, "output_bytes": 10}
    r.update(kw)
    return r


def ev(body, head=HEAD):
    return {"repository": {"full_name": "o/r"}, "pull_request": {"number": 1, "body": body, "head": {"sha": head}}}


class T(unittest.TestCase):
    """check() with a stubbed receipt loader: field rules and receipt binding."""

    def setUp(self):
        self._orig = crd._git
        self.rcpt = receipt()
        crd._git = lambda *a: TREE if a[0] == "rev-parse" else self._orig(*a)

    def tearDown(self):
        crd._git = self._orig

    def chk(self, event):
        return crd.check(event, lambda n, rh: (self.rcpt, None))

    def test_missing_receipt_fails(self):
        self.rcpt = None
        self.assertTrue(any("missing receipt" in e for e in self.chk(ev(BODY))))

    def test_legacy_review_receipt_line_is_ignored(self):
        self.rcpt = None
        errs = self.chk(ev(BODY + "Review-Receipt: .agent/reviews/receipts/pr1-aaaaaaaaaaaa.json\n"))
        self.assertTrue(any("missing receipt" in e for e in errs), errs)

    def test_reviewer_mismatch_fails(self):
        self.rcpt = receipt(reviewer_lane="gemini")
        self.assertTrue(any("reviewer_lane" in e for e in self.chk(ev(BODY))))

    def test_request_changes_and_bad_hash_fail(self):
        self.rcpt = receipt(verdict="REQUEST_CHANGES", output_sha256="zz")
        self.assertTrue(any("output_sha256" in e for e in self.chk(ev(BODY))))
        self.rcpt = receipt(verdict="REQUEST_CHANGES")
        self.assertTrue(any("verdict" in e for e in self.chk(ev(BODY))))

    def test_valid(self):
        self.assertEqual(self.chk(ev(BODY)), [])
        self.rcpt = receipt(verdict="PASS_WITH_FOLLOWUPS")
        self.assertEqual(self.chk(ev(BODY.replace("PASS", "PASS_WITH_FOLLOWUPS", 1).replace("\n", "\r\n"))), [])

    def test_missing_fields(self):
        errs = self.chk(ev("just a summary"))
        self.assertGreaterEqual(len(errs), 5)
        self.assertEqual(self.chk(ev(None))[0], "missing Review-Disposition")

    def test_same_lane(self):
        errs = self.chk(ev(BODY.replace("Reviewed-by: codex", "Reviewed-by: Claude")))
        self.assertTrue(any("must differ" in e for e in errs))

    def test_stale_head(self):
        errs = self.chk(ev(BODY, head="c" * 40))
        self.assertTrue(any("stale review" in e for e in errs))

    def test_bad_disposition_and_hex(self):
        errs = self.chk(ev(BODY.replace("PASS", "ACCEPTED", 1).replace("b" * 64, "xyz")))
        self.assertEqual(len(errs), 3)  # disposition, hex, receipt verdict mismatch

    def test_receipt_type_confusion_rejected(self):
        for kw in ({"schema": True}, {"run_id": {"a": 1}}, {"reviewer_lane": None}, {"author_lane": None},
                   {"pr": True}, {"verdict": ""}, {"reviewed_head_sha": "a" * 12}, {"run_id": " "}, {"schema": 1}):
            self.rcpt = receipt(**kw)
            self.assertNotEqual(self.chk(ev(BODY)), [], kw)

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "e.json"
            p.write_text(json.dumps(ev("x")))
            r = subprocess.run([sys.executable, str(SCRIPT), str(p)], capture_output=True)
            self.assertEqual(r.returncode, 1)

    def test_legacy_machinery_is_gone(self):
        for name in ("LEGACY_MAX_PR", "receipt_only_update", "check_receipt", "RECEIPT_PREFIX"):
            self.assertFalse(hasattr(crd, name), name)


def _run(cwd, *a):
    return subprocess.run(["/run/current-system/sw/bin/git" if pathlib.Path("/run/current-system/sw/bin/git").exists() else "git", *a],
                          cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class MergeTolerant(unittest.TestCase):
    """Head-binding with a real temp repo: merge-only updates pass, content changes fail."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        g = lambda *a: _run(self.d, *a)
        g("init", "-q", "-b", "main")
        g("config", "user.email", "t@t")
        g("config", "user.name", "t")
        g("config", "commit.gpgsign", "false")
        (pathlib.Path(self.d) / "base.txt").write_text("base\n")
        g("add", "."); g("commit", "-qm", "base")
        self.base0 = g("rev-parse", "HEAD")
        g("checkout", "-qb", "pr")
        (pathlib.Path(self.d) / "feat.txt").write_text("feat\n")
        g("add", "."); g("commit", "-qm", "feat")
        self.reviewed = g("rev-parse", "HEAD")
        g("checkout", "-q", "main")
        (pathlib.Path(self.d) / "other.txt").write_text("other\n")
        g("add", "."); g("commit", "-qm", "main moves")
        self.base1 = g("rev-parse", "HEAD")
        g("checkout", "-q", "pr")
        self.g = g

    def tearDown(self):
        self._tmp.cleanup()

    def _check(self, head, reviewed=None, base=None):
        body = BODY.replace(HEAD, reviewed or self.reviewed)
        e = {"pull_request": {"body": body, "head": {"sha": head}, "base": {"sha": base or self.base1}}}
        old = os.getcwd()
        os.chdir(self.d)
        try:
            errs = crd.check(e, lambda n, rh: (None, None))  # head binding only: drop receipt-lookup errors
            return [x for x in errs if not x.startswith(('event lacks', 'missing receipt'))]
        finally:
            os.chdir(old)

    def test_merge_only_update_passes(self):
        self.g("merge", "-q", "--no-ff", "-m", "Update branch", "main")
        self.assertEqual(self._check(self.g("rev-parse", "HEAD")), [])

    def test_extra_commit_fails(self):
        self.g("merge", "-q", "--no-ff", "-m", "Update branch", "main")
        (pathlib.Path(self.d) / "feat.txt").write_text("changed\n")
        self.g("commit", "-qam", "extra")
        errs = self._check(self.g("rev-parse", "HEAD"))
        self.assertTrue(any("stale review" in e and "net change differs" in e for e in errs), errs)

    def test_not_ancestor_fails(self):
        self.g("reset", "-q", "--hard", self.base0)
        (pathlib.Path(self.d) / "feat.txt").write_text("rewritten\n")
        self.g("add", "."); self.g("commit", "-qm", "rewritten")
        errs = self._check(self.g("rev-parse", "HEAD"))
        self.assertTrue(any("stale review" in e and "not an ancestor" in e for e in errs), errs)

    def test_missing_reviewed_fails(self):
        errs = self._check(self.g("rev-parse", "HEAD"), reviewed="d" * 40)
        self.assertTrue(any("stale review" in e and "unavailable" in e for e in errs), errs)

    def test_whitespace_only_change_fails(self):
        f = pathlib.Path(self.d) / "m.py"
        self.g("checkout", "-q", "-B", "pr", self.reviewed)
        f.write_text("if x:\n    a()\nb()\n")
        self.g("add", "."); self.g("commit", "-qm", "py")
        self.reviewed = self.g("rev-parse", "HEAD")
        f.write_text("if x:\n    a()\n    b()\n")
        self.g("commit", "-qam", "indent")
        self.g("merge", "-q", "--no-ff", "-m", "Update branch", "main")
        errs = self._check(self.g("rev-parse", "HEAD"))
        self.assertTrue(any("net change differs" in e for e in errs), errs)


REPO = "o/r"


class OffBranch(unittest.TestCase):
    """Live-state evaluation with a local bare origin and a stubbed GitHub API (no network)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        t = pathlib.Path(self._tmp.name)
        self.bare, self.wd = str(t / "origin.git"), str(t / "wd")
        _run(str(t), "init", "-q", "--bare", "-b", "main", self.bare)
        os.mkdir(self.wd)
        self.g = lambda *a: _run(self.wd, *a)
        g = self.g
        g("init", "-q", "-b", "main"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
        g("config", "commit.gpgsign", "false"); g("remote", "add", "origin", self.bare)
        (pathlib.Path(self.wd) / "base.txt").write_text("base\n")
        g("add", "."); g("commit", "-qm", "base"); self.base = g("rev-parse", "HEAD")
        g("checkout", "-qb", "pr")
        (pathlib.Path(self.wd) / "feat.txt").write_text("feat\n")
        g("add", "."); g("commit", "-qm", "feat")
        self.head = g("rev-parse", "HEAD"); self.tree = g("rev-parse", "HEAD^{tree}")
        g("push", "-q", "origin", "main", f"{self.head}:refs/pull/1/head")
        self.body = (f"Author-lane: claude\nReview-Disposition: PASS\nReviewed-subject-sha256: {'b' * 64}\n"
                     f"Reviewed-head-sha: {self.head}\nReviewed-by: codex\n")
        self.api_fail = False
        self.mutate = {}
        self.live = {"head": {"sha": self.head}, "base": {"sha": self.base, "ref": "main", "repo": {"full_name": REPO}}, "body": self.body}

    def tearDown(self):
        self._tmp.cleanup()

    def rec(self, **kw):
        r = {"schema": 2, "repo": REPO, "pr": 1, "reviewed_head_sha": self.head, "tree": self.tree, "base_commit": self.base,
             "policy_version": crd.POLICY_VERSION, "run_id": "r1", "reviewer_lane": "codex", "author_lane": "claude",
             "verdict": "PASS", "output_file": "x.log", "output_sha256": "c" * 64, "created_at": "2026-11-06T00:00:00Z",
         "registry_output_sha256": "c" * 64, "output_bytes": 10}
        r.update(kw)
        return r

    def publish(self, r, name=None, raw=None, parent=True, mode="100644"):
        """Append a receipt file to the bare repo's review-receipts branch (test double for `publish`)."""
        name = name or f"receipts/pr{r['pr']}-{r['reviewed_head_sha'][:12]}.json"
        env = {**os.environ, "GIT_INDEX_FILE": os.path.join(self._tmp.name, "idx"), "GIT_AUTHOR_NAME": "t",
               "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        run = lambda *a, i=None: subprocess.run(["git", "-C", self.wd, *a], env=env, input=i, capture_output=True,
                                                 text=True, check=True).stdout.strip()
        if os.path.exists(env["GIT_INDEX_FILE"]):
            os.remove(env["GIT_INDEX_FILE"])
        par = subprocess.run(["git", "-C", self.bare, "rev-parse", "-q", "--verify", "refs/heads/review-receipts"],
                             capture_output=True, text=True).stdout.strip()
        if par:
            run("fetch", "-q", "origin", "refs/heads/review-receipts"); run("read-tree", par)
        blob = run("hash-object", "-w", "--stdin", i=raw if raw is not None else json.dumps(r))
        run("update-index", "--add", "--cacheinfo", f"{mode},{blob},{name}")
        c = run("commit-tree", run("write-tree"), "-m", "r", *(["-p", par] if par else []))
        run("push", "-q", "origin", f"{c}:refs/heads/review-receipts")

    def evaluate(self, event=None, number=1, fetch_head=True):
        self.calls = 0

        def get(url):
            self.calls += 1
            if self.api_fail:
                raise OSError("api down")
            if self.calls in self.mutate:
                self.mutate[self.calls]()
            self.assertTrue(url.endswith(f"/repos/{REPO}/pulls/{number}"), url)
            return self.live
        old = os.getcwd()
        os.chdir(self.wd)
        try:
            ev = event or {"repository": {"full_name": REPO},
                           "pull_request": {"number": number, "body": "", "head": {"sha": (self.live.get("head") or {}).get("sha", self.head)}}}
            return crd.evaluate(ev, get=get, fetch_head=fetch_head)
        finally:
            os.chdir(old)

    def test_revoked_receipt_fails_ci(self):
        self.publish(self.rec())
        self.assertEqual(self.evaluate(), [])
        self.publish({"pr": 1, "reviewed_head_sha": self.head}, name=f"revocations/pr1-{self.head[:12]}.json",
                     raw=json.dumps({"schema": 1, "pr": 1, "reviewed_head_sha": self.head, "reason": "hand-minted"}))
        errs = self.evaluate()
        self.assertTrue(any("REVOKED" in e and "hand-minted" in e for e in errs), errs)

    def test_new_receipt_without_wrapper_recorded_hash_fails_ci(self):
        self.publish(self.rec(registry_output_sha256=None, output_bytes=None))
        errs = self.evaluate()
        self.assertTrue(any("wrapper-recorded output hash" in e for e in errs), errs)

    def test_new_receipt_with_wrapper_recorded_hash_passes_ci(self):
        self.publish(self.rec())
        self.assertEqual(self.evaluate(), [])
        self.publish(self.rec(registry_output_sha256="d" * 64),
                     name=f"receipts/pr1-{self.head[:12]}.json")
        self.assertTrue(any("wrapper-recorded" in e for e in self.evaluate()))  # recorded hash must equal output_sha256

    def test_valid_receipt_head_unchanged(self):
        self.publish(self.rec())
        self.assertEqual(self.evaluate(), [])
        self.assertEqual(self.g("rev-parse", "pr"), self.head)  # no receipt commit on the PR branch

    def test_edit_event_with_stale_body_reads_live_body(self):
        # Same-second push and edit: the event for the final head carries an empty/old body; the live body decides.
        self.publish(self.rec())
        ev = {"repository": {"full_name": REPO}, "pull_request": {"number": 1, "body": "", "head": {"sha": self.head}}}
        self.assertEqual(self.evaluate(ev), [])
        # Re-run on an unchanged head picks up a corrected body.
        self.live["body"] = "wrong"
        self.assertTrue(self.evaluate(ev))
        self.live["body"] = self.body
        self.assertEqual(self.evaluate(ev), [])

    def test_event_for_old_head_is_stale_and_never_validates_the_live_head(self):
        self.publish(self.rec())
        ev = {"repository": {"full_name": REPO}, "pull_request": {"number": 1, "body": self.body, "head": {"sha": "9" * 40}}}
        errs = self.evaluate(ev)
        self.assertTrue(any("stale run" in e for e in errs), errs)
        errs = self.evaluate({"repository": {"full_name": REPO}, "pull_request": {"number": 1}})
        self.assertTrue(any("lacks the PR head" in e for e in errs), errs)

    def test_head_or_body_changed_during_check_fails(self):
        self.publish(self.rec())
        self.mutate = {2: lambda: self.live.update(body="edited after the receipt was read")}
        errs = self.evaluate()
        self.assertTrue(any("changed while the check ran" in e for e in errs), errs)
        self.mutate = {2: lambda: self.live.update(head={"sha": "8" * 40})}
        self.live["body"] = self.body
        self.assertTrue(any("changed while the check ran" in e for e in errs + self.evaluate()))

    def test_api_failure_fails_closed(self):
        self.publish(self.rec())
        self.api_fail = True
        errs = self.evaluate()
        self.assertTrue(any("failing closed" in e for e in errs), errs)
        self.api_fail = False
        self.live = {"head": {}}
        self.assertTrue(any("failing closed" in e for e in self.evaluate()))

    def test_live_head_not_fetchable_or_moved_fails(self):
        self.publish(self.rec())
        self.live["head"]["sha"] = "9" * 40
        self.live["body"] = self.body.replace(self.head, "9" * 40)
        self.assertTrue(any("moved" in e or "cannot fetch" in e for e in self.evaluate()))

    def test_missing_receipt_and_missing_branch(self):
        errs = self.evaluate()  # branch absent
        self.assertTrue(any("missing receipt" in e for e in errs), errs)
        self.publish(self.rec(), name="receipts/pr9-aaaaaaaaaaaa.json")  # branch exists, wrong file
        self.assertTrue(any("missing receipt" in e for e in self.evaluate()))

    def test_malformed_receipt_rejected(self):
        self.publish(self.rec(), raw="{not json")
        self.assertTrue(any("cannot read" in e for e in self.evaluate()))

    def test_schema_and_type_confusion_rejected(self):
        for kw in ({"schema": 1}, {"schema": True}, {"pr": True}, {"repo": None}, {"tree": "abc"}, {"base_commit": ""},
                   {"output_sha256": "zz"}, {"policy_version": "other"}, {"run_id": " "}):
            self.setUp_branch_reset()
            self.publish(self.rec(**kw))
            self.assertNotEqual(self.evaluate(), [], kw)

    def setUp_branch_reset(self):
        subprocess.run(["git", "-C", self.bare, "update-ref", "-d", "refs/heads/review-receipts"], capture_output=True)

    def test_self_review_rejected(self):
        self.publish(self.rec(reviewer_lane="claude"))
        self.live["body"] = self.body.replace("Reviewed-by: codex", "Reviewed-by: claude")
        errs = self.evaluate()
        self.assertTrue(any("self-review" in e or "must differ" in e for e in errs), errs)

    def test_lane_and_verdict_mismatch_rejected(self):
        for kw in ({"reviewer_lane": "gemini"}, {"author_lane": "qwen"}, {"verdict": "PASS_WITH_FOLLOWUPS"}, {"verdict": "REQUEST_CHANGES"}):
            self.setUp_branch_reset()
            self.publish(self.rec(**kw))
            self.assertNotEqual(self.evaluate(), [], kw)

    def test_replay_onto_other_pr_head_repo_rejected(self):
        # receipt for PR 2 copied to PR 1's path
        self.publish(self.rec(pr=2), name=f"receipts/pr1-{self.head[:12]}.json")
        self.assertTrue(any("replay" in e for e in self.evaluate()))
        self.setUp_branch_reset()
        self.publish(self.rec(repo="evil/fork"))
        self.assertTrue(any("replay" in e for e in self.evaluate()))
        # receipt for another head (and tree) under this head's path
        self.setUp_branch_reset()
        other = "d" * 40
        self.publish(self.rec(reviewed_head_sha=other, tree="e" * 40), name=f"receipts/pr1-{self.head[:12]}.json")
        errs = self.evaluate()
        self.assertTrue(any("reviewed_head_sha" in e for e in errs), errs)
        # right head, wrong tree
        self.setUp_branch_reset()
        self.publish(self.rec(tree="e" * 40))
        self.assertTrue(any("tree" in e for e in self.evaluate()))

    def test_stale_head_rejected(self):
        digest, _ = crd.subject_diff(self.base, self.head, self.wd)
        self.publish(self.rec(subject_diff_sha256=digest))
        (pathlib.Path(self.wd) / "feat.txt").write_text("changed\n")
        self.g("commit", "-qam", "more")
        new = self.g("rev-parse", "HEAD")
        self.assertNotEqual(crd.subject_diff(self.base, new, self.wd)[0], digest)
        self.g("push", "-q", "-f", "origin", f"{new}:refs/pull/1/head")
        self.live["head"]["sha"] = new
        errs = self.evaluate()
        self.assertTrue(any("stale review" in e or "net change differs" in e for e in errs), errs)

    def test_merge_only_update_keeps_receipt_valid(self):
        digest, _ = crd.subject_diff(self.base, self.head, self.wd)
        self.publish(self.rec(subject_diff_sha256=digest))
        self.g("checkout", "-q", "main")
        (pathlib.Path(self.wd) / "other.txt").write_text("o\n")
        self.g("add", "."); self.g("commit", "-qm", "main moves")
        nb = self.g("rev-parse", "HEAD")
        self.g("push", "-q", "origin", "main")
        self.g("checkout", "-q", "pr")
        self.g("merge", "-q", "--no-ff", "-m", "Update branch", "main")
        new = self.g("rev-parse", "HEAD")
        self.g("push", "-q", "-f", "origin", f"{new}:refs/pull/1/head")
        self.live["head"]["sha"], self.live["base"]["sha"] = new, nb
        self.assertEqual(crd.subject_diff(nb, new, self.wd)[0], digest)
        self.assertEqual(self.evaluate(), [])
        self.publish(self.rec())
        self.assertTrue(any("cannot reuse receipt" in e for e in self.evaluate()))
        self.publish(self.rec(subject_diff_sha256=digest))
        self.publish({}, name=f"revocations/pr1-{new[:12]}.json", raw='{"reason":"revoked"}')
        errors = self.evaluate()
        self.assertTrue(any("REVOKED" in error for error in errors), errors)
        self.setUp_branch_reset()
        self.publish(self.rec(subject_diff_sha256=digest))
        self.publish({}, name=f"revocations/pr1-{self.head[:12]}.json", raw='{"reason":"revoked"}')
        self.assertTrue(any("REVOKED" in e for e in self.evaluate()))

    def test_intermediate_revocation_blocks_subject_reuse(self):
        digest, _ = crd.subject_diff(self.base, self.head, self.wd)
        self.publish(self.rec(subject_diff_sha256=digest))
        heads = []
        for name in ("upstream-one", "upstream-two"):
            self.g("checkout", "-q", "main")
            (pathlib.Path(self.wd) / name).write_text(name)
            self.g("add", name)
            self.g("commit", "-qm", name)
            self.g("push", "-q", "origin", "main")
            self.g("checkout", "-q", "pr")
            self.g("merge", "-q", "--no-edit", "main")
            heads.append(self.g("rev-parse", "HEAD"))
        intermediate, target = heads
        self.g("push", "-q", "origin", f"{target}:refs/pull/1/head")
        self.live["head"]["sha"], self.live["base"]["sha"] = target, self.g("rev-parse", "main")
        self.assertEqual(self.evaluate(), [])
        self.publish({}, name=f"revocations/pr1-{intermediate[:12]}.json", raw='{"reason":"revoked"}')
        errors = self.evaluate()
        self.assertTrue(any(intermediate[:12] in e and "REVOKED" in e for e in errors), errors)

    def test_unreadable_offbranch_receipt_fails(self):
        cases = {"malformed": dict(raw="{nope"), "null": dict(raw="null"), "list": dict(raw="[]"),
                 "symlink": dict(mode="120000")}
        for name, kw in cases.items():
            self.setUp_branch_reset()
            self.publish(self.rec(), **kw)
            self.assertTrue(self.evaluate(), name)
        # branch exists but cannot be fetched
        self.setUp_branch_reset()
        self.publish(self.rec())
        self.g("remote", "set-url", "origin", str(pathlib.Path(self.wd) / "nowhere.git"))
        self.assertTrue(self.evaluate(fetch_head=False))

    def test_committed_in_tree_receipt_is_no_longer_accepted(self):
        rp = pathlib.Path(self.wd) / ".agent/reviews/receipts/pr1-x.json"
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps({**self.rec(), "schema": 1}))
        self.g("add", "."); self.g("commit", "-qm", "legacy receipt")
        new = self.g("rev-parse", "HEAD")
        self.g("push", "-q", "-f", "origin", f"{new}:refs/pull/1/head")
        self.live["head"]["sha"] = new
        self.live["body"] = self.body + "Review-Receipt: .agent/reviews/receipts/pr1-x.json\n"
        errs = self.evaluate()
        self.assertTrue(errs, errs)  # the new head is not the reviewed head and no off-branch receipt exists


    def _evil_merge(self):
        """PR retargeted to an attacker branch holding unreviewed commit E; clean merge (reviewed head, E)."""
        self.publish(self.rec())
        self.g("checkout", "-q", "-b", "evil", self.base)
        (pathlib.Path(self.wd) / "evil.txt").write_text("unreviewed\n")
        self.g("add", "."); self.g("commit", "-qm", "E")
        e = self.g("rev-parse", "HEAD")
        self.g("push", "-q", "origin", "evil")
        self.g("checkout", "-q", "pr")
        self.g("merge", "-q", "--no-ff", "-m", "Update branch", "evil")
        new = self.g("rev-parse", "HEAD")
        self.g("push", "-q", "-f", "origin", f"{new}:refs/pull/1/head")
        self.live["head"]["sha"] = new
        return e

    def test_attacker_selected_base_throughout_rejected(self):
        e = self._evil_merge()
        self.live["base"].update(sha=e, ref="evil")
        errs = self.evaluate()
        self.assertTrue(any("only" in x and "main" in x for x in errs), errs)
        # even a forged ref=main with the attacker sha cannot launder E: ancestry is tested against origin's main
        self.live["base"].update(ref="main")
        errs = self.evaluate()
        self.assertTrue(any("not in the base branch" in x for x in errs), errs)

    def test_base_changing_back_to_main_between_reads_rejected(self):
        e = self._evil_merge()
        self.live["base"].update(sha=e, ref="evil")
        self.mutate = {2: lambda: self.live["base"].update(sha=self.base, ref="main")}
        self.assertTrue(self.evaluate())
        # base changes between reads while a legitimately reviewed head looks acceptable
        self.g("push", "-q", "-f", "origin", f"{self.head}:refs/pull/1/head")
        self.live["head"]["sha"] = self.head
        self.live["base"].update(sha=self.base, ref="main")
        self.mutate = {2: lambda: self.live["base"].update(sha=self.head)}
        self.assertTrue(any("changed while the check ran" in x for x in self.evaluate()))
        self.mutate = {2: lambda: self.live["base"].update(ref="evil")}
        self.live["base"].update(sha=self.base, ref="main")
        self.assertTrue(self.evaluate())

    def test_foreign_repo_base_rejected(self):
        self.publish(self.rec())
        self.live["base"]["repo"] = {"full_name": "evil/fork"}
        self.assertTrue(any("only" in x for x in self.evaluate()))

    def test_main_throughout_control_passes(self):
        self.publish(self.rec())
        self.assertEqual(self.evaluate(), [])

    def test_real_http_api_path(self):
        import http.server, threading
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                ok = self.path == f"/repos/{REPO}/pulls/1" and self.headers.get("Authorization") == "Bearer tok"
                self.send_response(200 if ok else 404)
                self.end_headers()
                self.wfile.write(json.dumps(outer.live if ok else {}).encode())

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.publish(self.rec())
        env = {k: os.environ.get(k) for k in ("GITHUB_API_URL", "GH_TOKEN")}
        os.environ["GITHUB_API_URL"], os.environ["GH_TOKEN"] = f"http://127.0.0.1:{srv.server_port}", "tok"
        old = os.getcwd()
        os.chdir(self.wd)
        try:
            ev1 = {"repository": {"full_name": REPO}, "pull_request": {"number": 1, "head": {"sha": self.head}}}
            self.assertEqual(crd.evaluate(ev1), [])
            os.environ["GH_TOKEN"] = "bad"  # 404 -> HTTPError -> fail closed
            self.assertTrue(any("failing closed" in e for e in crd.evaluate(ev1)))
        finally:
            os.chdir(old)
            srv.shutdown()
            for k, v in env.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def test_event_without_pr_number_fails(self):
        self.assertTrue(self.evaluate({"pull_request": {}}))


class Relocation(unittest.TestCase):
    """Merge-only updates must be clean automatic merges; a patch-id match is not enough."""

    LINES = ["k"] * 3 + ["b"] + ["k"] * 6 + ["b"] + ["k"] * 3

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        g = self.g = lambda *a: _run(self.d, *a)
        g("init", "-q", "-b", "main"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
        g("config", "commit.gpgsign", "false")
        self.write("m.txt", self.LINES)
        g("add", "."); g("commit", "-qm", "base"); self.base0 = g("rev-parse", "HEAD")
        g("checkout", "-qb", "pr")
        self.write("m.txt", self.edit(first=True))
        g("commit", "-qam", "reviewed change"); self.reviewed = g("rev-parse", "HEAD")

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, lines):
        (pathlib.Path(self.d) / name).write_text("\n".join(lines) + "\n")

    def edit(self, first):
        out = list(self.LINES)
        out[3 if first else 10] = "B"
        return out

    def main_commit(self, name="other.txt", lines=("o",)):
        self.g("checkout", "-q", "main")
        self.write(name, list(lines))
        self.g("add", "."); self.g("commit", "-qm", "main moves")
        base = self.g("rev-parse", "HEAD")
        self.g("checkout", "-q", "pr")
        return base

    def errs(self, base, number=None):
        pr = {"body": BODY.replace(HEAD, self.reviewed), "head": {"sha": self.g("rev-parse", "HEAD")}, "base": {"sha": base}}
        if number:
            pr["number"] = number
        old = os.getcwd()
        os.chdir(self.d)
        try:
            return crd.check({"pull_request": pr, "repository": {"full_name": REPO}}, lambda n, rh: (None, None))
        finally:
            os.chdir(old)

    def stale(self, errs):
        return any("stale review" in e and "net change differs" in e for e in errs)

    def test_patch_id_equal_relocation_commit_rejected(self):
        base = self.main_commit()
        self.write("m.txt", self.edit(first=False))  # same edit, other hunk: identical patch-id
        self.g("commit", "-qam", "relocate")
        self.g("merge", "-q", "--no-ff", "-m", "Update branch", "main")
        self.assertTrue(self.stale(self.errs(base)), self.errs(base))

    def test_relocation_hidden_inside_merge_rejected(self):
        base = self.main_commit()
        self.g("merge", "-q", "--no-ff", "--no-commit", "main")
        self.write("m.txt", self.edit(first=False))
        self.g("add", "."); self.g("commit", "-qm", "Update branch")
        self.assertTrue(self.stale(self.errs(base)), self.errs(base))

    def test_clean_upstream_edit_to_pr_file_blocks_subject_reuse(self):
        digest, _ = crd.subject_diff(self.base0, self.reviewed, self.d)
        base = self.main_commit("m.txt", self.edit(first=False))
        self.g("merge", "-q", "--no-ff", "-m", "Update branch", "main")
        head = self.g("rev-parse", "HEAD")
        receipt = {"reviewed_head_sha": self.reviewed, "base_commit": self.base0,
                   "subject_diff_sha256": digest}
        self.assertTrue(crd.merge_only_update(self.reviewed, head, base, self.d)[0])
        self.assertFalse(crd.subject_reuse(receipt, head, base, self.d))

    def test_hand_resolved_conflict_rejected(self):
        digest, _ = crd.subject_diff(self.base0, self.reviewed, self.d)
        changed = list(self.LINES); changed[3] = "Z"
        base = self.main_commit("m.txt", changed)
        r = subprocess.run(["git", "-C", self.d, "merge", "--no-ff", "-m", "x", "main"], capture_output=True)
        self.assertNotEqual(r.returncode, 0)  # really conflicts
        self.write("m.txt", self.edit(first=True))
        self.g("add", "."); self.g("commit", "-qm", "Update branch (resolved by hand)")
        head = self.g("rev-parse", "HEAD")
        self.assertNotEqual(crd.subject_diff(base, head, self.d)[0], digest)
        self.assertTrue(self.stale(self.errs(base)), self.errs(base))

    def test_merge_of_commit_outside_base_rejected(self):
        base = self.main_commit()
        self.g("checkout", "-qb", "side", self.base0)
        self.write("side.txt", ["s"])
        self.g("add", "."); self.g("commit", "-qm", "unreviewed side work")
        self.g("checkout", "-q", "pr")
        self.g("merge", "-q", "--no-ff", "-m", "Update branch", "side")
        errs = self.errs(base)
        self.assertTrue(any("not in the base branch" in e for e in errs), errs)

    def test_clean_automatic_merge_accepted(self):
        base = self.main_commit()
        self.g("merge", "-q", "--no-ff", "-m", "Update branch", "main")
        self.assertFalse([e for e in self.errs(base) if "stale" in e])


WORKFLOW = ROOT / ".github/workflows/review-disposition.yml"


def _code(text):
    """Workflow text without comment lines or trailing comments."""
    return "\n".join(re.sub(r"(^|\s)#.*$", "", ln).rstrip() for ln in text.splitlines())


# Only `pull_request_target` is accepted as a trigger; `pull_request` and any other trigger is rejected.
TARGET_ONLY = True


def workflow_problems(text, target_only=None):
    """Static trust-boundary problems in a review-disposition workflow (empty list = trusted-base design)."""
    code, errs = _code(text), []
    on = re.search(r"^on:\s*\n((?:[ \t]+.*\n|\n)*)", code + "\n", re.M)
    triggers = set(re.findall(r"^  (\w+):", on.group(1), re.M)) if on else set()
    if "pull_request_target" not in triggers:
        errs.append("workflow is not triggered by pull_request_target (the PR's own workflow would judge it)")
    allowed = {"pull_request_target"} | (set() if (TARGET_ONLY if target_only is None else target_only) else {"pull_request"})
    extra = triggers - allowed
    if extra:
        errs.append(f"extra triggers run from the PR merge ref: {sorted(extra)}")
    for ln in code.splitlines():
        if re.search(r"github\.event\.pull_request\.head|github\.head_ref|refs/pull/|refs/merge", ln):
            errs.append(f"references the PR head/merge ref: {ln.strip()}")
        m = re.match(r"\s*(?:-\s+)?(ref|repository):\s*(.*)$", ln)
        if m:
            errs.append(f"checkout overrides {m.group(1)} (must default to the base branch): {ln.strip()}")
        run = re.match(r"\s*(?:-\s+)?run:\s*(.*)$", ln)
        if run and not re.fullmatch(r'python3 scripts/governance/[\w-]+\.py "\$GITHUB_EVENT_PATH"', run.group(1).strip()):
            errs.append(f"run step is not a base-checkout governance script: {ln.strip()}")
        if re.search(r"git (checkout|switch|worktree|merge|pull)|gh pr checkout|\./|\bbash\b|\bsource\b", ln) and "uses:" not in ln:
            errs.append(f"step may execute or check out PR content: {ln.strip()}")
    uses = re.findall(r"uses:\s*(\S+)", code)
    if len(uses) != 1 or not uses[0].startswith("actions/checkout@"):
        errs.append(f"the only action must be actions/checkout, got {uses}")
    if not re.search(r"persist-credentials:\s*false\b", code):
        errs.append("checkout lacks persist-credentials: false")
    pblock = re.findall(r"permissions:\s*\n((?:[ \t]+[\w-]+:\s*\S+\n)+)", code + "\n")
    if not pblock:
        errs.append("no explicit permissions block")
    for blk in pblock:
        for k, v in re.findall(r"([\w-]+):\s*(\S+)", blk):
            if v not in ("read", "none"):
                errs.append(f"permission {k}: {v} is not read-only")
    if re.search(r"permissions:\s*(write-all|read-all)", code):
        errs.append("permissions shorthand is not minimal")
    if re.search(r"secrets\.", code):
        errs.append("workflow references secrets")
    return errs


class WorkflowTrustBoundary(unittest.TestCase):
    """The required check must judge a PR with code from main, not from the PR."""

    def test_current_workflow_is_trusted_base(self):
        self.assertEqual(workflow_problems(WORKFLOW.read_text()), [])

    def test_final_form_rejects_pull_request_trigger(self):
        errs = workflow_problems(WORKFLOW.read_text(), target_only=True)
        self.assertEqual([e for e in errs if "extra triggers" in e], ["extra triggers run from the PR merge ref: ['pull_request']"] if "\n  pull_request:" in _code(WORKFLOW.read_text()) else [])

    def test_job_name_is_required_context(self):
        self.assertEqual(re.findall(r"^    name: (.*)$", _code(WORKFLOW.read_text()), re.M), ["review-disposition"])

    def test_old_pull_request_workflow_fails(self):
        old = (
            "on:\n  pull_request:\n    types: [opened]\n  pull_request_review:\n    types: [submitted]\n"
            "permissions:\n  contents: read\n  pull-requests: read\njobs:\n  j:\n    steps:\n"
            "      - uses: actions/checkout@abc  # v5\n        with:\n          fetch-depth: 0\n"
            "      - run: python3 scripts/governance/check-review-disposition.py \"$GITHUB_EVENT_PATH\"\n"
        )
        errs = workflow_problems(old)
        self.assertTrue(any("not triggered by pull_request_target" in e for e in errs), errs)
        self.assertTrue(any("persist-credentials" in e for e in errs), errs)

    def test_head_checkout_and_write_permission_fail(self):
        bad = (
            "on:\n  pull_request_target:\n    types: [opened]\npermissions:\n  contents: write\njobs:\n  j:\n    steps:\n"
            "      - uses: actions/checkout@abc\n        with:\n          ref: ${{ github.event.pull_request.head.sha }}\n"
            "          persist-credentials: false\n      - run: ./scripts/x.sh\n"
        )
        errs = workflow_problems(bad)
        for needle in ("head/merge ref", "overrides ref", "not read-only", "not a base-checkout"):
            self.assertTrue(any(needle in e for e in errs), (needle, errs))


class PullRequestTargetPayload(unittest.TestCase):
    """The event shape pull_request_target delivers must satisfy the checker's parsing."""

    def test_payload_fields_and_stale_comparison(self):
        live = {"head": {"sha": HEAD}, "base": {"sha": "e" * 40, "ref": "main", "repo": {"full_name": "o/r"}}, "body": BODY}
        event = {"action": "synchronize", "number": 7, "repository": {"full_name": "o/r"},
                 "pull_request": {"number": 7, "head": {"sha": "f" * 40, "ref": "x", "repo": {"full_name": "fork/r"}},
                                  "base": {"ref": "main", "sha": "e" * 40}, "body": "ignored"}}
        errs = crd.evaluate(event, get=lambda url: live)
        self.assertTrue(any("stale run" in e for e in errs), errs)  # payload head differs from the live head
        event["pull_request"]["head"]["sha"] = HEAD
        errs = crd.evaluate(event, get=lambda url: live, remote="/nonexistent-remote", fetch_head=False)
        self.assertFalse(any("stale run" in e or "lacks" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
