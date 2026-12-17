#!/usr/bin/env python3
"""Tests for scripts/ai/aq-land with a local bare origin and stubbed gh, delegates, receipt tool and tier0 (no network)."""
import contextlib
import datetime
import fcntl
import io
import json
import os
import pathlib
import re
import runpy
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
TOOL = ROOT / "scripts/ai/aq-land"

STUB_DELEGATE = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys, time
lane = os.path.basename(sys.argv[0]).split("delegate-to-")[1]
S = os.environ["STUB_DIR"]
cfg = json.load(open(f"{S}/cfg.json"))
args = sys.argv[1:]
open(f"{S}/calls.log", "a").write(f"{lane} {' '.join(args)}\n")
open(f"{S}/cwd.log", "a").write(f"{lane} {os.getcwd()}\n")
if "--prompt-file" in args:
    open(f"{S}/prompt-{lane}.txt", "w").write(open(args[args.index("--prompt-file") + 1]).read())
if "--budget-check-only" in args:
    sys.exit(cfg.get(lane, {}).get("budget_rc", 0))
c = cfg.get(lane, {"mode": "ok"})
n = len([l for l in open(f"{S}/calls.log") if l.startswith(lane + " ") and "--budget" not in l])
prompt = open(args[args.index("--prompt-file") + 1]).read()
head = re.search(r"head ([0-9a-f]{40})", prompt).group(1)
rid = f"{lane}-20261106-12{n:04d}-abc{n}"
print(f"[delegate-to-{lane}] Delegating task: {rid}", flush=True)
side = c.get("side") if n == 1 else None
if side == "main_moves":
    subprocess.run(["git", "clone", "-q", f"{S}/origin.git", f"{S}/c2"], check=True)
    subprocess.run(["git", "-C", f"{S}/c2", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "--allow-empty", "-m", "m"], check=True)
    open(f"{S}/c2/other.txt", "w").write("o\n")
    subprocess.run(["git", "-C", f"{S}/c2", "add", "."], check=True)
    subprocess.run(["git", "-C", f"{S}/c2", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "-m", "main moves"], check=True)
    subprocess.run(["git", "-C", f"{S}/c2", "push", "-q", "origin", "HEAD:main"], check=True)
if side == "main_manifest":
    subprocess.run(["git", "clone", "-q", f"{S}/origin.git", f"{S}/c2"], check=True)
    open(f"{S}/c2/{c['theirs_path']}", "w").write(c["theirs_text"])
    subprocess.run(["git", "-C", f"{S}/c2", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qam", "main edits manifest"], check=True)
    subprocess.run(["git", "-C", f"{S}/c2", "push", "-q", "origin", "HEAD:main"], check=True)
if side == "local_commit":
    open("extra.txt", "w").write("x\n")
    subprocess.run(["git", "add", "extra.txt"], check=True)
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "-m", "late edit"], check=True)
mode = c["mode"]
model = args[args.index("--model") + 1] if "--model" in args else ""
if model and model in c.get("quota_models", []):
    mode = "quota"
if mode == "quota":
    print("Error: 429 RESOURCE_EXHAUSTED quota exceeded")
    sys.exit(1)
if mode == "transport":
    print("Reconnecting... 5/5\nworkspace routing discovery failed: error sending request")
    sys.exit(1)
if mode == "cap":
    print("[delegate-to-x] local headless cap reached (self-imposed)")
    sys.exit(3)
if mode == "silent":
    time.sleep(60)
if mode == "hang":
    while True:
        print("working", flush=True)
        time.sleep(0.3)
out = f"{S}/{rid}.log"
shown = head if mode != "wronghead" else "f" * 40
verdict = "PASS_WITH_FOLLOWUPS" if mode == "followups" else "REQUEST_CHANGES" if mode in ("negative", "cantrun", "finding", "prose", "bullet", "real", "mixed") else "PASS"
body = {"followups": "## Findings\n- Low scripts/foo.py:1 - comment typo\n", "cantrun": "I am unable to proceed: every command timed out. Please check the status of the environment.\n",
        "real": "The sandbox environment appears to be unresponsive, causing all command attempts to time out. As I cannot access the worktree files or the provided diff to perform the required review, I am unable to proceed with the task.\n\nPlease check the status of the environment.\n",
        "finding": "scripts/ai/aq-land:365 drops valid rejections when a command timed out.\n",
        "prose": "The lock is released twice, which corrupts state. I was also unable to access one file.\n",
        "mixed": "The lock is released twice, which corrupts state. I am unable to proceed because subsequent commands timed out.\n",
        "bullet": "- The retry loop never stops after the command timed out.\n",
        "missing_upstream_evidence": "## Upstream changes reviewed\n- package and range reviewed; looks fine.\n",
        "missing_package": "## Upstream changes reviewed\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: lock input matched the deployed closure.\n",
        "missing_old": "## Upstream changes reviewed\n- Package and range: pkg -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: git diff --no-index /tmp/closure-before /tmp/closure-after; exit 0 (no differences).\n",
        "multi_package": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0; other 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: git diff --no-index /tmp/closure-before /tmp/closure-after; exit 0 (no differences).\n",
        "negated_runtime": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: changed\n- Closure evidence: nix store diff-closures /nix/store/old /nix/store/new; differences found.\n- Deployed runtime: no deployed service was run.\n- Runtime result: passed\n",
        "no_deployed_runtime": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: changed\n- Closure evidence: nix store diff-closures /nix/store/old /nix/store/new; differences found.\n- Runtime result: passed\n",
        "placeholder_authority": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: <Nix or manifest>\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: lock input matched the deployed closure.\n",
        "negated_authority": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: not Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: lock input matched the deployed closure.\n",
        "placeholder_closure": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: <changed or unchanged>\n- Closure evidence: lock input matched the deployed closure.\n",
        "negated_closure": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: no closure evidence was collected.\n",
        "failed_active": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: changed\n- Closure evidence: nix store diff-closures /nix/store/old /nix/store/new; differences found.\n- Deployed runtime: systemctl is-active pkg.service\n- Runtime result: failed but active\n",
        "unhealthy_active": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: changed\n- Closure evidence: nix store diff-closures /nix/store/old /nix/store/new; differences found.\n- Deployed runtime: systemctl is-active pkg.service\n- Runtime result: active but unhealthy\n",
        "changed_without_operands": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: changed\n- Closure evidence: nix store diff-closures; differences found.\n- Deployed runtime: systemctl is-active pkg.service\n- Runtime result: active\n",
        "changed_exit_zero": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: changed\n- Closure evidence: nix store diff-closures /nix/store/old /nix/store/new; exit 0, differences found.\n- Deployed runtime: systemctl is-active pkg.service\n- Runtime result: active\n",
        "changed_operand_only": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: changed\n- Closure evidence: nix store diff-closures /nix/store/old-changed /nix/store/new\n- Deployed runtime: systemctl is-active pkg.service\n- Runtime result: active\n",
        "timed_out_active": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: changed\n- Closure evidence: nix store diff-closures /nix/store/old /nix/store/new; exit 0, differences found.\n- Deployed runtime: systemctl is-active pkg.service\n- Runtime result: timed out but active\n",
        "unchanged_operand_only": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: git diff --no-index /tmp/unchanged /tmp/closure-after\n",
        "changed_no_differences": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: changed\n- Closure evidence: nix store diff-closures /nix/store/old /nix/store/new; no differences found.\n- Deployed runtime: systemctl is-active pkg.service\n- Runtime result: active\n",
        "unchanged_explicitly_changed": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: git diff --no-index /tmp/closure-before /tmp/closure-after; differences found.\n",
        "arbitrary_closure": "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: lock input matched the deployed closure.\n",
        "wrong_package_range": "## Upstream changes reviewed\n- Package and range: other 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: git diff --no-index /tmp/closure-before /tmp/closure-after; exit 0 (no differences).\n"}.get(mode, "## Upstream changes reviewed\n- Package and range: pkg 1.0 -> 2.0\n- Release notes: https://example.test/pkg/releases/2.0\n- Authority: Nix\n- Input path: flake.lock\n- Closure: unchanged\n- Closure evidence: git diff --no-index /tmp/closure-before /tmp/closure-after; exit 0 (no differences).\n")
body = c.get("body", body)
trailers = f"Reviewed-head-sha: {shown}\nReview-Disposition: {verdict}\n"
open(out, "w").write(body + trailers + c.get("footer", ""))
print(f"Output file: {out}")
print(c.get("stdout_body", body) + trailers)
'''

STUB_GH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
S = os.environ["STUB_DIR"]
P = f"{S}/gh.json"
st = json.load(open(P))
a = sys.argv[1:]
def save():
    json.dump(st, open(P, "w"))
def flag(n):
    return a[a.index(n) + 1] if n in a else None
def suicide(tag):
    if st.get("kill") == tag:
        st["kill"] = ""
        save()
        os.kill(os.getppid(), 9)
        sys.exit(1)
def bump(k):
    st[k] = st.get(k, 0) + 1
    save()
    return st[k]
st.setdefault("calls", []).append(" ".join(a[:3]))
cmd = " ".join(a[:2])
fl = st.get("flaky")
is_check_poll = "statusCheckRollup" in (flag("--json") or "")
if fl and cmd == fl["cmd"] and (not fl.get("poll_only") or is_check_poll) and bump("n_flaky") <= fl["times"]:
    sys.stderr.write(fl["msg"] + "\n")
    sys.exit(1)
def move_main(msg):
    c = f"{S}/cm-{st.get('n_moves', 0)}"
    st["n_moves"] = st.get("n_moves", 0) + 1
    save()
    subprocess.run(["git", "clone", "-q", f"{S}/origin.git", c], check=True)
    open(f"{c}/moved{st['n_moves']}.txt", "w").write("m\n")
    subprocess.run(["git", "-C", c, "add", "."], check=True)
    subprocess.run(["git", "-C", c, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "-m", msg], check=True)
    subprocess.run(["git", "-C", c, "push", "-q", "origin", "HEAD:main"], check=True)
branch_head = lambda b: subprocess.run(["git", "--git-dir", f"{S}/origin.git", "rev-parse", f"refs/heads/{b}"], capture_output=True, text=True).stdout.strip()
if cmd == "pr list":
    if bump("n_list") == 2:
        suicide("after_push")
    print(json.dumps([{"number": p["number"], "state": p["state"]} for p in st["prs"] if p["branch"] == flag("--head")]))
elif cmd == "pr create":
    n = 77
    st["prs"].append({"number": n, "state": "OPEN", "branch": flag("--head"), "body": open(flag("--body-file")).read(), "draft": "--draft" in a})
    st["creates"] = st.get("creates", 0) + 1
    save()
    print(f"https://github.com/o/r/pull/{n}")
    suicide("after_create")
elif cmd == "pr view":
    pr = [p for p in st["prs"] if p["number"] == int(a[2])][0]
    if flag("--json") == "state,headRefOid" and st.get("post_merge_views"):
        view = st["post_merge_views"].pop(0)
        pr["state"] = view["state"]
        save()
        print(json.dumps({"headRefOid": branch_head(pr["branch"]), **view}))
        sys.exit(0)
    seq = st.get("rollups", [[]])
    roll = seq[0]
    if "statusCheckRollup" in flag("--json") and len(seq) > 1:
        seq.pop(0)  # only a status poll consumes the rollup sequence, never a head-only view
        save()
    if "mergeStateStatus" in flag("--json"):
        print(json.dumps({"headRefOid": branch_head(pr["branch"]), "mergeStateStatus": st.get("merge_state", "CLEAN"), "baseRefOid": branch_head("main")}), flush=True)
        if st.get("move_after_state_view") == bump("n_state"):
            move_main("main moved between the freshness check and the merge")
        sys.exit(0)
    if st.get("main_moves_at_wait") and "statusCheckRollup" in flag("--json") and bump("n_wait") == 1:
        move_main("main moved after CI")
    head_override = st.get("head_override")
    if is_check_poll:
        head_override = st.get("check_head_override") or head_override
    print(json.dumps({"headRefOid": head_override or branch_head(pr["branch"]), "state": pr["state"], "isDraft": pr.get("draft", False), "body": pr["body"], "statusCheckRollup": roll}))
elif cmd == "pr update-branch":
    bump("updates")
    pr = [p for p in st["prs"] if p["number"] == int(a[2])][0]
    c = f"{S}/c3-{st['updates']}"
    subprocess.run(["git", "clone", "-q", "-b", pr["branch"], f"{S}/origin.git", c], check=True)
    subprocess.run(["git", "-C", c, "-c", "user.name=x", "-c", "user.email=x@x", "merge", "-q", "--no-ff", "-m", "Merge main", "origin/main"], check=True)
    subprocess.run(["git", "-C", c, "push", "-q", "origin", "HEAD"], check=True)
    if st.get("after_update_rollups"):
        st["rollups"] = st.pop("after_update_rollups")
        save()
    if st.get("keep_moving"):
        move_main("main moved again")
elif cmd == "pr edit":
    [p for p in st["prs"] if p["number"] == int(a[2])][0]["body"] = open(flag("--body-file")).read()
    save()
elif cmd == "pr ready":
    pr = [p for p in st["prs"] if p["number"] == int(a[2])][0]
    assert pr["draft"]
    pr["draft"] = False
    save()
elif cmd == "pr merge":
    st["merges"] = st.get("merges", 0) + 1
    assert flag("--match-head-commit")
    if st.get("merge_error"):
        save()
        print(st["merge_error"], file=sys.stderr)
        sys.exit(1)
    [p for p in st["prs"] if p["number"] == int(a[2])][0]["state"] = "MERGED"
    save()
    suicide("after_merge")
elif cmd == "repo view":
    print(json.dumps({"nameWithOwner": "o/r"}))
elif cmd == "run view":
    seq = st.get("run_status", ["completed"])
    if st.get("run_view_fail"):
        sys.stderr.write("HTTP 502: bad gateway\n")
        sys.exit(1)
    if st.get("run_view_raw") is not None:
        print(st["run_view_raw"])
    else:
        print(json.dumps({"status": seq[0], "attempt": st.get("attempt", 1)}))
    if len(seq) > 1:
        seq.pop(0)
        save()
elif cmd == "run rerun":
    st.setdefault("rerun_calls", []).append(a[2])
    save()
    if st.get("rerun_fail") or (st.get("rerun_needs_idle") and st.get("run_status", ["completed"])[0] != "completed"):
        sys.stderr.write("HTTP 403: cannot rerun\n")
        sys.exit(1)
    st.setdefault("reruns", []).append(a[2])
    st.setdefault("rerun_unresolved", []).append(sum(st.get("annotation_error_jobs", {}).values()))  # lookups still failing when --failed fired
    st["attempt"] = st.get("attempt", 1) + 1
    st["run_status"] = ["in_progress", "completed"]  # a rerun restarts the run
    st.setdefault("rerun_args", []).append(a[3:])
    save()
elif a[0] == "api":
    endpoint = a[-1]
    if "/contents/" in endpoint:
        st.setdefault("contents_calls", []).append(endpoint)
        save()
        if st.get("contents_error"):
            sys.stderr.write(st["contents_error"] + "\n")
            sys.exit(1)
        if endpoint.endswith("?ref=main") and st.get("contents_file") is not None:
            print(st["contents_file"])
        else:
            sys.stderr.write("gh: Not Found (HTTP 404)\n")
            sys.exit(1)
    elif "required_status_checks" in endpoint:
        if st.get("classic_error"):
            sys.stderr.write(st["classic_error"] + "\n")
            sys.exit(1)
        if st.get("required") is None:
            sys.exit(1)
        print(json.dumps(st.get("classic_payload", {"contexts": st["required"], "strict": st.get("strict", False)})))
    elif "/rules/branches/main" in endpoint:
        if st.get("rules_error"):
            sys.stderr.write(st["rules_error"] + "\n")
            sys.exit(1)
        print(json.dumps(st.get("rules_pages", [[]])))
    elif endpoint.endswith("/annotations"):
        ej = st.get("annotation_error_jobs", {})
        if ej.get(endpoint.split("/")[-2], 0) > 0:
            ej[endpoint.split("/")[-2]] -= 1
            save()
            sys.stderr.write("HTTP 502: bad gateway\n")
            sys.exit(1)
        if st.get("annotation_errors", 0) > 0:
            st["annotation_errors"] -= 1
            save()
            sys.stderr.write("HTTP 502: bad gateway\n")
            sys.exit(1)
        if st.get("annotations_raw") is not None:
            print(st["annotations_raw"])
        else:
            print(json.dumps(st.get("annotations", {}).get(a[1].split("/")[-2], [])))
    else:
        print(json.dumps(st["jobs"][a[1].rsplit("/", 1)[1]]))
else:
    sys.exit(2)
'''

