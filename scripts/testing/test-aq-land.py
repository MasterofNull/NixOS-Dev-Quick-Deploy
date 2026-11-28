#!/usr/bin/env python3
"""Tests for scripts/ai/aq-land with a local bare origin and stubbed gh, delegates, receipt tool and tier0 (no network).

Base, the shared stubs and DepFastLaneBase live here; the other classes are split across test-aq-land-*.py so that every file stays well
under the run-test-group.py per-file limit (each file runs serially; the group pool already uses the CPUs)."""
import fcntl
import json
import os
import pathlib
import subprocess
import sys
import tempfile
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
verdict = "REQUEST_CHANGES" if mode in ("negative", "cantrun", "finding", "prose", "bullet", "real", "mixed") else "PASS"
body = {"cantrun": "I am unable to proceed: every command timed out. Please check the status of the environment.\n",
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
open(out, "w").write(body + trailers)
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
elif cmd == "run rerun":
    st.setdefault("reruns", []).append(a[2])
    save()
elif a[0] == "api":
    if "required_status_checks" in a[1]:
        if st.get("required") is None:
            sys.exit(1)
        print(json.dumps({"contexts": st["required"], "strict": st.get("strict", False)}))
    else:
        print(json.dumps(st["jobs"][a[1].rsplit("/", 1)[1]]))
else:
    sys.exit(2)
'''

STUB_RECEIPT = r'''#!/usr/bin/env python3
import json, os, sys
S = os.environ["STUB_DIR"]
a = sys.argv[1:]
open(f"{S}/receipt.log", "a").write(" ".join(a) + "\n")
if a[0] == "mint":
    rid = a[a.index("--run-id") + 1]
    lane = rid.split("-")[0]
    json.dump({"run_id": rid, "reviewer_lane": "local-direct" if lane == "local" else lane, "reviewed_head_sha": a[a.index("--head") + 1]},
              open(a[a.index("--out") + 1], "w"))
elif a[0] == "verify":
    g = json.load(open(f"{S}/gh.json"))
    draft = g["prs"][0].get("draft")
    if draft:
        assert a[1:] == ["--require-revocation-check", "--pr", "77", "--head", a[-1]]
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
                    "AQ_LAND_WORKTREE_DIR": str(self.S / "wts"), "AQ_LAND_POLL_S": "0.05", "AQ_LAND_STALL_S": "2",
                    "AQ_LAND_REVIEW_TIMEOUT_S": "4", "AQ_LAND_CHECKS_TIMEOUT_S": "5", "AQ_LAND_LOCK_WAIT_S": "1"}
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
        self.land(expect=1)
        self.assertEqual(edits(), publication_edits)
        (self.S / "body.md").write_text(BODY.replace("- scope", "- scope corrected"))
        self.land(expect=1)
        self.assertEqual(len(edits()), len(publication_edits) + 1)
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


class StaleEvidence(Base):
    def test_main_moves_clean_merge_keeps_review(self):
        reviewed = self.g("rev-parse", "HEAD")
        self.cfg({"gemini": {"mode": "ok", "side": "main_moves"}})
        self.land(expect=0)
        self.assertEqual(len(self.calls("gemini")), 1)  # the clean merge of main did not cost a second review
        pushed = sh(self.S, "git", "--git-dir", str(self.origin), "rev-parse", "refs/heads/feat/x")
        self.assertNotEqual(pushed, reviewed)
        self.assertIn(f"Reviewed-head-sha: {reviewed}", self.pr_body())
        self.assertIn(f"--head {reviewed}", (self.S / "receipt.log").read_text())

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


class DepFastLaneBase(Base):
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


if __name__ == "__main__":
    unittest.main()