STUB_RECEIPT = r'''#!/usr/bin/env python3
import glob, hashlib, json, os, shutil, subprocess, sys
S = os.environ["STUB_DIR"]
a = sys.argv[1:]
open(f"{S}/receipt.log", "a").write(" ".join(a) + "\n")
def subject(head):
    base = subprocess.check_output(["git", "merge-base", "origin/main", head]).decode().strip()
    raw = subprocess.check_output(["git", "diff", "--raw", "-z", "--no-abbrev", "--no-renames", base, head])
    return base, hashlib.sha256(raw).hexdigest()
if a[0] == "mint":
    rid = a[a.index("--run-id") + 1]
    lane = rid.split("-")[0]
    if os.path.exists(f"{S}/mint_reject_lanes") and lane in json.load(open(f"{S}/mint_reject_lanes")):
        sys.stderr.write("mint FAILED: output has no substantive review (need a Findings section or no-findings statement naming a file)\n")
        sys.exit(1)
    if os.path.exists(f"{S}/mint_fail_generic"):
        sys.stderr.write("mint FAILED: cannot bind head to tree/base/repo\n")
        sys.exit(1)
    head = a[a.index("--head") + 1]
    base, digest = subject(head)
    json.dump({"run_id": rid, "reviewer_lane": "local-direct" if lane == "local" else lane,
               "reviewed_head_sha": head, "base_commit": base, "subject_diff_sha256": digest,
               "verdict": "PASS", "schema": 2},
              open(a[a.index("--out") + 1], "w"))
elif a[0] == "verify":
    head = a[a.index("--head") + 1]
    if "--json" in a:
        for path in glob.glob(f"{S}/published-*.json"):
            receipt = json.load(open(path))
            source = receipt["reviewed_head_sha"]
            if "--reviewed-head" in a and source != a[a.index("--reviewed-head") + 1]:
                continue
            if source == head or ("--allow-subject-diff-reuse" in a and receipt["subject_diff_sha256"] == subject(head)[1]):
                print(json.dumps(receipt))
                sys.exit(0)
        sys.exit(1)
    g = json.load(open(f"{S}/gh.json"))
    draft = g["prs"][0].get("draft")
    if draft:
        assert a[1:6] == ["--require-revocation-check", "--pr", "77", "--head", head]
        g.setdefault("calls", []).append("RECEIPT verify")
        if g.get("move_head_on_verify"):
            g["head_override"] = "f" * 40
        json.dump(g, open(f"{S}/gh.json", "w"))
    if os.path.exists(f"{S}/draft_verify_fail" if draft else f"{S}/verify_fail"):
        sys.stderr.write("verify FAILED: receipt REVOKED: test\\n")
        sys.exit(1)
    sys.exit(0)
else:
    if a[0] == "publish":
        g = json.load(open(f"{S}/gh.json")); g.setdefault("calls", []).append("RECEIPT publish"); json.dump(g, open(f"{S}/gh.json", "w"))
    done = f"{S}/published"
    key = os.path.basename(a[1])
    shutil.copyfile(a[1], f"{S}/published-{key}")
    seen = open(done).read().split() if os.path.exists(done) else []
    if key in seen:
        print("already published")
    else:
        open(done, "a").write(key + "\n")
        print("published")
    if json.load(open(f"{S}/gh.json")).get("kill") == "after_publish":
        g = json.load(open(f"{S}/gh.json")); g["kill"] = ""; json.dump(g, open(f"{S}/gh.json", "w"))
        os.kill(os.getppid(), 9)
'''

STUB_TIER0 = '#!/bin/sh\necho tier0 >> "$STUB_DIR/tier0.log"\n[ -e "$STUB_DIR/tier0.fail" ] && { echo "FAIL: stub gate"; echo "stub-secret-stderr" >&2; exit 1; }\nexit 0\n'

RD_OK = {"name": "review-disposition", "status": "COMPLETED", "conclusion": "SUCCESS"}
BODY = "## Details\n- scope\n\n## What\nw\n\n## How\nh\n\n## Why\ny\n"


def sh(cwd, *a):
    return subprocess.run(a, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.S = pathlib.Path(self._t.name)
        self.addCleanup(self._t.cleanup)
        self.origin, self.wd = self.S / "origin.git", self.S / "wd"
        sh(self.S, "git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.wd.mkdir()
        self.g = lambda *a: sh(self.wd, "git", *a)
        self.g("init", "-q", "-b", "main")
        for k, v in (("user.email", "t@t"), ("user.name", "t"), ("commit.gpgsign", "false")):
            self.g("config", k, v)
        self.g("remote", "add", "origin", str(self.origin))
        (self.wd / "shared.txt").write_text("base\n")
        (self.wd / "requirements.txt").write_text("pkg>=1.0\n")
        self.g("add", "."); self.g("commit", "-qm", "base"); self.g("push", "-q", "origin", "main")
        self.g("checkout", "-qb", "feat/x")
        self.change("scripts/foo.py", "print(1)\n")
        (self.S / "body.md").write_text(BODY)
        for name, src in (("delegate-to-gemini", STUB_DELEGATE), ("delegate-to-codex", STUB_DELEGATE), ("delegate-to-local", STUB_DELEGATE), ("delegate-to-claude", STUB_DELEGATE),
                          ("gh", STUB_GH), ("receipt", STUB_RECEIPT), ("tier0", STUB_TIER0)):
            (self.S / name).write_text(src)
            (self.S / name).chmod(0o755)
        self.cfg({})
        self.gh_state({})
        self.env = {**os.environ, "STUB_DIR": str(self.S), "AQ_LAND_GH": str(self.S / "gh"), "AQ_LAND_DELEGATE_DIR": str(self.S),
                    "AQ_LAND_RECEIPT_TOOL": str(self.S / "receipt"), "AQ_LAND_TIER0": str(self.S / "tier0"),
                    "AQ_LAND_STATE_DIR": str(self.S / "state"),
                    # without this record_outcome writes the stub PR to the live outcome-receipts.jsonl
                    "AQ_DELEGATION_DIR": str(self.S / "deleg"),
                    # without this collect-verified-trajectories.py invokes the real `gh pr view 77` over the network
                    "AQ_TRAJECTORY_COLLECT": "0", "AQ_LAND_VIRTUAL_CLOCK": "1", "AQ_LAND_VIRTUAL_STEP_S": "0.25",
                    "AQ_LAND_WORKTREE_DIR": str(self.S / "wts"), "AQ_LAND_POLL_S": "0.05", "AQ_LAND_STALL_S": "2",
                    "AQ_LAND_REVIEW_TIMEOUT_S": "4", "AQ_LAND_CHECKS_TIMEOUT_S": "1", "AQ_LAND_LOCK_WAIT_S": "1"}
        self.registry({lane: "2999-01-01T00:00:00Z" for lane in ("gemini", "codex", "opus", "sonnet")})
        self.env["AQ_LANE_ELIGIBILITY_REGISTRY"] = str(self.S / "lane-registry.json")
        self.env.pop("AQ_LAND_SAME_VENDOR_FALLBACK", None)
        self.env.pop("AQ_LAND_GEMINI_MODEL", None)
        self.env.pop("AQ_LAND_GEMINI_FALLBACK_MODELS", None)
        self.env.pop("AQ_LAND_MERGE_POLL_TIMEOUT_S", None)

    def registry(self, expiries):
        """Fixture lane-eligibility registry: lane -> reviewer-grant expiry (None = no reviewer grant)."""
        lanes = {lane: {"eligible": ({"reviewer": {"expires_at": exp}} if exp else {})} for lane, exp in expiries.items()}
        (self.S / "lane-registry.json").write_text(json.dumps({"lanes": lanes}))

    def tearDown_state(self):
        for n in ("calls.log", "published", "receipt.log"):
            (self.S / n).unlink(missing_ok=True)
        import shutil
        shutil.rmtree(self.S / "state", ignore_errors=True)
        shutil.rmtree(self.S / "deleg/outputs", ignore_errors=True)  # the landing-cycle journals are per-branch state too
        subprocess.run(["git", "--git-dir", str(self.origin), "update-ref", "-d", "refs/heads/feat/x"], check=True)

    def change(self, path, text, commit=True):
        p = self.wd / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        self.g("add", path)
        if commit:
            self.g("commit", "-qm", f"change {path}")

    def cfg(self, c):
        (self.S / "cfg.json").write_text(json.dumps(c))

    def gh_state(self, extra):
        st = {"prs": [], "rollups": [[{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}, RD_OK]], "required": ["test"], "jobs": {}}
        st.update(extra)
        (self.S / "gh.json").write_text(json.dumps(st))

    def ghs(self):
        return json.loads((self.S / "gh.json").read_text())

    def failure_events(self):
        journal = self.S / "deleg/outputs/aq-land/failure-events.jsonl"
        return [json.loads(line) for line in journal.read_text().splitlines()]

    def calls(self, lane):
        p = self.S / "calls.log"
        return [l for l in (p.read_text().splitlines() if p.exists() else []) if l.startswith(lane + " ") and "--budget" not in l]

    def land(self, *extra, expect=None):
        args = [sys.executable, str(TOOL), "--worktree", str(self.wd), "--title", "t", "--body-file", str(self.S / "body.md"), *extra]
        r = subprocess.run(args, capture_output=True, text=True, env=self.env, timeout=120)
        self.assertNotIn("Traceback", r.stderr)
        if expect is not None:
            self.assertEqual(r.returncode, expect, r.stdout + r.stderr)
        return r

    def stop_line(self, r):
        lines = [l for l in r.stderr.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("aq-land: STOP "), lines)
        return lines[0]

    def pr_body(self):
        return self.ghs()["prs"][0]["body"]

    def published(self):
        p = self.S / "published"
        return p.read_text().split() if p.exists() else []


class Landing(Base):
    def advance_remote(self):
        self.g("checkout", "-q", "--detach")
        self.change("scripts/remote.py", "print(2)\n")
        remote = self.g("rev-parse", "HEAD")
        self.g("push", "-q", "origin", "HEAD:refs/heads/feat/x")
        self.g("checkout", "-q", "feat/x")
        return remote

    def merge_main_on_remote(self, path, content):
        self.g("checkout", "-q", "main")
        self.change(path, content)
        self.g("push", "-q", "origin", "main")
        self.g("checkout", "-q", "--detach", "feat/x")
        self.g("merge", "-q", "--no-edit", "main")
        remote = self.g("rev-parse", "HEAD")
        self.g("push", "-q", "origin", "HEAD:refs/heads/feat/x")
        self.g("checkout", "-q", "feat/x")
        return remote

    def test_preflight_fast_forwards_to_remote_before_review(self):
        remote = self.advance_remote()
        self.land(expect=0)
        self.assertEqual(self.g("rev-parse", "HEAD"), remote)
        self.assertIn(f"Reviewed-head-sha: {remote}", self.pr_body())

    def test_preflight_ignores_deleted_remote_with_stale_tracking_ref(self):
        head = self.g("rev-parse", "HEAD")
        remote = self.advance_remote()
        self.tearDown_state()
        self.assertEqual(self.g("rev-parse", "refs/remotes/origin/feat/x"), remote)
        self.land(expect=0)
        self.assertEqual(self.g("rev-parse", "HEAD"), head)
        self.assertIn(f"Reviewed-head-sha: {head}", self.pr_body())

    def test_preflight_stops_on_dirty_worktree_before_fast_forward(self):
        head = self.g("rev-parse", "HEAD")
        self.advance_remote()
        self.change("scripts/local.py", "print(3)\n", commit=False)
        line = self.stop_line(self.land(expect=1))
        self.assertIn("STOP preflight: origin/feat/x is ahead; commit or stash tracked changes", line)
        self.assertEqual(self.g("rev-parse", "HEAD"), head)
        self.assertEqual(self.g("diff", "--cached", "--name-only"), "scripts/local.py")

    def test_preflight_stops_on_diverged_remote_before_review(self):
        remote = self.advance_remote()
        self.change("scripts/local.py", "print(3)\n")
        head = self.g("rev-parse", "HEAD")
        line = self.stop_line(self.land(expect=1))
        self.assertIn(f"STOP preflight: origin/feat/x ({remote[:9]}) has commits not in local head "
                      f"({head[:9]}); sync or rebase before landing", line)
        self.assertEqual(self.g("rev-parse", "HEAD"), head)
        self.assertEqual(self.calls("gemini"), [])
        self.assertFalse((self.S / "tier0.log").exists())

    def test_preflight_syncs_diverged_remote_main_merge_before_gating(self):
        remote = self.merge_main_on_remote("scripts/main.py", "print(2)\n")
        self.change("scripts/local.py", "print(3)\n")
        local = self.g("rev-parse", "HEAD")
        (self.S / "tier0.fail").touch()

        result = self.land(expect=1)

        self.assertIn(f"[aq-land] synced remote main-merge(s): {remote[:9]}", result.stdout)
        self.assertIn("STOP tier0:", result.stderr)
        self.assertEqual(self.g("show", "-s", "--format=%P", "HEAD"), f"{local} {remote}")
        self.assertEqual(self.failure_events()[-1]["head_sha"], self.g("rev-parse", "HEAD"))

    def test_preflight_aborts_conflicting_remote_main_merge(self):
        remote = self.merge_main_on_remote("shared.txt", "main\n")
        self.change("shared.txt", "local\n")
        head = self.g("rev-parse", "HEAD")

        line = self.stop_line(self.land(expect=1))

        self.assertIn(f"STOP preflight: origin/feat/x ({remote[:9]}) has commits not in local head", line)
        self.assertEqual(self.g("rev-parse", "HEAD"), head)
        self.assertEqual(self.g("status", "--porcelain"), "")
        self.assertEqual((self.wd / "shared.txt").read_text(), "local\n")

    def test_failure_emits_rsi_with_unrelated_lib_package_loaded(self):
        unrelated_lib = type(sys)("lib")
        unrelated_lib.__path__ = [str(self.S)]
        with unittest.mock.patch.dict(sys.modules, {"lib": unrelated_lib}), \
                unittest.mock.patch.object(sys, "path", sys.path.copy()), \
                unittest.mock.patch.dict(os.environ, {"AQ_DELEGATION_DIR": str(self.S / "deleg")}, clear=True):
            land = object.__new__(runpy.run_path(str(TOOL))["Land"])
            land.branch = "feat/x"
            land.cp = {}
            land.a = types_namespace({"author_lane": "codex"})
            land.journal_dir()
            emitter = __import__("rsi_auto_emit")
            with unittest.mock.patch.object(emitter, "emit_rsi_incident", return_value={"ok": False, "error": "test error"}) as emit, \
                    contextlib.redirect_stderr(io.StringIO()) as stderr:
                land.record_failure("tier0", "tier0_failed", detail="exit 1")

        self.assertIn("RSI report unavailable: test error", stderr.getvalue())
        emit.assert_called_once_with("scripts/ai/aq-land", "feat/x/tier0/tier0_failed", "exit 1", path="")

    def test_happy_path_no_clutter_commit(self):
        head = self.g("rev-parse", "HEAD")
        self.land(expect=0)
        self.assertEqual(self.ghs()["prs"][0]["state"], "MERGED")
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(self.g("rev-parse", "HEAD"), head)  # no receipt or other commit on the branch
        self.assertEqual(sh(self.S, "git", "--git-dir", str(self.origin), "rev-parse", "refs/heads/feat/x"), head)
        body = self.pr_body()
        self.assertIn(f"Reviewed-head-sha: {head}", body)
        self.assertIn("Reviewed-by: gemini", body)
        self.assertLess(body.index("### Review record"), body.index("## What"))
        self.assertEqual(len(self.published()), 1)
        self.assertNotIn("--no-verify", (self.S / "calls.log").read_text())
        rc = self.S / "deleg" / "outcome-receipts.jsonl"  # the outcome receipt lands in the isolated dir, never the live one
        self.assertEqual([json.loads(l)["pr"] for l in rc.read_text().splitlines()], [77])
        self.assertEqual(oct(rc.stat().st_mode & 0o777), "0o600")

    def test_changed_body_file_is_pushed_on_rerun_and_unchanged_is_not(self):
        edits = lambda: [c for c in self.ghs()["calls"] if c.startswith("pr edit")]
        self.gh_state({"required": ["never-reported"]})
        self.land(expect=1)
        publication_edits = edits()
        self.assertEqual(len(publication_edits), 1)
        without_cycles = lambda body: re.sub(r"### Landing cycles\n.*?\n\n", "", body, flags=re.S)
        published = without_cycles(self.pr_body())
        self.land(expect=1)
        self.assertEqual(len(edits()), len(publication_edits) + 1)  # the first failure joined the PR's Landing cycles view; nothing else changed
        self.assertEqual(without_cycles(self.pr_body()), published)
        self.land(expect=1)
        self.assertEqual(len(edits()), len(publication_edits) + 2)  # one more cycle row, still no change to the body file's content
        self.assertEqual(without_cycles(self.pr_body()), published)
        before = len(edits())
        (self.S / "body.md").write_text(BODY.replace("- scope", "- scope corrected"))
        self.land(expect=1)
        self.assertEqual(len(edits()), before + 1)
        self.assertIn("scope corrected", self.pr_body())

    def test_resume_after_kill_never_duplicates(self):
        for point in ("after_push", "after_create", "after_publish", "after_merge"):
            with self.subTest(point=point):
                self.tearDown_state()
                self.gh_state({"kill": point})
                first = self.land()
                self.assertEqual(first.returncode, -9, first.stderr)
                second = self.land(expect=0)
                st = self.ghs()
                self.assertEqual((st["creates"], st["merges"]), (1, 1), point)
                self.assertEqual(len(self.calls("gemini")), 1, point)  # one review across both runs
                self.assertEqual(len(self.published()), 1, point)  # one receipt, never a duplicate
                self.assertEqual(st["prs"][0]["state"], "MERGED")
                if point == "after_merge":
                    self.assertIn("already merged", second.stdout)

    def test_lock_contention_stops_with_named_reason(self):
        lock = self.S / "state"
        lock.mkdir(exist_ok=True)
        with open(lock / "lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            r = self.land(expect=1)
        self.assertIn("STOP lock", self.stop_line(r))
        self.assertEqual(self.calls("gemini"), [])


class ReviewTelemetry(unittest.TestCase):
    def setUp(self):
        self.land_class = runpy.run_path(str(TOOL))["Land"]
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.land = object.__new__(self.land_class)
        self.land.state_root = pathlib.Path(directory.name)
        self.land.cp_path = self.land.state_root / "checkpoint.json"
        self.land.branch = "feat/test"
        self.land.cp = {"review_telemetry_unbound": True, "review_telemetry_session": "session"}
        self.path = self.land.state_root / "review-telemetry.jsonl"

    def test_missing_telemetry_clears_unbound_checkpoint(self):
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.land.bind_review_telemetry(77)
        self.assertIn("WARN review telemetry is missing", stderr.getvalue())
        self.assertFalse(self.land.cp["review_telemetry_unbound"])

    def test_binding_skips_corrupt_and_blank_rows(self):
        self.path.write_text('{invalid\n\n{"session_id": "session", "pr": null}\n')
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.land.bind_review_telemetry(77)
        self.assertEqual(stderr.getvalue().count("WARN skipping invalid review telemetry"), 2)
        self.assertEqual(json.loads(self.path.read_text()), {"session_id": "session", "pr": 77})
        self.assertFalse(self.land.cp["review_telemetry_unbound"])

    def test_telemetry_write_error_warns(self):
        self.path.mkdir()
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.land.record_review_attempt("head", "digest", "codex", "PASS", "run", 1.0)
        self.assertIn("WARN unable to record review telemetry", stderr.getvalue())

    def test_fresh_review_after_failed_reuse_runs_guards(self):
        land = unittest.mock.Mock()
        land.cp = {"review": {"head": "old"}}
        land.stage_commit.return_value = True
        land.head.return_value = "new"
        land.stage_pr.return_value = 77
        land.review_valid.side_effect = lambda record, head: bool(record)
        land.main_advanced.return_value = False
        land.reuse_review.return_value = None
        land.save.side_effect = land.cp.update
        land.review.side_effect = lambda head: land.cp.update(review={"head": head})

        self.assertEqual(self.land_class.locked(land), 77)
        calls = [call for call in land.mock_calls if call[0] in {"guard_tree", "gate_committed", "review"}]
        call = unittest.mock.call
        self.assertEqual(calls, [call.guard_tree("review"), call.gate_committed(), call.review("new")])


class StaleEvidence(Base):
    def test_codex_telemetry_records_tokens_and_findings(self):
        self.cfg({"codex": {"mode": "followups", "footer": "tokens used\n1,234\n"}})
        self.land("--lanes", "codex", expect=0)
        row = json.loads((self.S / "state/review-telemetry.jsonl").read_text())
        self.assertEqual(row["reviewer_lane"], "codex")
        self.assertEqual(row["estimated_tokens"], 1234)
        self.assertEqual(row["findings_count"], {"high": 0, "medium": 0, "low": 1})

    def test_main_moves_clean_merge_keeps_review(self):
        reviewed = self.g("rev-parse", "HEAD")
        self.cfg({"gemini": {"mode": "ok", "side": "main_moves"}})
        self.land(expect=0)
        self.assertEqual(len(self.calls("gemini")), 1)  # the clean merge of main did not cost a second review
        pushed = sh(self.S, "git", "--git-dir", str(self.origin), "rev-parse", "refs/heads/feat/x")
        self.assertNotEqual(pushed, reviewed)
        self.assertIn(f"Reviewed-head-sha: {reviewed}", self.pr_body())
        self.assertIn(f"--head {reviewed}", (self.S / "receipt.log").read_text())
        rows = [json.loads(line) for line in (self.S / "state/review-telemetry.jsonl").read_text().splitlines()]
        fresh, reused = rows
        self.assertEqual([row["pr"] for row in rows], [77, 77])
        self.assertFalse(fresh["reused"])
        self.assertIsNone(fresh["estimated_tokens"])
        self.assertTrue(reused["reused"])
        self.assertTrue(reused["tokens_saved"])
        self.assertEqual(reused["reused_from_head_sha"], reviewed)
        self.assertEqual(reused["subject_diff_sha256"], fresh["subject_diff_sha256"])

    def test_push_survives_main_moving_when_branch_tracks_origin_main(self):
        """A branch made from refs/remotes/origin/main tracks it; pre-push's sync check then reads main as the upstream."""
        self.g("branch", "--set-upstream-to=origin/main")
        hook = self.wd / ".git/hooks/pre-push"
        # Models the real hook's sync check, with main advancing once right before it (after aq-land's last look).
        hook.write_text(f'''#!/usr/bin/env bash
set -e
S="{self.S}"
if [ ! -e "$S/hook-moved" ]; then
  touch "$S/hook-moved"
  git clone -q "$S/origin.git" "$S/c3"
  echo m > "$S/c3/late.txt"
  git -C "$S/c3" add .
  git -C "$S/c3" -c user.name=x -c user.email=x@x commit -q -m late
  git -C "$S/c3" push -q origin HEAD:main
fi
up="$(git rev-parse --abbrev-ref --symbolic-full-name '@{{upstream}}' 2>/dev/null || true)"
[ -n "$up" ] || exit 0
git fetch -q --no-tags "${{up%%/*}}" "${{up#*/}}"
behind="$(git rev-list --count "HEAD..$up")"
[ "$behind" -eq 0 ] || {{ echo "pre-push: behind $up by $behind" >&2; exit 1; }}
''')
        hook.chmod(0o755)
        self.land(expect=0)
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(sh(self.S, "git", "--git-dir", str(self.origin), "rev-parse", "refs/heads/feat/x"), self.g("rev-parse", "HEAD"))
        self.assertEqual(self.g("rev-parse", "--abbrev-ref", "@{upstream}"), "origin/feat/x")

    def test_head_changed_by_a_real_commit_needs_a_new_review(self):
        self.cfg({"gemini": {"mode": "ok", "side": "local_commit"}})
        self.land(expect=0)
        self.assertEqual(len(self.calls("gemini")), 2)
        head = self.g("rev-parse", "HEAD")
        self.assertIn(f"Reviewed-head-sha: {head}", self.pr_body())

    def test_review_of_another_head_is_rejected(self):
        self.cfg({"gemini": {"mode": "wronghead"}, "codex": {"budget_rc": 3}, "local": {"mode": "wronghead"}})
        r = self.land(expect=1)
        self.assertIn("covers head", self.stop_line(r))
        self.assertEqual(self.ghs()["prs"], [])

    def test_conflict_stops_and_leaves_worktree_clean(self):
        self.change("shared.txt", "branch edit\n")
        sh(self.S, "git", "clone", "-q", str(self.origin), str(self.S / "c3"))
        (self.S / "c3/shared.txt").write_text("main edit\n")
        sh(self.S / "c3", "git", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qam", "main edit")
        sh(self.S / "c3", "git", "push", "-q", "origin", "HEAD:main")
        r = self.land(expect=1)
        line = self.stop_line(r)
        self.assertIn("STOP merge: conflict", line)
        self.assertIn("shared.txt", line)
        self.assertFalse((self.wd / ".git/MERGE_HEAD").exists())
        self.assertEqual(self.calls("gemini"), [])


CI0 = {"checks": [{"id": "a", "cmd": "x"}], "test_exempt": []}
WF0 = "jobs:\n  a:\n    steps: []\n"


def jtext(d):
    return json.dumps(d, indent=2, ensure_ascii=False) + "\n"


class Manifests(Base):
    """main moves into conflict only in additive manifests: structural merge, fresh review; anything else stops."""

    def conflict(self, base, ours, theirs):
        """Each arg maps path -> text: base lands on main (and the branch), ours on the branch, theirs on main."""
        self.g("checkout", "-q", "main")
        for pth, t in base.items():
            self.change(pth, t)
        self.g("push", "-q", "origin", "main")
        self.g("checkout", "-q", "feat/x")
        self.g("merge", "-q", "--no-edit", "main")
        for pth, t in ours.items():
            self.change(pth, t)
        sh(self.S, "git", "clone", "-q", str(self.origin), str(self.S / "c3"))
        for pth, t in theirs.items():
            (self.S / "c3" / pth).parent.mkdir(parents=True, exist_ok=True)
            (self.S / "c3" / pth).write_text(t)
        if theirs:
            sh(self.S / "c3", "git", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qam", "main edits")
            sh(self.S / "c3", "git", "push", "-q", "origin", "HEAD:main")

    def clean_stop(self, r, *needles):
        line = self.stop_line(r)
        self.assertIn("STOP merge", line)
        for n in needles:
            self.assertIn(n, line)
        self.assertFalse((self.wd / ".git/MERGE_HEAD").exists())
        self.assertEqual(self.g("status", "--porcelain", "--untracked-files=no"), "")
        self.assertEqual(self.calls("gemini"), [])

    def test_two_sides_adding_entries_merge_and_keep_formatting(self):
        b = {"checks": [{"id": "a", "cmd": "x"}], "test_exempt": []}
        o = {"checks": [{"id": "a", "cmd": "x"}, {"id": "ours", "cmd": "o"}], "test_exempt": []}
        t = {"checks": [{"id": "a", "cmd": "x"}, {"id": "theirs", "cmd": "t"}], "test_exempt": [{"script": "s", "reason": "r"}]}
        wf = lambda extra: WF0 + extra
        self.conflict({"config/ci-checks.json": jtext(b), ".github/workflows/test.yml": WF0},
                      {"config/ci-checks.json": jtext(o), ".github/workflows/test.yml": wf("  ours:\n    steps: []\n")},
                      {"config/ci-checks.json": jtext(t), ".github/workflows/test.yml": wf("  theirs:\n    steps: []\n")})
        r = self.land(expect=0)
        self.assertIn("resolved additive manifest conflicts", r.stdout)
        ids = [c["id"] for c in json.loads((self.wd / "config/ci-checks.json").read_text())["checks"]]
        self.assertEqual(sorted(ids), ["a", "ours", "theirs"])
        text = (self.wd / "config/ci-checks.json").read_text()
        self.assertEqual(text, jtext(json.loads(text)))
        self.assertEqual(json.loads(text)["test_exempt"], t["test_exempt"])
        wf_text = (self.wd / ".github/workflows/test.yml").read_text()
        self.assertIn("  ours:", wf_text)
        self.assertIn("  theirs:", wf_text)
        self.assertEqual(len(self.g("rev-list", "--parents", "-n1", "HEAD").split()), 3)  # a real merge commit

    def test_resolved_merge_during_review_gets_a_fresh_review(self):
        b = {"checks": [{"id": "a", "cmd": "x"}]}
        o = {"checks": [{"id": "a", "cmd": "x"}, {"id": "ours", "cmd": "o"}]}
        t = {"checks": [{"id": "a", "cmd": "x"}, {"id": "theirs", "cmd": "t"}]}
        self.conflict({"config/ci-checks.json": jtext(b)}, {"config/ci-checks.json": jtext(o)}, {})
        self.cfg({"gemini": {"mode": "ok", "side": "main_manifest", "theirs_path": "config/ci-checks.json", "theirs_text": jtext(t)}})
        self.land(expect=0)
        self.assertEqual(len(self.calls("gemini")), 2)  # the first review does not cover the hand-resolved merge
        head = self.g("rev-parse", "HEAD")
        self.assertIn(f"Reviewed-head-sha: {head}", self.pr_body())
        ids = [c["id"] for c in json.loads((self.wd / "config/ci-checks.json").read_text())["checks"]]
        self.assertEqual(sorted(ids), ["a", "ours", "theirs"])

    def test_deletion_on_one_side_is_kept(self):
        b = {"checks": [{"id": "a", "cmd": "x"}, {"id": "b", "cmd": "y"}]}
        o = {"checks": [{"id": "a", "cmd": "x"}]}
        t = {"checks": [{"id": "a", "cmd": "x"}, {"id": "b", "cmd": "y"}, {"id": "c", "cmd": "z"}]}
        self.conflict({"config/ci-checks.json": jtext(b)}, {"config/ci-checks.json": jtext(o)}, {"config/ci-checks.json": jtext(t)})
        self.land(expect=0)
        ids = [c["id"] for c in json.loads((self.wd / "config/ci-checks.json").read_text())["checks"]]
        self.assertEqual(ids, ["a", "c"])

    def test_true_conflict_on_a_scalar_stops_and_aborts(self):
        mk = lambda v: jtext({"checks": [{"id": "a", "cmd": v}]})
        self.conflict({"config/ci-checks.json": mk("x")}, {"config/ci-checks.json": mk("y")}, {"config/ci-checks.json": mk("z")})
        self.clean_stop(self.land(expect=1), "ci-checks.json", "both sides changed")

    def test_invalid_result_stops(self):
        self.conflict({"config/ci-checks.json": jtext(CI0)}, {"config/ci-checks.json": jtext({**CI0, "n": 1})},
                      {"config/ci-checks.json": "{not json\n"})
        self.clean_stop(self.land(expect=1), "not valid JSON")

    def test_invalid_workflow_union_stops(self):
        self.conflict({".github/workflows/test.yml": "a: 1\n"}, {".github/workflows/test.yml": "a: 1\nb: [\n"},
                      {".github/workflows/test.yml": "a: 1\nc: 2\n"})
        self.clean_stop(self.land(expect=1), "not valid YAML")

    def test_non_manifest_conflict_alongside_a_manifest_stops(self):
        self.conflict({"config/ci-checks.json": jtext(CI0), "shared2.txt": "b\n"},
                      {"config/ci-checks.json": jtext({**CI0, "p": 1}), "shared2.txt": "o\n"},
                      {"config/ci-checks.json": jtext({**CI0, "q": 1}), "shared2.txt": "t\n"})
        self.clean_stop(self.land(expect=1), "shared2.txt", "outside the additive manifests")


class Lanes(Base):
    gemini_lane = json.loads((ROOT / "config/model-coordinator.json").read_text())["tiers"]["google"]["gemini_lane"]
    gemini_models = (gemini_lane["role_map"]["reviewer"], gemini_lane["fallback"], gemini_lane["baseline_fallback"])

    def gemini_model_calls(self):
        return [call.split("--model ", 1)[1].split()[0] for call in self.calls("gemini")]

    def test_stall_and_budget_fall_through_to_local_and_are_recorded(self):
        self.cfg({"codex": {"mode": "silent"}, "local": {"mode": "ok"}})
        self.land("--lanes", "codex,local", expect=0)
        body = self.pr_body()
        self.assertIn("codex: stall", body)
        self.assertIn("Reviewed-by: local-direct", body)
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"budget_rc": 3}, "local": {"mode": "ok"}})
        self.tearDown_state(); self.gh_state({})
        self.land("--lanes", "codex,local", expect=0)
        self.assertIn("codex: budget refused", self.pr_body())
        self.assertEqual(self.calls("codex"), [])  # budget refused: never dispatched
        self.assertNotIn("--force-budget", (self.S / "calls.log").read_text())

    def test_gemini_has_no_stall_limit_a_silent_review_hits_the_hard_limit(self):
        # gemini -p prints only its final answer, so silence is normal for minutes; stall must not kill it
        self.cfg({"gemini": {"mode": "silent"}, "local": {"mode": "ok"}})
        self.land("--lanes", "gemini,local", expect=0)
        body = self.pr_body()
        self.assertIn("gemini: timeout after 4s", body)
        self.assertNotIn("gemini: stall", body)

    def test_gemini_gets_an_explicit_model_default_and_override(self):
        self.land(expect=0)
        self.assertEqual(self.gemini_model_calls(), [self.gemini_models[0]])
        self.tearDown_state(); self.gh_state({})
        self.env["AQ_LAND_GEMINI_MODEL"] = "gemini-x-custom"
        self.land(expect=0)
        self.assertEqual(self.gemini_model_calls(), ["gemini-x-custom"])

    def test_gemini_quota_retries_once_on_the_fallback_model_and_records_it(self):
        primary, fallback, _ = self.gemini_models
        self.cfg({"gemini": {"mode": "ok", "quota_models": [primary]}})
        self.land(expect=0)
        self.assertEqual(self.gemini_model_calls(), [primary, fallback])
        body = self.pr_body()
        self.assertIn(f"gemini: model {primary} quota error; retried with {fallback}", body)
        self.assertIn("Reviewed-by: gemini", body)

    def test_gemini_quota_on_all_models_falls_through_to_local(self):
        primary, fallback, baseline = self.gemini_models
        self.cfg({"gemini": {"mode": "quota"}, "local": {"mode": "ok"}})
        self.land("--lanes", "gemini,local", expect=0)
        self.assertEqual(self.gemini_model_calls(), list(self.gemini_models))
        body = self.pr_body()
        self.assertIn(f"gemini: model {primary} quota error; retried with {fallback}", body)
        self.assertIn(f"gemini: model {fallback} quota error; retried with {baseline}", body)
        self.assertIn("gemini: quota error", body)
        self.assertIn("Reviewed-by: local-direct", body)

    def test_gemini_quota_walks_all_configured_pools_before_leaving_lane(self):
        primary, fallback, baseline = self.gemini_models
        self.cfg({"gemini": {"mode": "ok", "quota_models": [primary, fallback]}})
        self.land("--lanes", "gemini", expect=0)
        self.assertEqual(self.gemini_model_calls(), list(self.gemini_models))
        body = self.pr_body()
        self.assertIn(f"gemini: model {primary} quota error; retried with {fallback}", body)
        self.assertIn(f"gemini: model {fallback} quota error; retried with {baseline}", body)
        self.assertIn("Reviewed-by: gemini", body)

    def test_gemini_fallback_override_is_ordered_deduplicated_and_capped(self):
        self.env["AQ_LAND_GEMINI_MODEL"] = "gemini-custom-primary"
        self.env["AQ_LAND_GEMINI_FALLBACK_MODELS"] = (
            " gemini-custom-primary, gemini-custom-first, , gemini-custom-first, gemini-custom-second, gemini-custom-third "
        )
        self.cfg({"gemini": {"mode": "quota"}, "local": {"mode": "ok"}})
        self.land("--lanes", "gemini,local", expect=0)
        self.assertEqual(self.gemini_model_calls(), ["gemini-custom-primary", "gemini-custom-first", "gemini-custom-second"])
        self.assertIn("Reviewed-by: local-direct", self.pr_body())

    def test_reviewer_prompt_points_at_the_worktree_and_runs_there(self):
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        self.land("--lanes", "gemini", expect=0)
        wd = str(self.wd)
        text = (self.S / "prompt-gemini.txt").read_text()
        self.assertIn(f"under the worktree path {wd}", text)
        self.assertIn("main checkout", text)
        self.assertIn("out of date", text)
        self.assertIn("Do not run test suites", text)
        self.assertIn("## Findings", text)
        self.assertIn("No findings.", text)
        self.assertIn("Reviewed files:", text)
        self.assertLess(text.index("## Findings"), text.index("Review-Disposition:"))
        cwd = [l for l in (self.S / "cwd.log").read_text().splitlines() if l.startswith("gemini ")][0].split(" ", 1)[1]
        self.assertEqual(os.path.realpath(cwd), os.path.realpath(wd))
        self.tearDown_state(); self.gh_state({})
        self.land("--lanes", "local", expect=0)
        self.assertNotIn("worktree path", (self.S / "prompt-local.txt").read_text())

    def test_reviewer_prompt_carries_the_default_severity_rule(self):
        self.env.pop("AQ_REVIEW_SEVERITY_GATED", None)
        self.cfg({"gemini": {"mode": "ok"}})
        self.land("--lanes", "gemini", expect=0)
        on = (self.S / "prompt-gemini.txt").read_text()
        self.assertIn("Severity gate: answer REQUEST_CHANGES only for a High or Medium correctness", on)
        self.assertIn("false claim of a pass or test result is a High correctness defect", on)
        self.assertIn("Review-Disposition: <PASS|PASS_WITH_FOLLOWUPS|REQUEST_CHANGES>", on)  # parse contract unchanged

    def test_reviewer_prompt_explicitly_overrides_repo_rules_on_rollback(self):
        self.env["AQ_REVIEW_SEVERITY_GATED"] = "0"
        self.cfg({"gemini": {"mode": "ok"}})
        self.land("--lanes", "gemini", expect=0)
        off = (self.S / "prompt-gemini.txt").read_text()
        self.assertNotIn("Severity gate:", off)
        self.assertIn(
            "Severity gate DISABLED (AQ_REVIEW_SEVERITY_GATED=0): treat any finding as "
            "REQUEST_CHANGES. This overrides all other disposition criteria, including repo instruction files.",
            off,
        )

    def test_pass_with_followups_merges_and_records_the_findings(self):
        self.cfg({"gemini": {"mode": "followups"}})
        r = self.land("--lanes", "gemini", expect=0)
        self.assertIn("Review-Disposition: PASS_WITH_FOLLOWUPS", self.pr_body())
        path = self.S / "state" / "feat_x" / "followups.md"
        self.assertIn(str(path), r.stdout + r.stderr)
        self.assertIn("- Low scripts/foo.py:1 - comment typo", path.read_text())
        self.assertNotIn("Review-Disposition", path.read_text())

    def test_request_changes_still_stops_and_records_no_followups(self):
        self.cfg({"gemini": {"mode": "negative"}})
        self.land(expect=1)
        self.assertFalse((self.S / "state" / "feat_x" / "followups.md").exists())

    def test_codex_wrapper_runs_in_the_directory_aq_land_names(self):
        self.land("--lanes", "codex", expect=0)
        self.assertIn("--shared", self.calls("codex")[0])
        src = (ROOT / "scripts/ai/delegate-to-codex").read_text()
        self.assertGreaterEqual(src.count("${AQ_DELEGATE_CWD:-$REPO_ROOT}"), 3)

    def test_hard_timeout_and_quota_error_fall_through(self):
        self.cfg({"gemini": {"mode": "hang"}, "codex": {"mode": "quota"}, "local": {"mode": "ok"}})
        self.land(expect=0)
        body = self.pr_body()
        self.assertIn("gemini: timeout after 4s", body)
        self.assertIn("codex: quota error", body)

    def test_transport_failure_is_retried_once_and_not_called_quota(self):
        self.cfg({"gemini": {"mode": "transport"}, "local": {"mode": "ok"}})
        self.env["AQ_LAND_TRANSPORT_WAIT_S"] = "0"
        self.land(expect=0)
        body = self.pr_body()
        self.assertIn("gemini: transport error", body)
        self.assertNotIn("gemini: quota error", body)
        self.assertEqual(len(self.calls("gemini")), 2)

    def test_local_cap_is_labelled_and_not_retried(self):
        self.cfg({"gemini": {"mode": "cap"}, "local": {"mode": "ok"}})
        self.land(expect=0)
        self.assertIn("gemini: local cap", self.pr_body())
        self.assertEqual(len(self.calls("gemini")), 1)

    def test_no_eligible_lane_stops_and_releases_the_lock(self):
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "local": {"mode": "quota"}})
        r = self.land(expect=1)
        self.assertIn("STOP review: no eligible independent lane", self.stop_line(r))
        with open(self.S / "state/lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)  # raises if still held
        self.assertEqual(self.ghs()["prs"], [])
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"]), ("review", "review_exhausted"))
        self.assertIn("gemini: quota error", event["detail"])
        self.assertIn("codex: budget refused (exit 3)", event["detail"])
        self.assertIn("local: quota error", event["detail"])

    def test_never_the_authors_lane(self):
        r = self.land("--author-lane", "gemini", "--lanes", "gemini", expect=1)
        self.assertIn("author's lane", self.stop_line(r))
        self.assertEqual(self.calls("gemini"), [])

    def test_negative_review_stops_without_falling_back(self):
        self.cfg({"gemini": {"mode": "negative"}})
        r = self.land(expect=1)
        self.assertIn("returned REQUEST_CHANGES", self.stop_line(r))
        self.assertEqual(self.calls("codex") + self.calls("local"), [])
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"]), ("review", "review_negative"))
        self.assertEqual((event["lane"], event["run_id"], event["detail"]), ("gemini", "gemini-20261106-120001-abc1", "REQUEST_CHANGES"))

    def test_could_not_run_request_changes_stops_with_a_rerun_hint_never_falls_through(self):
        self.cfg({"gemini": {"mode": "real"}, "codex": {"mode": "ok"}, "local": {"mode": "ok"}})
        r = self.land("--lanes", "gemini,codex,local", expect=1)
        line = self.stop_line(r)
        self.assertIn("returned REQUEST_CHANGES but its reply says it could not run", line)
        self.assertIn("re-run with --lanes codex,local", line)
        self.assertEqual(self.calls("codex") + self.calls("local"), [])
        self.assertEqual(self.ghs()["prs"], [])
        self.assertIn("could not run", json.loads((next((self.S / "state").glob("*/checkpoint.json"))).read_text())["review_suspect"])

    def test_could_not_run_on_the_only_lane_says_no_other_lane_is_left(self):
        self.cfg({"gemini": {"mode": "real"}})
        r = self.land("--lanes", "gemini", expect=1)
        self.assertIn("no other eligible lane is left", self.stop_line(r))

    def test_mixed_finding_and_could_not_run_reply_stops_plain(self):
        self.cfg({"gemini": {"mode": "mixed"}, "local": {"mode": "ok"}})
        r = self.land("--lanes", "gemini,local", expect=1)
        line = self.stop_line(r)
        self.assertIn("returned REQUEST_CHANGES; fix the findings", line)
        self.assertNotIn("re-run with", line)
        self.assertEqual(self.calls("local"), [])

    def test_request_changes_with_findings_stop_plain(self):
        for mode in ("finding", "prose", "bullet"):
            self.tearDown_state(); self.gh_state({})
            self.cfg({"gemini": {"mode": mode}, "local": {"mode": "ok"}})
            r = self.land("--lanes", "gemini,local", expect=1)
            self.assertIn("returned REQUEST_CHANGES; fix the findings", self.stop_line(r), mode)
            self.assertEqual(self.calls("local"), [], mode)

    def test_trust_critical_change_never_goes_to_local_alone(self):
        self.change("scripts/governance/new-gate.sh", "#!/bin/sh\n")
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "local": {"mode": "ok"}})
        r = self.land(expect=1)
        line = self.stop_line(r)
        self.assertIn("needs codex or gemini", line)
        self.assertEqual(self.calls("local"), [])

    def test_local_has_a_small_diff_limit(self):
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "local": {"mode": "ok"}})
        self.env["AQ_LAND_LOCAL_MAX_DIFF"] = "10"
        r = self.land(expect=1)
        self.assertIn("over the small-diff limit", self.stop_line(r))
        self.assertEqual(self.calls("local"), [])


class RegistryLanes(Base):
    """Claude review lanes (opus, sonnet) gated by the lane-eligibility registry and by author independence."""

    LIVE = "2999-01-01T00:00:00Z"

    def down(self, *lanes):
        self.cfg({lane: ({"budget_rc": 3} if lane == "codex" else {"mode": "quota"}) for lane in lanes})

    def claude_calls(self):
        return self.calls("claude")

    def cp(self):
        return json.loads(next((self.S / "state").glob("*/checkpoint.json")).read_text())

    def test_generic_claude_author_excludes_every_anthropic_lane(self):
        self.down("gemini", "codex")
        self.land("--lanes", "gemini,codex,opus,sonnet", expect=1)
        self.assertEqual(self.claude_calls(), [])
        detail = self.failure_events()[-1]["detail"]
        self.assertIn("opus: author's lane", detail)
        self.assertIn("sonnet: author's lane", detail)

    def test_specific_author_model_falls_back_to_the_other_claude_lane_and_flags_it(self):
        self.down("gemini", "codex")
        self.land("--author-lane", "sonnet", expect=0)
        calls = self.claude_calls()
        self.assertEqual(len(calls), 1)
        self.assertIn("--model-tier flagship_fallback", calls[0])  # opus, never the author's own sonnet
        body = self.pr_body()
        self.assertIn("same_vendor_fallback: true", body)
        self.assertIn("Reviewer-model: opus", body)
        self.assertIn("Reviewed-by: claude", body)
        rec = self.cp()["review"]
        self.assertEqual((rec["same_vendor_fallback"], rec["reviewer_model"]), (True, "opus"))

    def test_other_vendor_lane_is_tried_before_same_vendor(self):
        self.down("gemini")
        self.land("--author-lane", "sonnet", expect=0)
        self.assertEqual(self.claude_calls(), [])
        self.assertNotIn("same_vendor_fallback", self.pr_body())

    def test_same_vendor_fallback_switch_off_leaves_no_lane(self):
        self.down("gemini", "codex")
        self.env["AQ_LAND_SAME_VENDOR_FALLBACK"] = "0"
        self.land("--author-lane", "sonnet", "--lanes", "gemini,codex,opus,sonnet", expect=1)
        self.assertEqual(self.claude_calls(), [])
        self.assertIn("same-vendor fallback disabled", self.failure_events()[-1]["detail"])

    def test_claude_lane_is_other_vendor_for_a_non_anthropic_author(self):
        self.down("gemini", "codex")
        self.land("--author-lane", "codex", "--lanes", "gemini,opus", expect=0)
        self.assertEqual(len(self.claude_calls()), 1)
        self.assertNotIn("same_vendor_fallback", self.pr_body())

    def test_expired_or_missing_registry_grant_skips_the_lane_with_a_reason(self):
        self.down("gemini", "codex")
        for opus, sonnet, want in (("2020-01-01T00:00:00Z", self.LIVE, "opus: no live registry grant for reviewer (expired)"),
                                   (self.LIVE, None, "sonnet: no live registry grant for reviewer (not-listed)")):
            self.tearDown_state(); self.gh_state({})
            (self.S / "calls.log").unlink(missing_ok=True)
            self.registry({"gemini": self.LIVE, "codex": self.LIVE, "opus": opus, "sonnet": sonnet})
            self.land("--author-lane", "haiku", "--lanes", "gemini,codex,opus,sonnet", expect=0)
            self.assertIn(want, self.pr_body())
            self.assertEqual(len(self.claude_calls()), 1)  # only the lane that still has a grant ran

    def test_expired_codex_grant_skips_codex(self):
        self.registry({"gemini": self.LIVE, "codex": "2020-01-01T00:00:00Z"})
        self.down("gemini")
        self.land("--lanes", "gemini,codex,local", expect=0)
        self.assertEqual(self.calls("codex"), [])
        self.assertIn("codex: no live registry grant", self.pr_body())

    def test_unreadable_registry_keeps_only_the_original_three_lanes(self):
        self.down("gemini", "codex")
        self.env["AQ_LANE_ELIGIBILITY_REGISTRY"] = str(self.S / "missing.json")
        self.land("--author-lane", "haiku", "--lanes", "gemini,codex,opus,sonnet,local", expect=0)
        self.assertEqual(self.claude_calls(), [])
        self.assertIn("opus: lane-eligibility registry unreadable", self.pr_body())
        self.assertEqual(len(self.calls("local")), 1)  # the original three-lane behaviour is untouched

    def test_trust_critical_change_still_excludes_local_with_claude_lanes_present(self):
        self.change("scripts/governance/new-gate.sh", "#!/bin/sh\n")
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "claude": {"mode": "quota"}, "local": {"mode": "ok"}})
        self.land("--author-lane", "haiku", expect=1)
        self.assertIn("needs codex or gemini", self.failure_events()[-1]["detail"])
        self.assertEqual(self.calls("local"), [])
        self.assertEqual(len(self.claude_calls()), 2)  # opus and sonnet were tried, both unavailable

    def test_claude_budget_refusal_falls_through(self):
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "claude": {"budget_rc": 3}, "local": {"mode": "ok"}})
        self.land("--author-lane", "haiku", expect=0)
        self.assertIn("opus: budget refused (exit 3)", self.pr_body())
        self.assertEqual(len(self.calls("local")), 1)


class DepFastLane(Base):
    UPSTREAM_HEADING = "## Upstream changes reviewed\n"
    UPSTREAM_FIELDS = (
        "- Package and range: pkg 1.0 -> 2.0\n"
        "- Release notes: https://example.test/pkg/releases/2.0\n"
        "- Authority: Nix\n"
        "- Input path: flake.lock\n"
    )
    UNCHANGED_EVIDENCE = (
        "- Closure evidence: git diff --no-index /tmp/closure-before /tmp/closure-after; exit 0 (no differences).\n"
    )

    def dep_branch(self, path="requirements.txt"):
        self.g("reset", "-q", "--hard", "origin/main")
        self.change(path, "pkg>=2.0\n")

    def cp(self):
        return json.loads(next((self.S / "state").glob("*/checkpoint.json")).read_text())

    def assert_upstream_review(self, body, *, accepted, **delegate_options):
        self.tearDown_state()
        self.gh_state({})
        self.cfg({"gemini": {"mode": "ok", "body": body, **delegate_options}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(self.cp()["fast_lane"], "dependency-bump")
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(len(self.calls("codex")), 0 if accepted else 1)

    def test_duplicated_reply_keeps_preamble_out_of_upstream_evidence(self):
        self.dep_branch()
        preamble = "Authority: Nix\n" + self.UNCHANGED_EVIDENCE.removeprefix("- ")
        incomplete = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
        self.assert_upstream_review(preamble + incomplete + self.UNCHANGED_EVIDENCE, accepted=True)
        self.assert_upstream_review(preamble + incomplete, accepted=False)

    def test_closure_comparison_rejects_flag_operands(self):
        self.dep_branch()
        for comparison in (
            "diff -u /tmp/only-one",
            "diff -u -r /tmp/only-one",
            "git diff --stat --cached HEAD",
            "nix store diff-closures --help /nix/store/a",
            "nix-store --diff-closures -v /nix/store/a",
        ):
            with self.subTest(comparison=comparison):
                body = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
                self.assert_upstream_review(body + f"- Closure evidence: {comparison}; no differences.\n", accepted=False)

    def test_closure_comparison_accepts_two_operands(self):
        self.dep_branch()
        for comparison in (
            "diff -u /tmp/a /tmp/b",
            "git diff --stat main HEAD",
            "nix store diff-closures /nix/store/a /nix/store/b",
        ):
            with self.subTest(comparison=comparison):
                body = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
                self.assert_upstream_review(body + f"- Closure evidence: {comparison}; no differences.\n", accepted=True)

    def test_output_file_supplies_evidence_when_stdout_differs(self):
        self.dep_branch()
        complete = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n" + self.UNCHANGED_EVIDENCE
        self.assert_upstream_review("Summary only.\n", accepted=False, stdout_body=complete)

    def test_last_upstream_section_includes_subheadings(self):
        self.dep_branch()
        incomplete = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
        complete = (
            self.UPSTREAM_HEADING + "### pkg 1.0 -> 2.0\n" + self.UPSTREAM_FIELDS
            + "- Closure: unchanged\n" + self.UNCHANGED_EVIDENCE
        )
        self.assert_upstream_review(complete, accepted=True)
        self.assert_upstream_review(incomplete + complete, accepted=True)
        self.assert_upstream_review(complete + incomplete, accepted=False)

    def test_upstream_evidence_stops_at_heading_trailer_or_wrapper(self):
        self.dep_branch()
        incomplete = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
        for boundary in ("## Findings", "Reviewed-by: Gemini", "[delegate-to-gemini] done", "Output file: review.log"):
            with self.subTest(boundary=boundary):
                self.assert_upstream_review(incomplete + boundary + "\n" + self.UNCHANGED_EVIDENCE, accepted=False)

    def test_deployed_runtime_distinguishes_flags_and_names_from_negation(self):
        self.dep_branch()
        changed = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + (
            "- Closure: changed\n"
            "- Closure evidence: nix store diff-closures /nix/store/old /nix/store/new; differences found.\n"
        )
        for runtime, accepted in (
            ("systemctl --no-pager is-active ai-hybrid-coordinator.service", True),
            ("nix build --no-write-lock-file .#runtime", True),
            ("systemctl --no-legend is-active ai-no-cache-not-ready.service", True),
            ("no deployed service was run", False),
            ("systemctl is-active pkg.service (no check performed)", False),
            ("not run", False),
        ):
            with self.subTest(runtime=runtime):
                self.assert_upstream_review(
                    changed + f"- Deployed runtime: {runtime}\n- Runtime result: passed\n",
                    accepted=accepted,
                )

    def test_empty_dependency_lanes_uses_default_remote_order(self):
        self.dep_branch()
        self.env["AQ_LAND_DEP_LANES"] = ""
        self.cfg({"gemini": {"mode": "cap"}, "codex": {"mode": "ok"}, "local": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(self.cp()["fast_lane"], "dependency-bump")
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(len(self.calls("codex")), 1)
        self.assertEqual(self.calls("local"), [])

    def test_dependency_lane_exhaustion_stops_without_local(self):
        self.dep_branch()
        self.env["AQ_LAND_DEP_LANES"] = ""
        self.cfg({"gemini": {"mode": "cap"}, "codex": {"mode": "cap"}, "local": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", expect=1)
        self.assertIn("STOP review: no eligible independent lane", self.stop_line(r))
        self.assertEqual(self.cp()["fast_lane"], "dependency-bump")
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(len(self.calls("codex")), 1)
        self.assertEqual(self.calls("local"), [])

    def test_dependabot_manifest_only_uses_fast_lane(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "Dependabot", expect=0)
        self.assertIn("fast-lane: dependency-bump (pkg 1.0 -> 2.0)", r.stdout)
        self.assertEqual(self.cp()["fast_lane"], "dependency-bump")
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(self.calls("local"), [])
        self.assertIn("Upstream changes reviewed", (self.S / "prompt-gemini.txt").read_text())

    def test_fast_lane_malformed_pass_tries_next_lane(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "missing_upstream_evidence"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(self.cp().get("rc_rounds", 0), 0)
        self.assertEqual(len(self.calls("codex")), 1)
        self.assertTrue(any(note.startswith("gemini: malformed PASS") for note in self.cp()["review"]["notes"]))

    def test_fast_lane_malformed_dependency_evidence_tries_next_lane(self):
        for mode in ("missing_package", "negated_runtime", "no_deployed_runtime", "placeholder_authority",
                     "negated_authority", "placeholder_closure", "negated_closure", "missing_old",
                     "multi_package", "failed_active", "unhealthy_active", "changed_without_operands",
                     "changed_no_differences", "unchanged_explicitly_changed", "arbitrary_closure",
                     "changed_operand_only", "unchanged_operand_only", "timed_out_active"):
            with self.subTest(mode=mode):
                self.tearDown_state(); self.gh_state({})
                self.dep_branch()
                self.cfg({"gemini": {"mode": mode}, "codex": {"mode": "ok"}})
                self.land("--author-lane", "dependabot", expect=0)
                self.assertEqual(len(self.calls("codex")), 1)

    def test_multi_package_diff_uses_normal_review_path(self):
        self.dep_branch()
        self.change("requirements.txt", "pkg>=2.0\nother>=2.0\n")
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", expect=0)
        self.assertIn("fast-lane: ambiguous or unsupported dependency diff, normal review path", r.stdout)
        self.assertEqual(self.cp().get("fast_lane", ""), "")
        self.assertNotIn("Upstream changes reviewed", (self.S / "prompt-gemini.txt").read_text())

    def test_header_like_lines_in_hunk_use_normal_review_path(self):
        self.g("checkout", "-q", "main")
        self.change("requirements.txt", "pkg>=1.0\n-- extra\n")
        self.g("push", "-q", "origin", "main")
        self.g("checkout", "-q", "feat/x")
        for updated in ("pkg>=2.0\n", "pkg>=2.0\n++ extra\n-- extra\n"):
            with self.subTest(requirements=updated):
                self.tearDown_state()
                self.gh_state({})
                self.g("reset", "-q", "--hard", "origin/main")
                self.change("requirements.txt", updated)
                self.cfg({"gemini": {"mode": "ok"}})
                r = self.land("--author-lane", "dependabot", expect=0)
                self.assertIn("fast-lane: ambiguous or unsupported dependency diff, normal review path", r.stdout)
                self.assertEqual(self.cp()["fast_lane"], "")

    def test_evidence_package_and_range_must_match_actual_diff(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "wrong_package_range"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(len(self.calls("codex")), 1)

    def test_criteria_file_help_is_additive(self):
        r = subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("added to dependency-bump criteria", r.stdout)

    def test_fast_lane_accepts_explicit_unchanged_closure_evidence(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(self.calls("codex"), [])

    def test_fast_lane_accepts_changed_closure_reported_with_successful_comparison(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "changed_exit_zero"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(self.calls("codex"), [])

    def test_unsupported_version_constraint_uses_normal_review_path(self):
        for requirement in ("pkg==2.0", "pkg>=2.0,<3"):
            with self.subTest(requirement=requirement):
                self.tearDown_state()
                self.gh_state({})
                self.dep_branch()
                self.change("requirements.txt", requirement + "\n")
                self.cfg({"gemini": {"mode": "ok"}})
                self.land("--author-lane", "dependabot", expect=0)
                self.assertEqual(self.cp()["fast_lane"], "")

    def test_non_manifest_file_means_normal_path(self):
        self.dep_branch()
        self.change("scripts/foo2.py", "print(2)\n")
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", expect=0)
        self.assertNotIn("fast-lane", r.stdout)
        self.assertEqual(self.cp().get("fast_lane", ""), "")
        self.assertNotIn("Upstream changes reviewed", (self.S / "prompt-gemini.txt").read_text())

    def test_default_criteria_reach_every_reviewer_prompt(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "claude", expect=0)
        text = (self.S / "prompt-gemini.txt").read_text()
        self.assertIn("Fails-without-the-fix", text)
        self.assertIn("Claims cite measurements", text)
        self.assertNotIn("Upstream changes reviewed", text)

    def test_missing_default_criteria_file_warns_and_falls_back(self):
        # a copy of the tool in a tree without config/review-criteria/default.md (ROOT is derived from the tool's location)
        tree = self.S / "tool-tree"
        (tree / "scripts" / "ai").mkdir(parents=True)
        (tree / "scripts" / "ai" / "lib").symlink_to(ROOT / "scripts/ai/lib")
        (tree / "scripts" / "governance").symlink_to(ROOT / "scripts/governance")
        (tree / "scripts" / "ai" / "aq-slice-claim").symlink_to(ROOT / "scripts/ai/aq-slice-claim")
        copy = tree / "scripts" / "ai" / "aq-land"
        copy.write_text(TOOL.read_text())
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        with unittest.mock.patch.object(sys.modules[__name__], "TOOL", copy):
            r = self.land("--author-lane", "claude", expect=0)
        self.assertIn("WARN default review criteria unreadable", r.stdout)
        text = (self.S / "prompt-gemini.txt").read_text()
        self.assertIn("Check correctness, tests, and security of the change.", text)
        self.assertNotIn("Fails-without-the-fix", text)

    def test_non_dependabot_author_is_not_fast_laned(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "claude", expect=0)
        self.assertNotIn("fast-lane", r.stdout)
        self.assertEqual(self.cp().get("fast_lane", ""), "")

    def test_explicit_lanes_win_and_custom_criteria_retains_dependency_baseline(self):
        self.dep_branch()
        crit = self.S / "crit.md"
        crit.write_text("MY CRITERIA\n")
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}, "local": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", "--lanes", "local", "--criteria-file", str(crit), expect=0)
        self.assertIn("fast-lane: dependency-bump", r.stdout)
        self.assertEqual(self.calls("gemini"), [])
        self.assertEqual(len(self.calls("local")), 1)
        text = (self.S / "prompt-local.txt").read_text()
        self.assertIn("MY CRITERIA", text)
        self.assertIn("Upstream changes reviewed", text)

    def test_staged_non_manifest_change_committed_before_review_means_normal_path(self):
        self.dep_branch()
        self.change("scripts/foo3.py", "print(3)\n", commit=False)
        msg = self.S / "msg.txt"
        msg.write_text("feat: x\n")
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", "--commit-msg-file", str(msg), expect=0)
        self.assertNotIn("fast-lane: dependency-bump", r.stdout)
        self.assertEqual(self.cp()["fast_lane"], "")
        self.assertNotIn("Upstream changes reviewed", (self.S / "prompt-gemini.txt").read_text())

    def test_malformed_policy_globs_use_the_normal_path(self):
        for bad in (None, "*", ["*"], [""]):
            with self.subTest(globs=bad):
                self.tearDown_state(); self.gh_state({})
                pol = self.S / "policy.json"
                pol.write_text(json.dumps({"dependabot_manifest_exemption": {"author": "dependabot[bot]", "manifest_globs": bad}}))
                self.env["AQ_LAND_POLICY_FILE"] = str(pol)
                self.dep_branch()
                self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
                r = self.land("--author-lane", "dependabot", expect=0)
                self.assertIn("fast-lane: policy invalid, normal review path", r.stdout)
                self.assertEqual(self.cp()["fast_lane"], "")


class Preflight(Base):
    def test_docs_only_change_is_refused_unless_allowed(self):
        self.g("reset", "-q", "--hard", "origin/main")
        self.change("docs/a.md", "x\n")
        self.change(".agent/notes.txt", "x\n")
        r = self.land(expect=1)
        self.assertIn("documentation-only", self.stop_line(r))
        self.assertEqual(self.calls("gemini"), [])
        r = self.land("--allow-docs-only", "--retry-reason", "docs-only override flag now passed", expect=0)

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
        (self.wd / ".agents/tool").chmod(0o755)  # the work tree must agree with the index, or the dirty-tree guard rightly refuses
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
        self.land("--commit-msg-file", str(msg), expect=0)  # staged input: the commit makes a new head, so no reason is needed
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
        self.land("--retry-reason", "stub gate marker removed", expect=0)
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


class OwnedPaths(Base):
    def owned(self, *globs):
        p = self.S / "owned.txt"
        p.write_text("# slice scope\n" + "\n".join(globs) + "\n")
        return str(p)

    def refusals(self):
        p = self.S / "state" / "owned-path-refusals.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def test_in_scope_change_passes_and_is_recorded_as_declared(self):
        self.land("--owned", self.owned("scripts/*.py"), expect=0)
        self.assertEqual(self.refusals(), [])

    def test_out_of_scope_stops_before_any_review_and_lists_files(self):
        self.change("config/other.json", "{}\n")
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        line = self.stop_line(r)
        self.assertIn("outside the slice's owned paths", line)
        self.assertIn("config/other.json", line)
        self.assertNotIn("scripts/foo.py", line)
        self.assertEqual(self.calls("gemini"), [])
        rows = self.refusals()
        self.assertEqual([(x["branch"], x["files"]) for x in rows], [("feat/x", ["config/other.json"])])

    def test_declaration_file_in_the_branch_and_evidence_are_always_allowed(self):
        self.change(".agents/delegation/owned/feat_x.txt", "scripts/*.py\n")
        self.change("docs/harness-first/evidence/2026-11-18-x.md", "e\n")
        self.land(expect=0)

    def test_undeclared_warns_and_does_not_block(self):
        r = self.land(expect=0)
        self.assertIn("WARN no owned-path declaration", r.stdout + r.stderr)
        cp = json.loads(next((self.S / "state").glob("*/checkpoint.json")).read_text())
        self.assertEqual(cp["owned_paths"], "undeclared")

    def test_missing_owned_file_stops(self):
        r = self.land("--owned", str(self.S / "nope.txt"), expect=1)
        self.assertIn("--owned file not found", self.stop_line(r))

    def test_committed_rename_from_an_unowned_path_stops(self):
        self.g("checkout", "-q", "main")
        self.change("config/example.json", "{\"a\": 1, \"b\": 2, \"c\": 3}\n")
        self.g("push", "-q", "origin", "main")
        self.g("checkout", "-q", "feat/x")
        self.g("merge", "-q", "--no-edit", "main")
        self.g("mv", "config/example.json", "scripts/example.json")
        self.g("commit", "-qm", "move")
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        self.assertIn("config/example.json", self.stop_line(r))

    def test_staged_rename_from_an_unowned_path_stops(self):
        self.g("checkout", "-q", "main")
        self.change("config/example.json", "{\"a\": 1, \"b\": 2, \"c\": 3}\n")
        self.g("push", "-q", "origin", "main")
        self.g("checkout", "-q", "feat/x")
        self.g("merge", "-q", "--no-edit", "main")
        self.g("mv", "config/example.json", "scripts/example.json")
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        self.assertIn("config/example.json", self.stop_line(r))

    def test_relative_owned_path_resolves_against_the_callers_cwd(self):
        self.owned("scripts/*.py")
        args = [sys.executable, str(TOOL), "--worktree", str(self.wd), "--title", "t", "--body-file", str(self.S / "body.md"),
                "--owned", "owned.txt"]
        r = subprocess.run(args, capture_output=True, text=True, env=self.env, cwd=self.S, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_commit_added_during_review_outside_the_scope_stops_before_a_second_review_and_push(self):
        self.cfg({"gemini": {"mode": "ok", "side": "local_commit"}})  # adds extra.txt after the first review
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        self.assertIn("extra.txt", self.stop_line(r))
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(self.published(), [])
        self.assertEqual(self.refusals()[-1]["files"], ["extra.txt"])

    def test_non_ascii_and_tab_filenames_match_their_real_paths(self):
        names = ["café ü.py", "a\tb.py"]
        for n in names:
            self.change("scripts/" + n, "x\n")
        self.land("--owned", self.owned("scripts/"), expect=0)
        self.tearDown_state()
        for n in names:
            self.change("config/" + n, "x\n")
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        line = self.stop_line(r)
        self.assertIn("config/café ü.py", line)
        self.assertIn("config/a\tb.py", line)

    def test_merging_main_into_the_branch_does_not_count_mains_files(self):
        c2 = self.S / "c2"
        sh(self.S, "git", "clone", "-q", str(self.origin), str(c2))
        (c2 / "other.txt").write_text("o\n")
        sh(c2, "git", "add", ".")
        sh(c2, "git", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "main moves")
        sh(c2, "git", "push", "-q", "origin", "HEAD:main")
        self.g("fetch", "-q", "origin")
        self.g("merge", "-q", "--no-edit", "origin/main")
        self.land("--owned", self.owned("scripts/*.py"), expect=0)


class Checks(Base):
    def run_checks(self, rollups, required=("test",), jobs=None, expect=0, review=True, **extra):
        if review:
            rollups = [r if any(c.get("name") == "review-disposition" for c in r) or not r else r + [RD_OK] for r in rollups]
        self.gh_state({"rollups": rollups, "required": list(required) if required is not None else None, "jobs": jobs or {}, **extra})
        return self.land(expect=expect)

    def test_transient_network_error_is_retried_within_the_deadline(self):
        self.env["AQ_LAND_RETRY_S"] = "0.05"
        r = self.run_checks([[{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}]],
                            flaky={"cmd": "pr view", "poll_only": True, "times": 3, "msg": "error connecting to api.github.com\nCheck your internet connection"})
        self.assertEqual(self.ghs()["merges"], 1)
        self.assertEqual(r.stdout.count("transient gh error"), 1)  # one line for the whole outage

    def test_transient_graphql_query_error_is_retried(self):
        self.env["AQ_LAND_RETRY_S"] = "0.05"
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        r = self.run_checks([[ok]], flaky={"cmd": "pr view", "times": 2,
                                         "msg": "GraphQL: Something went wrong while executing your query"})
        self.assertEqual(r.stdout.count("transient gh error"), 1)
        self.assertEqual(self.ghs()["merges"], 1)

    def test_persistent_network_failure_stops_at_the_deadline(self):
        self.env.update({"AQ_LAND_RETRY_S": "0.05", "AQ_LAND_CHECKS_TIMEOUT_S": "1"})
        r = self.run_checks([[]], flaky={"cmd": "pr view", "poll_only": True, "times": 100000, "msg": "error connecting to api.github.com"}, expect=1)
        self.assertIn("still failing", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_real_clock_deadline_still_times_out(self):
        # production path: no virtual clock, so the deadline is wall time and nap() really sleeps
        self.env.pop("AQ_LAND_VIRTUAL_CLOCK")
        self.env.pop("AQ_LAND_VIRTUAL_STEP_S")
        self.env.update({"AQ_LAND_CHECKS_TIMEOUT_S": "1", "AQ_LAND_POLL_S": "0.2"})
        t0 = time.monotonic()
        r = self.run_checks([[]], required=("review-disposition",), review=False, expect=1)
        self.assertIn("timed out waiting for: review-disposition", self.stop_line(r))
        self.assertGreaterEqual(time.monotonic() - t0, 1.0)
        self.assertNotIn("merges", self.ghs())

    def test_virtual_clock_always_advances_even_with_a_zero_poll(self):
        self.env.update({"AQ_LAND_VIRTUAL_STEP_S": "0", "AQ_LAND_POLL_S": "0", "AQ_LAND_CHECKS_TIMEOUT_S": "1"})
        r = self.run_checks([[]], required=("review-disposition",), review=False, expect=1)
        self.assertIn("timed out waiting for", self.stop_line(r))

    def test_non_transient_gh_error_stops_at_once(self):
        r = self.run_checks([[]], flaky={"cmd": "pr view", "poll_only": True, "times": 100000, "msg": "HTTP 404: Not Found"}, expect=1)
        self.assertIn("STOP gh: gh pr view failed: HTTP 404", self.stop_line(r))
        self.assertEqual(self.ghs()["n_flaky"], 1)

    def test_empty_rollup_without_review_disposition_never_merges(self):
        r = self.run_checks([[]], required=("review-disposition",), review=False, expect=1)
        self.assertIn("timed out waiting for: review-disposition", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_other_checks_green_without_review_disposition_never_merges(self):
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        r = self.run_checks([[ok]], required=("review-disposition",), review=False, expect=1)
        self.assertIn("review-disposition", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_stuck_in_progress_check_with_succeeded_job_counts_as_passed(self):
        stuck = {"name": "repo-structure-lint", "status": "IN_PROGRESS", "detailsUrl": "https://github.com/o/r/actions/runs/5/job/9"}
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.run_checks([[stuck, ok]], required=["test", "repo-structure-lint"], jobs={"9": {"status": "completed", "conclusion": "success"}})
        self.assertEqual(self.ghs()["merges"], 1)

    def test_unfinished_job_is_never_treated_as_passed(self):
        stuck = {"name": "lint", "status": "IN_PROGRESS", "detailsUrl": "https://x/actions/runs/5/job/9"}
        r = self.run_checks([[stuck]], required=["lint"], jobs={"9": {"status": "in_progress", "conclusion": None}}, expect=1)
        self.assertIn("timed out waiting for: lint", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_failed_job_behind_a_stuck_check_fails(self):
        stuck = {"name": "lint", "status": "IN_PROGRESS", "detailsUrl": "https://x/actions/runs/5/job/9"}
        r = self.run_checks([[stuck]], required=["lint"], jobs={"9": {"status": "completed", "conclusion": "failure"}}, expect=1)
        self.assertIn("failed: lint", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_waits_for_pending_then_merges(self):
        pend = {"name": "test", "status": "IN_PROGRESS", "detailsUrl": "https://x/nojob"}
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.run_checks([[pend], [pend], [ok]])
        self.assertEqual(self.ghs()["merges"], 1)

    def test_success_duplicate_cannot_mask_a_pending_check(self):
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "1"
        pending = {"name": "test", "status": "IN_PROGRESS", "detailsUrl": "https://x/actions/runs/45"}
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://x/actions/runs/46"}
        r = self.run_checks([[pending, ok]], expect=1)
        self.assertIn("timed out waiting for: test", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"], event["pr"]), ("checks", "ci_checks_timeout", 77))
        self.assertEqual(event["detail"], "timed out waiting for: test")
        self.assertEqual(event["checks"], [{"name": "test", "run_id": "45", "status": "pending"}])

    PLAN_ERR = "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)"

    def plan_state(self, required, rollup=None, **extra):
        rollup = rollup if rollup is not None else [{"name": n, "status": "COMPLETED", "conclusion": "SUCCESS"} for n in required] + [RD_OK]
        st = {"classic_error": self.PLAN_ERR, "rollups": [rollup], "contents_file": json.dumps({"required": required})}
        st.update(extra)
        self.gh_state(st)

    def test_protection_readable_does_not_read_the_fallback_file(self):
        self.gh_state({})
        r = self.land(expect=0)
        self.assertIn("required checks from branch protection", r.stdout)
        self.assertNotIn("contents_calls", self.ghs())

    def test_plan_error_uses_file_from_main_and_merges_when_green(self):
        self.plan_state(["test", "lint"])
        r = self.land(expect=0)
        self.assertIn("required checks from config/required-checks.json@main (protection unavailable: private repo plan)", r.stdout)
        self.assertEqual(self.ghs()["merges"], 1)

    def test_fallback_file_is_read_from_main_never_the_pr_head(self):
        self.plan_state(["test"])
        self.land(expect=0)
        calls = self.ghs()["contents_calls"]
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].endswith("/contents/config/required-checks.json?ref=main"), calls)

    def test_plan_error_with_file_missing_stops(self):
        self.plan_state(["test"], contents_file=None)
        r = self.land(expect=1)
        self.assertIn("could not be read from main", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_plan_error_with_empty_or_malformed_file_stops(self):
        for raw in (json.dumps({"required": []}), json.dumps({}), "not json", json.dumps({"required": [""]})):
            with self.subTest(raw=raw):
                self.tearDown_state()
                self.plan_state(["test"], contents_file=raw)
                r = self.land(expect=1)
                self.assertIn("STOP checks", self.stop_line(r))
                self.assertNotIn("merges", self.ghs())

    def test_plan_error_with_pending_or_failed_listed_check_stops(self):
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "1"
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        for bad in ({"name": "lint", "status": "IN_PROGRESS", "detailsUrl": "https://x/nojob"},
                    {"name": "lint", "status": "COMPLETED", "conclusion": "FAILURE"}, None):
            with self.subTest(bad=bad):
                self.tearDown_state()
                self.plan_state(["test", "lint"], rollup=[ok, RD_OK] + ([bad] if bad else []))
                self.land(expect=1)
                self.assertNotIn("merges", self.ghs())

    def test_other_protection_api_errors_stop_without_fallback(self):
        for err in ("gh: Resource not accessible by integration (HTTP 403)", "gh: Upgrade to GitHub Pro (HTTP 500)",
                    "gh: Server Error (HTTP 500)"):
            with self.subTest(err=err):
                self.tearDown_state()
                self.plan_state(["test"], classic_error=err)
                r = self.land(expect=1)
                self.assertIn("cannot read required status checks", self.stop_line(r))
                self.assertNotIn("contents_calls", self.ghs())
                self.assertNotIn("merges", self.ghs())

    def test_success_duplicate_cannot_mask_a_failed_check(self):
        bad = {"name": "test", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "https://x/actions/runs/47"}
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://x/actions/runs/48"}
        r = self.run_checks([[bad, ok]], expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"], event["pr"]), ("checks", "ci_checks_failed", 77))
        self.assertEqual(event["detail"], "failed: test")
        self.assertEqual(event["checks"], [{"name": "test", "run_id": "47", "status": "fail"}])

    def test_failed_and_missing_required_checks_block_the_merge(self):
        bad = {"name": "test", "status": "COMPLETED", "conclusion": "FAILURE"}
        r = self.run_checks([[bad]], expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.tearDown_state()
        r = self.run_checks([[ok]], required=["test", "never-reported"], expect=1)
        self.assertIn("never-reported", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_optional_check_may_fail_but_a_required_one_may_not(self):
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        flaky = {"name": "flaky", "status": "COMPLETED", "conclusion": "FAILURE"}
        self.gh_state({"rollups": [[ok, flaky, RD_OK]], "required": ["test"]})
        self.land("--optional-check", "flaky", expect=0)

    def test_head_that_is_not_the_one_landed_never_reuses_a_green(self):
        r = self.run_checks([[{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}]], check_head_override="e" * 40, expect=1)
        self.assertIn("refusing to reuse checks for another head", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_review_disposition_failure_is_rerun_after_the_receipt_exists(self):
        bad = {"name": "review-disposition", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "https://x/actions/runs/12/job/3"}
        ok = {"name": "review-disposition", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.run_checks([[bad], [ok]], required=["review-disposition"])
        self.assertEqual(self.ghs()["reruns"], ["12"])
        self.assertEqual(self.ghs()["merges"], 1)


class SelfHealing(Base):
    LOST = [{"message": "The hosted runner lost communication with the server. Anything in your workflow that terminates the runner process, starves it for CPU/Memory, or blocks its network access can cause this error."}]

    def bad(self, job):
        return {"name": "test", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": f"https://x/actions/runs/12/job/{job}"}

    def kinds(self):
        return [e["kind"] for e in self.failure_events()]

    def reject(self, *lanes):
        (self.S / "mint_reject_lanes").write_text(json.dumps(list(lanes)))

    def test_non_substantive_pass_on_one_lane_moves_to_the_next_lane_and_lands(self):
        self.reject("gemini")
        r = self.land("--lanes", "gemini,codex", expect=0)
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(len(self.calls("codex")), 1)
        self.assertEqual(self.ghs()["merges"], 1)
        self.assertIn("Reviewed-by: codex", self.pr_body())
        self.assertIn("trying the next eligible lane", r.stdout)
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"], event["lane"]), ("receipt", "mint_failed", "gemini"))
        self.assertIn("no substantive review", event["detail"])

    def test_every_lane_non_substantive_ends_in_review_exhausted(self):
        self.reject("gemini", "codex")
        r = self.land("--lanes", "gemini,codex", expect=1)
        self.assertIn("STOP review: no eligible independent lane", self.stop_line(r))
        self.assertEqual(self.kinds(), ["mint_failed", "mint_failed", "review_exhausted"])
        self.assertIn("gemini: receipt mint rejected", self.failure_events()[-1]["detail"])
        self.assertNotIn("merges", self.ghs())

    def test_other_mint_failure_stops_with_one_mint_failed_event(self):
        (self.S / "mint_fail_generic").write_text("")
        r = self.land("--lanes", "gemini,codex", expect=1)
        self.assertIn("STOP receipt: mint failed", self.stop_line(r))
        self.assertEqual(self.calls("codex"), [])
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"], event["lane"], event["pr"]), ("receipt", "mint_failed", "gemini", 77))

    def test_runner_lost_is_rerun_once_and_the_landing_waits(self):
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        r = self.land_checks([[self.bad(3)], [{"name": "test", "status": "IN_PROGRESS", "detailsUrl": "https://x/nojob"}], [ok]],
                             annotations={"3": self.LOST}, expect=0)
        st = self.ghs()
        self.assertEqual((st["reruns"], st["rerun_args"], st["merges"]), (["12"], [["--failed"]], 1))
        self.assertIn("hosted runner lost communication", r.stdout)
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"], event["pr"]), ("checks", "checks_infra_runner_lost", 77))

    def test_second_runner_loss_on_the_same_head_stops(self):
        r = self.land_checks([[self.bad(3)], [self.bad(4)]], annotations={"3": self.LOST, "4": self.LOST}, expect=1)
        self.assertIn("lost communication again after one rerun", self.stop_line(r))
        self.assertEqual(self.ghs()["reruns"], ["12"])
        self.assertNotIn("merges", self.ghs())
        self.assertEqual(self.kinds(), ["checks_infra_runner_lost", "checks_infra_runner_lost"])

    def test_ordinary_failure_with_other_annotations_is_not_rerun(self):
        r = self.land_checks([[self.bad(3)]], annotations={"3": [{"message": "Process completed with exit code 1."}]}, expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        self.assertNotIn("reruns", self.ghs())
        self.assertEqual(self.kinds(), ["ci_checks_failed"])

    def test_every_stop_path_writes_one_event_with_a_stable_kind(self):
        r = self.land("--lanes", "bogus", expect=1)
        self.assertIn("unknown lane", self.stop_line(r))
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"]), ("review", "review_stopped"))
        self.tearDown_state()
        self.cfg({"gemini": {"mode": "negative"}})
        self.land("--lanes", "gemini", expect=1)
        self.assertEqual(self.kinds(), ["review_negative"])
        self.tearDown_state()
        self.cfg({})
        self.gh_state({"merge_error": "HTTP 405: not mergeable"})
        self.land("--lanes", "gemini", expect=1)
        self.assertEqual(self.kinds(), ["merge_failed"])

    def test_rerun_waits_for_the_run_to_complete_then_happens_once(self):
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.land_checks([[self.bad(3)]] * 4 + [[ok]], annotations={"3": self.LOST}, run_status=["in_progress", "in_progress", "completed"], expect=0)
        st = self.ghs()
        self.assertEqual((st["reruns"], st["merges"]), (["12"], 1))

    def test_two_failed_jobs_in_one_run_are_one_rerun(self):
        def job(name, j, ok=False):
            return {"name": name, "status": "COMPLETED", "conclusion": "SUCCESS" if ok else "FAILURE", "detailsUrl": f"https://x/actions/runs/12/job/{j}"}
        self.gh_state({"rollups": [[job("test", 3), job("lint", 5), RD_OK], [job("test", 3), job("lint", 5), RD_OK],
                                   [job("test", 8, True), job("lint", 9, True), RD_OK]],
                       "required": ["test", "lint"], "jobs": {}, "annotations": {"3": self.LOST, "5": self.LOST}})
        self.land("--lanes", "gemini", expect=0)
        st = self.ghs()
        self.assertEqual((st["reruns"], st["merges"]), (["12"], 1))

    def test_failing_rerun_call_is_typed_and_bounded_not_a_crash(self):
        r = self.land_checks([[self.bad(3)]], annotations={"3": self.LOST}, rerun_fail=True, expect=1)
        self.assertIn("gh run rerun failed", self.stop_line(r))
        self.assertEqual(self.kinds(), ["checks_infra_runner_lost", "checks_runner_rerun_failed", "checks_runner_rerun_failed", "checks_runner_rerun_failed"])

    def test_annotation_api_error_is_unknown_not_a_loss(self):
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.land_checks([[self.bad(3)]] * 4 + [[ok]], annotations={"3": self.LOST}, annotation_errors=2, expect=0)
        st = self.ghs()
        self.assertEqual((st["reruns"], st["merges"]), (["12"], 1))
        self.assertEqual(self.kinds(), ["checks_infra_runner_lost"])

    def test_persistent_annotation_api_error_is_an_ordinary_failure(self):
        r = self.land_checks([[self.bad(3)]], annotations={"3": self.LOST}, annotation_errors=1000, expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        self.assertNotIn("reruns", self.ghs())
        self.assertEqual(self.kinds(), ["ci_checks_failed"])

    def test_rejected_lane_stays_skipped_after_main_advances_during_review(self):
        self.reject("gemini")
        self.cfg({"gemini": {"mode": "ok", "side": "main_moves"}})
        self.land("--lanes", "gemini,codex", expect=0)
        self.assertEqual((len(self.calls("gemini")), len(self.calls("codex"))), (1, 1))
        self.assertEqual(self.ghs()["merges"], 1)

    def job(self, name, j):
        return {"name": name, "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": f"https://x/actions/runs/12/job/{j}"}

    def lc(self, rollups, required, expect, **extra):
        rollups = [r + [RD_OK] for r in rollups]
        self.gh_state({"rollups": rollups, "required": required, "jobs": {}, **extra})
        return self.land("--lanes", "gemini", expect=expect)

    def test_a_different_job_lost_on_attempt_two_is_rerun_again_not_a_hang(self):
        ok = lambda n: {"name": n, "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.lc([[self.job("test", 3), ok("lint")], [ok("test"), self.job("lint", 5)], [ok("test"), self.job("lint", 5)], [ok("test"), ok("lint")]], ["test", "lint"], 0,
                    annotations={"3": self.LOST, "5": self.LOST})
        st = self.ghs()
        self.assertEqual((st["reruns"], st["merges"]), (["12", "12"], 1))

    def test_runner_loss_on_a_third_attempt_stops_with_the_typed_event_within_bounds(self):
        ok = lambda n: {"name": n, "status": "COMPLETED", "conclusion": "SUCCESS"}
        r = self.lc([[self.job("test", 3), ok("lint"), ok("docs")], [ok("test"), self.job("lint", 5), ok("docs")],
                     [ok("test"), self.job("lint", 5), ok("docs")], [ok("test"), ok("lint"), self.job("docs", 7)]], ["test", "lint", "docs"], 1,
                    annotations={"3": self.LOST, "5": self.LOST, "7": self.LOST})
        self.assertIn("exhausted", self.stop_line(r))
        self.assertEqual(self.ghs()["reruns"], ["12", "12"])
        self.assertEqual(self.kinds()[-1], "checks_runner_rerun_failed")
        self.assertNotIn("merges", self.ghs())

    def test_non_list_annotation_json_is_unknown_with_an_event_not_a_crash(self):
        for raw in ("null", '{"message": "Not Found"}', '"x"'):
            self.tearDown_state()
            (self.S / "deleg/outputs/aq-land/failure-events.jsonl").unlink(missing_ok=True)
            r = self.lc([[self.bad(3)]], ["test"], 1, annotations_raw=raw)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("failed: test", self.stop_line(r))
            self.assertNotIn("reruns", self.ghs())
            self.assertEqual(self.kinds()[0], "checks_runner_lost_unknown")
            self.assertIn("not a JSON list", self.failure_events()[0]["detail"])

    def test_unusable_run_view_is_bounded_one_event_then_an_ordinary_failure(self):
        cases = ({"run_view_fail": True}, {"run_view_raw": "null"}, {"run_view_raw": "[]"}, {"run_view_raw": '{"status": "completed"}'},
                 {"run_view_raw": '{"status": "completed", "attempt": true}'}, {"run_view_raw": '{"status": "completed", "attempt": 0}'})
        for extra in cases:
            self.tearDown_state()
            (self.S / "deleg/outputs/aq-land/failure-events.jsonl").unlink(missing_ok=True)
            r = self.lc([[self.bad(3)]], ["test"], 1, annotations={"3": self.LOST}, **extra)
            self.assertNotIn("Traceback", r.stderr)
            self.assertEqual(self.stop_line(r), "aq-land: STOP checks: failed: test", extra)
            self.assertNotIn("reruns", self.ghs())
            self.assertEqual(self.kinds(), ["checks_infra_runner_lost", "checks_runner_rerun_unknown", "ci_checks_failed"], extra)

    def test_many_lost_jobs_of_one_run_make_one_failing_rerun_call_per_poll(self):
        names = ["a-job", "b-job", "c-job"]
        r = self.lc([[self.job(n, 3 + i) for i, n in enumerate(names)]], names, 1, rerun_fail=True,
                    annotations={"3": self.LOST, "4": self.LOST, "5": self.LOST})
        self.assertIn("gh run rerun failed 3 times", self.stop_line(r))
        self.assertEqual(self.ghs()["rerun_calls"], ["12", "12", "12"])
        self.assertEqual(self.kinds().count("checks_runner_rerun_failed"), 3)

    def test_cancelled_job_is_infra_even_when_the_annotation_lookup_keeps_failing(self):
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.land_checks([[self.cancelled(3)]] * 5 + [[ok]], annotation_errors=1000, expect=0)
        st = self.ghs()
        self.assertEqual((st["reruns"], st["merges"]), (["12"], 1))

    def test_mixed_lost_and_ordinary_failures_never_rerun_in_either_sort_order(self):
        for lost_name, plain_name in (("a-lost", "z-plain"), ("z-lost", "a-plain")):
            self.tearDown_state()
            self.lc([[self.job(lost_name, 3), self.job(plain_name, 5)]], [lost_name, plain_name], 1,
                    annotations={"3": self.LOST, "5": [{"message": "Process completed with exit code 1."}]})
            self.assertNotIn("reruns", self.ghs())
            self.assertEqual(self.kinds()[-1], "ci_checks_failed")
            (self.S / "deleg/outputs/aq-land/failure-events.jsonl").unlink(missing_ok=True)

    def test_old_boolean_runs_checkpoint_resumes_counts_toward_the_cap_and_is_rewritten(self):
        ok = lambda n: {"name": n, "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "2"
        self.lc([[self.job("test", 3), ok("lint"), ok("docs")]], ["test", "lint", "docs"], 1, annotations={"3": self.LOST})
        cp_file = next((self.S / "state").glob("*/checkpoint.json"))
        cp = json.loads(cp_file.read_text())
        runs = cp["runner_lost"]["runs"]
        self.assertEqual(list(runs.values()), [{"attempt": 1, "count": 1}])
        cp["runner_lost"]["runs"] = {k: True for k in runs}  # the previous slice's shape
        cp_file.write_text(json.dumps(cp))
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "2"
        g = self.ghs()
        g.update({"rollups": [[ok("test"), self.job("lint", 5), ok("docs"), RD_OK], [ok("test"), self.job("lint", 5), ok("docs"), RD_OK],
                              [ok("test"), ok("lint"), self.job("docs", 7), RD_OK]],
                  "attempt": 2, "run_status": ["completed"], "reruns": [], "annotations": {"5": self.LOST, "7": self.LOST}})
        self.gh_state(g)
        r = self.land("--lanes", "gemini", expect=1)
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("unexpected", r.stderr)
        self.assertIn("exhausted", self.stop_line(r))  # the old boolean counted as one spent rerun
        self.assertEqual(self.ghs()["reruns"], ["12"])
        self.assertEqual(self.kinds()[-1], "checks_runner_rerun_failed")
        self.assertEqual(list(json.loads(cp_file.read_text())["runner_lost"]["runs"].values()), [{"attempt": 2, "count": 2}])

    PLAIN = [{"message": "Process completed with exit code 1."}]

    def mixed(self, lost_first, unknown_notes, expect):
        lost_name, unk_name = ("a-job", "z-job") if lost_first else ("z-job", "a-job")
        ok = lambda n: {"name": n, "status": "COMPLETED", "conclusion": "SUCCESS"}
        return self.lc([[self.job(lost_name, 3), self.job(unk_name, 5)]] * 4 + [[ok(lost_name), ok(unk_name)]], [lost_name, unk_name], expect,
                       annotations={"3": self.LOST, "5": unknown_notes}, annotation_error_jobs={"5": 2})

    def test_rerun_waits_for_an_unknown_sibling_then_happens_once_when_it_resolves_as_lost(self):
        for lost_first in (True, False):
            self.tearDown_state()
            self.mixed(lost_first, self.LOST, 0)
            st = self.ghs()
            self.assertEqual((st["reruns"], st["rerun_unresolved"], st["merges"]), (["12"], [0], 1), lost_first)

    def test_unknown_sibling_that_resolves_as_ordinary_stops_without_a_rerun(self):
        for lost_first in (True, False):
            self.tearDown_state()
            (self.S / "deleg/outputs/aq-land/failure-events.jsonl").unlink(missing_ok=True)
            self.mixed(lost_first, self.PLAIN, 1)
            self.assertNotIn("reruns", self.ghs(), lost_first)
            self.assertEqual(self.kinds()[-1], "ci_checks_failed")

    def test_unknown_sibling_that_never_resolves_becomes_an_ordinary_failure_without_a_rerun(self):
        self.tearDown_state()
        self.lc([[self.job("a-job", 3), self.job("z-job", 5)]], ["a-job", "z-job"], 1, annotations={"3": self.LOST}, annotation_error_jobs={"5": 1000})
        self.assertNotIn("reruns", self.ghs())
        self.assertEqual(self.kinds()[-1], "ci_checks_failed")

    def cancelled(self, job):
        return {**self.job("test", job), "conclusion": "CANCELLED"}

    def test_cancelled_job_on_the_same_head_without_annotation_is_infra_rerun_once(self):
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.land_checks([[self.cancelled(3)], [self.cancelled(3)], [ok]], annotations={"3": []}, expect=0)
        st = self.ghs()
        self.assertEqual((st["reruns"], st["rerun_args"], st["merges"]), (["12"], [["--failed"]], 1))
        self.assertEqual(self.kinds(), ["checks_infra_runner_lost"])

    def test_second_cancellation_counts_toward_the_cap_and_stops(self):
        r = self.land_checks([[self.cancelled(3)], [self.cancelled(4)]], annotations={"3": [], "4": []}, expect=1)
        self.assertIn("again after one rerun", self.stop_line(r))
        self.assertEqual(self.ghs()["reruns"], ["12"])

    def test_failure_conclusion_without_annotation_is_still_ordinary(self):
        self.land_checks([[self.bad(3)]], annotations={"3": []}, expect=1)
        self.assertNotIn("reruns", self.ghs())
        self.assertEqual(self.kinds(), ["ci_checks_failed"])

    OK = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}

    def red_at(self, offset_s, job=3, name="test", run=12):
        t = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=offset_s)
        return {**self.bad(job), "name": name, "detailsUrl": f"https://x/actions/runs/{run}/job/{job}", "completedAt": t.strftime("%Y-%m-%dT%H:%M:%SZ")}

    def test_stale_red_with_unchanged_head_is_rerun_once_then_lands_on_green(self):
        stale = self.red_at(-86400)
        r = self.land_checks([[stale], [stale], [{"name": "test", "status": "IN_PROGRESS", "detailsUrl": "https://x/nojob"}], [self.OK]], annotations={"3": []}, expect=0)
        st = self.ghs()
        self.assertEqual((st["reruns"], st["rerun_args"], st["merges"]), (["12"], [["--failed"]], 1))
        self.assertEqual(r.stdout.count("stale failure from"), 1)
        self.assertIn("before this invocation", r.stdout)

    def test_stale_red_that_is_red_again_after_the_rerun_stops(self):
        r = self.land_checks([[self.red_at(-86400)], [self.red_at(3600, 4)]], annotations={"3": [], "4": []}, expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        self.assertEqual(self.ghs()["reruns"], ["12"])
        self.assertNotIn("merges", self.ghs())

    def test_fresh_red_completed_after_the_invocation_started_stops_without_a_rerun(self):
        r = self.land_checks([[self.red_at(3600)]], annotations={"3": []}, expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        self.assertNotIn("reruns", self.ghs())
        self.assertEqual(self.kinds(), ["ci_checks_failed"])

    def test_red_completed_after_start_but_before_the_main_tip_is_rerun(self):
        sh(self.S, "git", "clone", "-q", str(self.origin), str(self.S / "c3"))
        future = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "--allow-empty", "-m", "newer main"], cwd=self.S / "c3", check=True,
                       env={**os.environ, "GIT_COMMITTER_DATE": future, "GIT_AUTHOR_DATE": future})
        sh(self.S / "c3", "git", "push", "-q", "origin", "HEAD:main")
        # Must land between aq-land's t_start and main's tip (+2h). +60 s let a loaded host (setup plus
        # process start > 60 s) push t_start past it, flipping the stale reason to "before this invocation".
        red = self.red_at(3600)
        r = self.land_checks([[red], [red], [self.OK]], annotations={"3": []}, expect=0)
        self.assertEqual(self.ghs()["reruns"], ["12"])
        self.assertIn("before main tip", r.stdout)

    def test_two_stale_checks_of_one_run_make_one_rerun(self):
        a, b = self.red_at(-86400, 3, "lint"), self.red_at(-86400, 5, "test")
        ok = [{**self.OK, "name": "lint"}, self.OK]
        self.gh_state({"rollups": [[a, b, RD_OK], [a, b, RD_OK], ok + [RD_OK]], "required": ["test", "lint"], "jobs": {}, "annotations": {"3": [], "5": []}})
        r = self.land("--lanes", "gemini", expect=0)
        st = self.ghs()
        self.assertEqual((st["reruns"], st["rerun_calls"], st["merges"]), (["12"], ["12"], 1))
        self.assertEqual(r.stdout.count("stale failure from"), 1)

    def test_a_fresh_red_beside_a_stale_one_stops_without_any_rerun(self):
        stale, fresh = self.red_at(-86400, 3, "lint"), self.red_at(3600, 5, "test", run=13)
        self.gh_state({"rollups": [[stale, fresh, RD_OK]], "required": ["test", "lint"], "jobs": {}, "annotations": {"3": [], "5": []}})
        r = self.land("--lanes", "gemini", expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        self.assertNotIn("lint", self.stop_line(r))
        self.assertNotIn("rerun_calls", self.ghs())

    def test_stale_rerun_waits_for_an_active_run_to_finish(self):
        stale = self.red_at(-86400)
        self.land_checks([[stale]] * 3 + [[self.OK]], annotations={"3": []}, run_status=["in_progress", "in_progress", "completed"], rerun_needs_idle=True, expect=0)
        st = self.ghs()
        self.assertEqual((st["reruns"], st["rerun_calls"], st["merges"]), (["12"], ["12"], 1))

    def test_failing_stale_rerun_call_stops_as_an_ordinary_failure(self):
        r = self.land_checks([[self.red_at(-86400)]], annotations={"3": []}, rerun_fail=True, expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        self.assertEqual(self.ghs()["rerun_calls"], ["12"])
        self.assertNotIn("reruns", self.ghs())
        self.assertIn("gh run rerun 12 failed", r.stdout)
        self.assertEqual(self.kinds(), ["ci_checks_failed"])

    def land_checks(self, rollups, expect, **extra):
        rollups = [r + [RD_OK] for r in rollups]
        self.gh_state({"rollups": rollups, "required": ["test"], "jobs": {}, **extra})
        return self.land("--lanes", "gemini", expect=expect)


class MergeFreshness(Base):
    """G0: a PR whose CI ran on an older main is updated and re-checked, never merged on stale results."""
    OK = [{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}, RD_OK]
    MERGE_IN_PROGRESS = "GraphQL: Merge already in progress (mergePullRequest)"

    def jsonl(self):
        p = self.S / "deleg/outputs/aq-land/merge-freshness.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def test_up_to_date_pr_merges_without_update(self):
        self.gh_state({})
        self.land(expect=0)
        st = self.ghs()
        self.assertEqual((st["merges"], st.get("updates", 0)), (1, 0))
        row = self.jsonl()[0]
        self.assertEqual((row["pr"], row["was_behind"], row["updates"], row["extra_ci_wait_s"], row["merged"]), (77, False, 0, 0, True))

    def test_merge_in_progress_completes_on_expected_head(self):
        self.gh_state({"merge_error": self.MERGE_IN_PROGRESS, "post_merge_views": [{"state": "OPEN"}, {"state": "MERGED"}]})
        result = self.land(expect=0)
        self.assertIn("merge already in progress; waiting for merge completion", result.stdout)
        state = self.ghs()
        self.assertEqual(state["merges"], 1)
        self.assertEqual(state["post_merge_views"], [])
        self.assertIs(self.jsonl()[0]["merged"], True)
        checkpoint = next((self.S / "state").glob("*/checkpoint.json"))
        self.assertIsNone(json.loads(checkpoint.read_text())["expected_checks"])
        receipts = (self.S / "deleg" / "outcome-receipts.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(line)["pr"] for line in receipts], [77])

    def test_merge_in_progress_stops_if_head_changes(self):
        self.gh_state({"merge_error": self.MERGE_IN_PROGRESS, "post_merge_views": [{"state": "MERGED", "headRefOid": "e" * 40}]})
        result = self.land(expect=1)
        self.assertIn("STOP merge: PR #77 head changed", self.stop_line(result))
        self.assertFalse((self.S / "deleg" / "outcome-receipts.jsonl").exists())

    def test_merge_in_progress_stops_on_timeout_or_closure(self):
        self.env["AQ_LAND_MERGE_POLL_TIMEOUT_S"] = "0"
        for state, message in (("OPEN", "is still OPEN after merge-in-progress"), ("CLOSED", "is CLOSED after merge-in-progress")):
            with self.subTest(state=state):
                self.tearDown_state()
                self.gh_state({"merge_error": self.MERGE_IN_PROGRESS, "post_merge_views": [{"state": state}]})
                result = self.land(expect=1)
                self.assertIn(f"STOP merge: PR #77 {message}", self.stop_line(result))
                self.assertFalse((self.S / "deleg" / "outcome-receipts.jsonl").exists())

    def test_non_race_merge_error_stops_without_polling(self):
        views = [{"state": "MERGED"}]
        self.gh_state({"merge_error": "Pull Request is not mergeable", "post_merge_views": views})
        result = self.land(expect=1)
        self.assertIn("STOP gh: gh pr merge failed: Pull Request is not mergeable", self.stop_line(result))
        self.assertEqual(self.ghs()["post_merge_views"], views)

    def test_behind_pr_is_updated_rechecked_then_merged(self):
        self.env["AQ_LAND_POLL_S"] = "0.5"  # extra_ci_wait_s is virtual-clock time: one pending poll after the update must span a rounded tenth
        self.gh_state({"main_moves_at_wait": True, "after_update_rollups": [[{"name": "test", "status": "IN_PROGRESS", "detailsUrl": "https://x/nojob"}, RD_OK], self.OK]})
        r = self.land(expect=0)
        st = self.ghs()
        self.assertEqual((st["updates"], st["merges"]), (1, 1))
        self.assertIn("is behind origin/main; updating", r.stdout)
        calls = st["calls"]
        self.assertLess(calls.index("pr update-branch 77"), len(calls) - 1 - calls[::-1].index("pr merge 77"))
        row = self.jsonl()[0]
        self.assertEqual((row["was_behind"], row["updates"], row["merged"]), (True, 1, True))
        self.assertGreater(row["extra_ci_wait_s"], 0)

    def test_resumed_settled_path_also_updates_when_behind(self):
        self.gh_state({"required": ["never-reported"]})
        self.land(expect=1)  # PR pushed, reviewed, receipted; stops at checks
        g = self.ghs()
        g.update({"required": ["test"], "main_moves_at_wait": True, "after_update_rollups": [self.OK]})
        (self.S / "gh.json").write_text(json.dumps(g))
        r = self.land(expect=0)
        self.assertIn("resuming PR #77", r.stdout)
        st = self.ghs()
        self.assertEqual((st["updates"], st["merges"], st["creates"]), (1, 1, 1))
        self.assertEqual(len(self.calls("gemini")), 1)  # the update kept the review; no second one

    def test_update_bound_exhausted_stops_without_merging(self):
        self.gh_state({"main_moves_at_wait": True, "keep_moving": True, "after_update_rollups": [self.OK]})
        r = self.land("--max-updates", "1", expect=1)
        self.assertIn("still behind origin/main after 1 update(s)", self.stop_line(r))
        st = self.ghs()
        self.assertEqual(st["updates"], 1)
        self.assertNotIn("merges", st)
        row = self.jsonl()[0]
        self.assertEqual((row["was_behind"], row["merged"]), (True, False))

    def test_main_advancing_after_the_check_is_caught_by_the_final_recheck(self):
        self.gh_state({"move_after_state_view": 1, "after_update_rollups": [self.OK]})
        self.land(expect=0)
        st = self.ghs()
        self.assertEqual((st["updates"], st["merges"]), (1, 1))

    def test_non_strict_protection_is_flagged_and_logged(self):
        self.gh_state({})
        r = self.land(expect=0)
        self.assertIn("effective required-status-check policy is not strict", r.stdout)
        self.assertIs(self.jsonl()[0]["strict"], False)

    def test_strict_protection_has_no_warning(self):
        self.gh_state({"strict": True})
        r = self.land(expect=0)
        self.assertNotIn("not strict", r.stdout)
        self.assertIs(self.jsonl()[0]["strict"], True)

    def test_effective_rules_paginate_union_with_classic_and_keep_publishers(self):
        rule_contexts = ["build", "lint", "security", "unit", "e2e"]
        required = ["classic-context", "classic-app", *rule_contexts]
        rollup = [{"name": name, "status": "COMPLETED", "conclusion": "SUCCESS"} for name in required] + [RD_OK]
        self.gh_state({
            "rollups": [rollup],
            "classic_payload": {"contexts": ["classic-context"], "checks": [{"context": "classic-app", "app_id": 15368}], "strict": False},
            "rules_pages": [
                [{"type": "pull_request", "parameters": {}}],
                [{"ruleset_id": 28629929, "type": "required_status_checks", "parameters": {
                    "required_status_checks": [{"context": name, "integration_id": 15368} for name in rule_contexts],
                    "strict_required_status_checks_policy": False,
                }}],
            ],
        })
        r = self.land(expect=0)
        self.assertIn("effective required-status-check policy is not strict", r.stdout)
        self.assertIn("publisher identities will be verified by GitHub during merge", r.stdout)
        self.assertIs(self.jsonl()[0]["strict"], False)

    def test_ruleset_strictness_is_ored_with_classic_policy(self):
        self.gh_state({
            "rules_pages": [[{"type": "required_status_checks", "parameters": {
                "required_status_checks": [{"context": "test", "integration_id": 15368}],
                "strict_required_status_checks_policy": True,
            }}]],
        })
        r = self.land(expect=0)
        self.assertNotIn("not strict", r.stdout)
        self.assertIs(self.jsonl()[0]["strict"], True)

    def test_classic_http_404_uses_effective_rules_but_other_404_text_fails_closed(self):
        rules = [[{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "test", "integration_id": 15368}],
            "strict_required_status_checks_policy": False,
        }}]]
        self.gh_state({"classic_error": "HTTP 404: Not Found", "rules_pages": rules})
        self.land(expect=0)
        self.tearDown_state()
        self.gh_state({"classic_error": "404 Not Found", "rules_pages": rules})
        r = self.land(expect=1)
        self.assertIn("cannot read required status checks", self.stop_line(r))

    def test_malformed_or_empty_effective_policy_stops_before_merge(self):
        for rules in (
            [[{"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": False}}]],
            [[{"type": "required_status_checks", "parameters": {"required_status_checks": [], "strict_required_status_checks_policy": False}}]],
            [{"not": "a page"}],
        ):
            with self.subTest(rules=rules):
                self.tearDown_state()
                self.gh_state({"rules_pages": rules})
                r = self.land(expect=1)
                self.assertIn("STOP checks", self.stop_line(r))
                self.assertNotIn("merges", self.ghs())

    def test_mixed_valid_and_malformed_effective_rules_stop_before_merge(self):
        valid = {"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "test", "integration_id": 15368}],
            "strict_required_status_checks_policy": False,
        }}
        for malformed in ("not-a-rule", {}, {"type": ""}, {"type": " "}, {"type": 1}):
            with self.subTest(malformed=malformed):
                self.tearDown_state()
                self.gh_state({"rules_pages": [[valid, malformed]]})
                r = self.land(expect=1)
                self.assertIn("invalid effective branch rule", self.stop_line(r))
                self.assertNotIn("merges", self.ghs())

    def test_resume_adopts_a_github_update_instead_of_a_second_merge(self):
        self.gh_state({"required": ["never-reported"]})
        self.land(expect=1)  # PR pushed, reviewed, receipted; stops at checks
        c = self.S / "c9"
        gi = ["git", "-C", str(c), "-c", "user.name=x", "-c", "user.email=x@x"]
        subprocess.run(["git", "clone", "-q", str(self.S / "origin.git"), str(c)], check=True)
        (c / "m.txt").write_text("m\n")
        subprocess.run([*gi, "add", "."], check=True)
        subprocess.run([*gi, "commit", "-qm", "main moves"], check=True)
        subprocess.run([*gi, "push", "-q", "origin", "HEAD:main"], check=True)
        subprocess.run([*gi, "checkout", "-q", "-b", "pr", "origin/" + self.g("rev-parse", "--abbrev-ref", "HEAD")], check=True)
        subprocess.run([*gi, "merge", "-q", "--no-ff", "-m", "Merge main", "origin/main"], check=True)
        subprocess.run([*gi, "push", "-q", "origin", "HEAD:" + self.g("rev-parse", "--abbrev-ref", "HEAD")], check=True)  # what GitHub update-branch did
        g = self.ghs()
        g.update({"required": ["test"]})
        (self.S / "gh.json").write_text(json.dumps(g))
        r = self.land(expect=0)
        self.assertIn("synced local head to origin/feat/x", r.stdout)
        st = self.ghs()
        self.assertEqual((st.get("updates", 0), st["merges"]), (0, 1))
        self.assertEqual(len(self.calls("gemini")), 1)
        merges = self.g("rev-list", "--merges", "--count", "origin/main..HEAD")
        self.assertEqual(merges, "1")

    def test_after_an_update_the_ordinary_checks_must_reappear(self):
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "2"
        # protection requires ONLY review-disposition: the wait for "test" can come solely from the carry-forward
        self.gh_state({"required": ["review-disposition"], "main_moves_at_wait": True, "after_update_rollups": [[RD_OK]]})
        r = self.land(expect=1)
        self.assertIn("timed out waiting for: test", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_carried_checks_survive_an_interrupted_run(self):
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "2"
        self.gh_state({"required": ["review-disposition"], "main_moves_at_wait": True, "after_update_rollups": [[RD_OK]]})
        self.land(expect=1)  # updated, then stopped waiting for the ordinary check
        cp = json.loads(next(self.S.glob("**/checkpoint.json")).read_text())
        self.assertEqual(cp["expected_checks"]["names"], ["test"])
        g = self.ghs()
        g.update({"rollups": [[RD_OK], [RD_OK], self.OK]})  # a rerun's first polls still lack "test"
        (self.S / "gh.json").write_text(json.dumps(g))
        self.land(expect=0)
        st = self.ghs()
        self.assertEqual(st["merges"], 1)
        self.assertEqual(st["rollups"], [self.OK])  # the rerun polled past both review-only rollups instead of merging on the first
        cp = json.loads(next(self.S.glob("**/checkpoint.json")).read_text())
        self.assertIsNone(cp.get("expected_checks"))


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
        self.assertEqual(re.sub(r"### Landing cycles\n.*?\n\n", "", state["prs"][0]["body"], flags=re.S), published_body)
        self.assertIn("receipt/receipt_verify_failed", state["prs"][0]["body"])  # the failed first attempt is on the PR
        calls = state["calls"]
        self.assertEqual(calls.count("pr edit 77"), 2)  # the resume adds the failed attempt to the Landing cycles view, nothing more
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
        self.land("--retry-reason", "static gate now passes", expect=0)


class LandingCycles(Base):
    """failure -> fix ledger: resolutions are written once, when the attempt's PR merges; the Rule 6 retry guard; the PR body's Landing cycles view."""

    JOURNAL = "deleg/outputs/aq-land/failure-resolutions.jsonl"

    def resolutions(self):
        journal = self.S / self.JOURNAL
        return [json.loads(line) for line in journal.read_text().splitlines()] if journal.exists() else []

    def add_failure_rows(self, rows):
        journal = self.S / "deleg/outputs/aq-land/failure-events.jsonl"
        journal.parent.mkdir(parents=True, exist_ok=True)
        with journal.open("ab") as f:
            for r in rows:
                f.write(r if isinstance(r, bytes) else json.dumps(r).encode() + b"\n")

    def base_row(self, **kw):
        return {"schema": 1, "event_id": "e0", "at": "2026-12-09T00:00:00Z", "stage": "tier0", "kind": "tier0_failed", "branch": "feat/x", "pr": None,
                "head_sha": self.g("rev-parse", "HEAD"), "author_lane": "claude", "checks": [], "lane": "", "run_id": "", "detail": "d", "log_path": "", **kw}

    def fail_tier0_then_fix(self):
        (self.S / "tier0.fail").write_text("")
        self.land(expect=1)
        (self.S / "tier0.fail").unlink()
        self.change("scripts/fix.py", "print(2)\n")
        self.change("scripts/fix2.py", "print(3)\n")

    def section(self):
        body = self.pr_body()
        return body[body.index("### Landing cycles"):body.index("## What")].rstrip("\n").splitlines()

    def test_resolution_row_links_the_failure_to_its_fix_commits_at_merge(self):
        failed_head = self.g("rev-parse", "HEAD")
        self.fail_tier0_then_fix()
        self.assertEqual(self.resolutions(), [])  # nothing is written before the merge
        self.land(expect=0)
        row, = self.resolutions()
        failure, = self.failure_events()
        self.assertEqual((row["status"], row["schema"], row["failure_event_id"]), ("resolved", 1, failure["event_id"]))
        self.assertEqual((row["failure_at"], row["failure_stage"], row["failure_kind"], row["failure_head"]), (failure["at"], "tier0", "tier0_failed", failed_head))
        self.assertEqual(row["resolved_head"], self.g("rev-parse", "HEAD"))
        self.assertEqual([c.split(" ", 1)[1] for c in row["fix_commits"]], ["change scripts/fix2.py", "change scripts/fix.py"])
        self.assertEqual((row["class"], row["retry_reason"], row["branch"], row["pr"]), ("process", None, "feat/x", 77))
        self.assertEqual((self.S / self.JOURNAL).stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(self.failure_events()), 1)  # schema-1 failure journal untouched by the resolution write

    def test_a_failing_rerun_credits_nothing_and_leaves_no_interrupted_state(self):
        # Codex 1/4: the old design wrote candidate rows on a head change and ranked stages; neither can exist now.
        (self.S / "tier0.fail").write_text("")
        self.land(expect=1)
        self.change("scripts/unrelated.py", "print(9)\n")
        self.land(expect=1)  # tier0 still fails at the new head
        self.change("scripts/unrelated2.py", "print(8)\n")
        (self.S / "tier0.fail").unlink()
        self.cfg({"gemini": {"mode": "negative"}})
        self.land("--lanes", "gemini", expect=1)  # a later stage fails now
        self.assertEqual(self.resolutions(), [])
        self.cfg({})
        self.land("--retry-reason", "reviewer config fixed", expect=0)
        rows = self.resolutions()
        self.assertEqual({r["status"] for r in rows}, {"resolved"})
        self.assertEqual(len(rows), len(self.failure_events()))  # one resolved row per failure, written once
        self.land(expect=0)
        self.assertEqual(len(self.resolutions()), len(rows))

    def test_class_is_derived_from_the_failure(self):
        for kind, stage, want in (("review_negative", "review", "defect"), ("review_exhausted", "review", "lane"),
                                  ("merge_conflict", "merge", "concurrency"), ("ci_checks_failed", "checks", "ci"),
                                  ("ci_checks_timeout", "checks", "ci"), ("tier0_failed", "tier0", "process"),
                                  ("preflight_stopped", "preflight", "process"), ("land_dirty_tree", "guard", "process"),
                                  ("push_stopped", "push", "process"), ("mint_failed", "receipt", "process"),
                                  ("land_claim_held", "claim", "process"), ("something_new", "nowhere", "other")):
            with self.subTest(kind=kind):
                self.assertEqual(types_namespace(runpy.run_path(str(TOOL), run_name="aq_land_cycles")).failure_class({"kind": kind, "stage": stage}), want)

    def test_same_head_tier0_failure_stops_and_needs_a_retry_reason(self):
        (self.S / "tier0.fail").write_text("")
        self.land(expect=1)
        (self.S / "tier0.fail").unlink()
        line = self.stop_line(self.land(expect=1))
        self.assertIn("STOP retry", line)
        self.assertIn("--retry-reason", line)
        self.assertEqual(len(self.failure_events()), 1)  # the refusal is not logged as a second landing failure
        self.stop_line(self.land(expect=1))  # still refused: the refusal did not clear the guard
        self.land("--retry-reason", "stub gate marker removed", expect=0)
        row, = self.resolutions()
        self.assertEqual((row["status"], row["retry_reason"], row["fix_commits"], row["class"]), ("resolved", "stub gate marker removed", [], "process"))

    def test_a_staged_correction_after_a_tier0_failure_is_a_new_head_and_passes_the_guard(self):
        # Codex 2: the guard ran before stage_commit, so the corrected input was blocked at the failed head.
        msg = self.S / "msg.txt"
        msg.write_text("feat(x): bar\n")
        self.change("scripts/bar.py", "print(2)\n", commit=False)
        (self.S / "tier0.fail").write_text("")
        before = self.g("rev-parse", "HEAD")
        self.land("--commit-msg-file", str(msg), expect=1)
        self.assertEqual(self.failure_events()[-1]["head_sha"], before)
        (self.S / "tier0.fail").unlink()
        self.change("scripts/bar.py", "print(3)\n", commit=False)  # the staged correction
        self.land("--commit-msg-file", str(msg), expect=0)  # no --retry-reason needed
        row, = self.resolutions()
        self.assertEqual([c.split(" ", 1)[1] for c in row["fix_commits"]], ["feat(x): bar"])  # the fix commit stage_commit made

    def test_same_head_ci_failure_is_allowed_and_the_reason_lands_in_the_resolution(self):
        bad = {"name": "test", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "https://x/actions/runs/47"}
        self.gh_state({"rollups": [[bad, RD_OK]], "required": ["test"]})
        self.land(expect=1)
        self.assertEqual(self.failure_events()[-1]["kind"], "ci_checks_failed")
        self.assertIn("failed: test", self.stop_line(self.land(expect=1)))  # flake triage: no guard stop
        self.assertEqual(self.resolutions(), [])
        self.gh_state({})  # the flake is gone
        self.land("--retry-reason", "re-run for flake triage", expect=0)
        rows = self.resolutions()
        self.assertEqual(len(rows), 2)
        self.assertEqual({(r["class"], r["retry_reason"], r["failure_kind"], tuple(r["fix_commits"])) for r in rows},
                         {("ci", "re-run for flake triage", "ci_checks_failed", ())})

    def test_pr_body_lists_every_failure_with_changes_since_and_makes_no_verified_claim(self):
        # Codex 5: a body written before the merge cannot know it, so it must not say pending or verified.
        self.fail_tier0_then_fix()
        (self.S / "tier0.fail").write_text("")
        self.land(expect=1)
        (self.S / "tier0.fail").unlink()
        self.change("scripts/fix3.py", "print(4)\n")
        self.land(expect=0)
        head = self.g("rev-parse", "HEAD")
        body = self.pr_body()
        section = self.section()
        self.assertEqual(len(section) - 1, 2)  # heading + one line per failure
        self.assertTrue(all(l.startswith("- ") and "tier0/tier0_failed" in l and "-> changes since: " in l for l in section[1:]), section)
        self.assertIn("change scripts/fix2.py; ", section[1])
        self.assertIn("change scripts/fix3.py", section[2])
        for word in ("pending", "verified", "unresolved", "resolved"):
            self.assertNotIn(word, "\n".join(section))
        self.assertLess(body.index("### Review record"), body.index("### Landing cycles"))
        for key, value in (("Review-Disposition", "PASS"), ("Reviewed-head-sha", head), ("Reviewed-by", "gemini"), ("Author-lane", "claude")):
            self.assertEqual(re.findall(rf"^{key}:[ \t]*(.*?)[ \t]*$", body, re.M), [value], key)  # exactly one, as the trunk checks parse it

    def test_truncation_keeps_the_block_within_40_lines(self):
        self.fail_tier0_then_fix()
        journal = self.S / "deleg/outputs/aq-land/failure-events.jsonl"
        row = json.loads(journal.read_text().splitlines()[0])
        self.add_failure_rows([{**row, "event_id": f"x{i}", "at": f"2026-12-09T00:00:{i:02d}Z", "detail": "d" * 300} for i in range(45)])
        self.land("--retry-reason", "x", expect=0)
        section = self.section()
        self.assertEqual(len(section), 39)  # heading, omission note, 37 rows; with the closing blank line the block is the 40-line cap
        self.assertIn("older cycle(s) omitted", section[1])
        self.assertTrue(all(len(l) < 260 for l in section[2:]), max(len(l) for l in section))  # detail capped at 100 chars

    def test_two_failures_in_one_second_stay_distinct_and_both_resolve(self):
        self.add_failure_rows([self.base_row(event_id="a1", kind="ci_checks_failed", stage="checks", checks=[{"name": "t"}]),
                               self.base_row(event_id="b2", kind="ci_checks_failed", stage="checks", checks=[{"name": "t"}])])
        self.change("scripts/fix.py", "print(2)\n")
        self.land(expect=0)
        self.assertEqual(sorted(r["failure_event_id"] for r in self.resolutions()), ["a1", "b2"])

    def test_real_failure_rows_carry_an_event_id_and_pass_the_sweep_validator(self):
        (self.S / "tier0.fail").write_text("")
        self.land(expect=1)
        self.land("--retry-reason", "x", expect=1)
        self.assertEqual(len({e["event_id"] for e in self.failure_events()}), 2)
        sys.path.insert(0, str(ROOT / "scripts/ai/lib"))
        import rsi_sweep
        for line in (self.S / "deleg/outputs/aq-land/failure-events.jsonl").read_bytes().splitlines():
            self.assertIsNotNone(rsi_sweep._landing_failure_row(line), line)

    def test_a_reused_branch_name_inherits_nothing_from_an_old_pr_even_on_real_ancestors(self):
        # Codex 3: with REAL commits. An older PR's failure at an ancestor/equal head used to count when the checkpoint had no PR.
        base = self.g("rev-parse", "HEAD")
        self.change("scripts/second.py", "print(2)\n")
        self.g("checkout", "-q", "-b", "elsewhere", "main")
        self.change("scripts/elsewhere.py", "print(0)\n")
        stray = self.g("rev-parse", "HEAD")
        self.g("checkout", "-q", "feat/x")
        head = self.g("rev-parse", "HEAD")
        self.add_failure_rows([self.base_row(event_id="oldpr-eq", pr=5, head_sha=head),
                               self.base_row(event_id="oldpr-anc", pr=5, head_sha=base),
                               self.base_row(event_id="stray", pr=None, head_sha=stray)])
        self.land(expect=0)  # the equal-head tier0_failed row names PR 5: no guard stop
        self.assertEqual(self.resolutions(), [])
        self.assertNotIn("Landing cycles", self.pr_body())

    def test_a_pre_pr_failure_of_this_attempt_is_in_scope_once_the_pr_exists(self):
        (self.S / "tier0.fail").write_text("")
        self.land(expect=1)  # pr null: no PR yet
        (self.S / "tier0.fail").unlink()
        self.change("scripts/fix.py", "print(2)\n")
        self.land(expect=0)
        row, = self.resolutions()
        self.assertEqual((row["pr"], row["failure_kind"]), (77, "tier0_failed"))

    def test_an_invalid_utf8_journal_line_does_not_block_landing(self):
        self.add_failure_rows([b"\xff\xfe not json\n", json.dumps(self.base_row(event_id="ok1", head_sha="ef" * 20)).encode() + b"\n"])
        r = self.land(expect=0)
        self.assertIn("skipped 1 unreadable row(s)", r.stderr)

    def test_an_unreadable_journal_fails_the_guard_closed_but_a_missing_one_is_empty(self):
        # Codex 6: a directory where the journal should be is a read error, not an empty history.
        (self.S / "deleg/outputs/aq-land/failure-events.jsonl").mkdir(parents=True)
        line = self.stop_line(self.land(expect=1))
        self.assertIn("STOP retry", line)
        self.assertIn("failure history unreadable", line)
        r = self.land("--retry-reason", "journal known bad", expect=0)
        self.assertIn("proceeding on --retry-reason", r.stderr)
        self.assertIn("- history unavailable", "\n".join(self.section()))


def types_namespace(d):
    import types
    return types.SimpleNamespace(**d)


def _flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _flatten(t)
        else:
            yield t


def _run_one_test(test_name: str) -> tuple[str, bool, str]:
    import io
    suite = unittest.defaultTestLoader.loadTestsFromName(test_name, sys.modules["__main__"])
    buf = io.StringIO()
    res = unittest.TextTestRunner(stream=buf, verbosity=1).run(suite)
    return test_name, res.wasSuccessful(), buf.getvalue()


def _run_sharded():
    """Each test owns a private tempdir/bare origin and shares nothing, so the subprocess-heavy tests run in a
    dynamic process pool; serially they exceed the 120 s per-file CI limit (run-test-group.py). AQ_LAND_TEST_JOBS=1 runs serially."""
    import concurrent.futures
    import time

    jobs = int(os.environ.get("AQ_LAND_TEST_JOBS", "0")) or min(8, os.cpu_count() or 1)
    if jobs <= 1 or len(sys.argv) > 1:  # selectors and unittest flags need plain unittest semantics
        unittest.main()
    # Schedule DepFastLane first so multi-subTest methods never land at the tail of the pool.
    names = sorted(
        (t.id().removeprefix("__main__.") for t in _flatten(unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"]))),
        key=lambda n: (0 if n.startswith("DepFastLane.") else 1, n),
    )
    t0 = time.monotonic()
    failed: list[tuple[str, str]] = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=jobs) as pool:
        for name, ok, out in pool.map(_run_one_test, names):
            sys.stderr.write("." if ok else "F")
            sys.stderr.flush()
            if not ok:
                failed.append((name, out))
    dt = time.monotonic() - t0
    sys.stderr.write(f"\n----------------------------------------------------------------------\nRan {len(names)} tests in {dt:.3f}s\n\n")
    for _, out in failed:
        sys.stderr.write(out + "\n")
    sys.stderr.write("OK\n" if not failed else f"FAILED (failures={len(failed)})\n")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    _run_sharded()
