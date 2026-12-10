#!/usr/bin/env python3
"""Lane wrapper tests: aq-delegate invocation shape, payload parity, reviewer guard,
aq-trading auth, tier0 --help. Uses stub codex/gemini binaries; makes no real agent calls."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
AQ_DELEGATE = REPO / "scripts/ai/aq-delegate"
DELEGATE_CODEX = REPO / "scripts/ai/delegate-to-codex"
DELEGATE_LOCAL = REPO / "scripts/ai/delegate-to-local"
AQ_TRADING = REPO / "scripts/ai/aq-trading"
TIER0 = REPO / "scripts/governance/tier0-validation-gate.sh"
FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


STUB = """#!/usr/bin/env bash
{ printf 'TTY_STDIN=%s\\n' "$([ -t 0 ] && echo yes || echo no)"; for a in "$@"; do printf 'ARG:%s\\n' "$a"; done; } > "$STUB_LOG"
"""


def make_env(tmp: Path) -> dict[str, str]:
    bindir = tmp / "bin"
    bindir.mkdir()
    for name in ("codex", "gemini", "qwen"):
        p = bindir / name
        p.write_text(STUB)
        p.chmod(0o755)
    home = tmp / "home"
    home.mkdir()
    env = dict(os.environ)
    env["PATH"] = f"{bindir}:{env['PATH']}"
    env["HOME"] = str(home)  # keep ~/.npm-global/bin real binaries out of lookup
    env["STUB_LOG"] = str(tmp / "argv.log")
    env.pop("HARNESS_GROUNDING_FILE", None)
    return env


def run(cmd: list[str], env: dict[str, str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL, **kw)


def argv_of(env: dict[str, str]) -> list[str]:
    lines = Path(env["STUB_LOG"]).read_text().splitlines()
    return [ln[4:] for ln in lines if ln.startswith("ARG:")]


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        env = make_env(tmp)
        src = AQ_DELEGATE.read_text()
        check("no undefined _invoke_agent call", "_invoke_agent" not in src)
        check("_invoke defined before first use",
              src.index("_invoke() {") < src.index('_invoke "$AGENT_BIN"'))

        # codex: non-interactive, read-only by default
        r = run([str(AQ_DELEGATE), "codex", "do the thing"], env)
        check("codex run rc=0", r.returncode == 0, r.stderr)
        a = argv_of(env)
        check("codex uses exec", a[:1] == ["exec"], str(a[:3]))
        check("codex -C repo root", "-C" in a and a[a.index("-C") + 1] == str(REPO))
        check("codex read-only sandbox", a[a.index("-s") + 1] == "read-only")
        check("codex stdin not a TTY", "TTY_STDIN=no" in Path(env["STUB_LOG"]).read_text())
        raw = Path(env["STUB_LOG"]).read_text()
        check("codex task carries grounding", "HARNESS GROUNDING" in raw and raw.rstrip().endswith("TASK: do the thing"))
        run([str(AQ_DELEGATE), "--auto-approve", "codex", "x"], env)
        a = argv_of(env)
        check("codex --auto-approve -> workspace-write", a[a.index("-s") + 1] == "workspace-write")

        # gemini: print + plan mode
        r = run([str(AQ_DELEGATE), "gemini", "review this"], env)
        check("gemini run rc=0", r.returncode == 0, r.stderr)
        a = argv_of(env)
        check("gemini -p prompt first", a[0] == "-p" and a[2:] == ["--mode", "plan"], str(a[:1] + a[2:]))
        run([str(AQ_DELEGATE), "--auto-approve", "gemini", "x"], env)
        a = argv_of(env)
        check("gemini --auto-approve -> accept-edits", a[-2:] == ["--mode", "accept-edits"])

        # --no-context passes the bare task
        run([str(AQ_DELEGATE), "--no-context", "codex", "bare task"], env)
        a = argv_of(env)
        check("--no-context codex bare task", a[-1] == "bare task" and "HARNESS" not in a[-1])
        r = run([str(AQ_DELEGATE), "--no-context", "--dry-run", "gemini", "bare task"], env)
        check("--no-context dry-run prints only task", r.stdout.strip() == "bare task")

        # payload parity: same grounding SSOT for remote lanes, reduced micro for local
        pc = run([str(AQ_DELEGATE), "--dry-run", "codex", "t"], env).stdout
        pg = run([str(AQ_DELEGATE), "--dry-run", "gemini", "t"], env).stdout
        pq = run([str(AQ_DELEGATE), "--dry-run", "qwen", "t"], env).stdout
        ssot = (REPO / "config/local-agent-grounding.md").read_text()
        micro = (REPO / "config/local-agent-grounding-micro.md").read_text().strip()
        # a line unique to the SSOT must appear in both remote lanes and not in local
        marker = next((ln for ln in ssot.splitlines() if ln.startswith("## ") and ln not in micro), "")
        check("remote lanes share grounding SSOT", bool(marker) and marker in pc and marker in pg, marker)
        check("local lane uses micro grounding", micro in pq and marker not in pq)
        check("local payload smaller than remote", len(pq) < len(pc))
        for lane, p in (("codex", pc), ("gemini", pg), ("qwen", pq)):
            check(f"{lane} payload has no stale 'grep/find' rule", "Use grep/find" not in p)
            check(f"{lane} payload has no hardcoded :8003 catalog", "UNIVERSAL TOOL CATALOG" not in p)

        # reviewer guard in delegate-to-codex (mirrors delegate-to-gemini)
        r = run([str(DELEGATE_CODEX), "--role", "reviewer", "--mode", "edit", "--prompt", "x"], env)
        check("codex reviewer+edit refused", r.returncode != 0 and "reviewer must be read-only" in (r.stdout + r.stderr),
              (r.stdout + r.stderr)[-200:])
        r = run([str(DELEGATE_CODEX), "--role", "implement", "--mode", "edit", "--print-argv", "--prompt", "x"], env)
        check("codex implement+edit not blocked by guard", "reviewer must be read-only" not in (r.stdout + r.stderr))

        # delegate-to-local wires the compact skill projection (static)
        dl = DELEGATE_LOCAL.read_text()
        check("delegate-to-local injects skill projection",
              "local_skill_projection" in dl and "select_local_skills" in dl and "AQ_LOCAL_SKILLS" in dl)

        # aq-trading sends X-API-Key and fails clearly on 401
        seen: dict[str, str | None] = {}
        paths: list[str] = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                seen["key"] = self.headers.get("X-API-Key")
                paths.append(self.path)
                if seen["key"] != "secret-test-key":
                    self.send_response(401)
                    self.end_headers()
                    self.wfile.write(b'{"error":"unauthorized"}')
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"tools": [{"name": "t1", "description": "d", "endpoint": "/e"}]}).encode())

            def log_message(self, format, *args):  # silence
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        tenv = dict(env, HYBRID_HOST="127.0.0.1", HYBRID_PORT=str(srv.server_port),
                    HYBRID_COORDINATOR_URL=f"http://127.0.0.1:{srv.server_port}")
        keyfile = tmp / "key"
        keyfile.write_text("secret-test-key\n")
        r = run([str(AQ_TRADING), "--tools"], dict(tenv, HYBRID_API_KEY="", HYBRID_API_KEY_FILE=str(keyfile)))
        check("aq-trading --tools OK with key file", r.returncode == 0 and "t1" in r.stdout, r.stderr)
        check("aq-trading output never prints key", "secret-test-key" not in r.stdout + r.stderr)
        r = run([str(AQ_TRADING), "--tools"], dict(tenv, HYBRID_API_KEY="wrong", HYBRID_API_KEY_FILE=str(tmp / "none")))
        check("aq-trading 401 -> clear message, no traceback",
              r.returncode == 1 and "HTTP 401" in r.stderr and "Traceback" not in r.stderr + r.stdout, r.stderr)
        r = run([str(AQ_TRADING), "--tools"], dict(tenv, HYBRID_API_KEY="", HYBRID_API_KEY_FILE=str(tmp / "none")))
        check("aq-trading 401 without key says no key found", "no API key found" in r.stderr, r.stderr)
        # injection: CLI input with newline / `url =` must not reach the curl config or the destination
        kenv = dict(tenv, HYBRID_API_KEY="", HYBRID_API_KEY_FILE=str(keyfile))
        paths.clear()
        for label, argv in (
            ("ticker", ["AAPL\nurl = http://127.0.0.1:1/evil"]),
            ("ticker flag-like", ["AAPL", "--analysts", "market\nurl = http://127.0.0.1:1/evil"]),
            ("ticker query chars", ["AAPL&limit=9999"]),
            ("rounds", ["AAPL", "--rounds", "1\nurl = http://127.0.0.1:1/evil"]),
        ):
            r = run([str(AQ_TRADING), *argv], kenv)
            check(f"aq-trading rejects malicious {label}", r.returncode == 1 and "invalid" in r.stderr, r.stderr)
        check("aq-trading malicious args sent no request", paths == [], str(paths))
        kbad = tmp / "badkey"
        kbad.write_text("k\nurl = http://127.0.0.1:1/evil\n")
        r = run([str(AQ_TRADING), "--tools"], dict(tenv, HYBRID_API_KEY="k\nurl = http://127.0.0.1:1/evil", HYBRID_API_KEY_FILE=str(tmp / "none")))
        check("aq-trading rejects key with line break", r.returncode == 1 and "line break" in r.stderr, r.stderr)
        r = run([str(AQ_TRADING), "AAPL", "--history"], kenv)
        check("aq-trading valid ticker queries encoded path", any(x.startswith("/trading/history?ticker=AAPL&limit=10") for x in paths), str(paths))
        paths.clear()
        r = run([str(AQ_TRADING), "^GSPC", "--history"], kenv)
        check("aq-trading accepts a leading ^ index ticker (encoded)", any(x.lower().startswith("/trading/history?ticker=%5egspc&") for x in paths), r.stderr + str(paths))
        r = run([str(AQ_TRADING), "^^GSPC", "--history"], kenv)
        check("aq-trading rejects a double leading ^", r.returncode == 1 and "invalid" in r.stderr, r.stderr)
        srv.shutdown()


        # aq-collab-round: codex reviewer is read-only; final message imported as codex.md
        loader = importlib.machinery.SourceFileLoader("aq_collab_round_t", str(REPO / "scripts/ai/aq-collab-round"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None and spec.loader is not None
        cr: Any = importlib.util.module_from_spec(spec)
        loader.exec_module(cr)
        rd = tmp / "round"
        rd.mkdir()
        (rd / ".round-prompt.txt").write_text("drafting round")
        pf = rd / ".round-prompt.txt"
        captured: dict = {}

        class FakeProc:
            returncode = 0

            def __init__(self, cmd, **kw):
                captured["cmd"] = cmd

            def communicate(self, timeout=None):
                return "[x] Delegating task: codex-test-1\n", ""

        real_popen = cr.subprocess.Popen
        cr.subprocess.Popen = FakeProc
        try:
            tid = cr._dispatch_process("codex", pf, 60)
        finally:
            cr.subprocess.Popen = real_popen
        cmd = captured.get("cmd", [])
        check("collab codex dispatch returns task id", tid == "codex-test-1", tid)
        check("collab codex dispatch is safe+reviewer, no edit",
              "edit" not in cmd and cmd[cmd.index("--mode") + 1] == "safe" and cmd[cmd.index("--role") + 1] == "reviewer", str(cmd))
        check("collab codex dispatch passes bare --last-message (wrapper allocates the path)",
              "--last-message" in cmd and (cmd.index("--last-message") + 1 == len(cmd) or cmd[cmd.index("--last-message") + 1].startswith("--")), str(cmd))

        # delegate-to-codex: caller never chooses the output path; the wrapper allocates outputs/<id>.last-message.txt
        stub2 = tmp / "codex-lm"
        stub2.write_text("#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > \"$STUB_LOG\"\n"
                         "while [ $# -gt 0 ]; do case \"$1\" in --output-last-message|-o) printf 'CODEX REVIEW BODY\\n' > \"$2\"; shift;; esac; shift; done\n")
        stub2.chmod(0o755)
        penv = dict(env, CODEX_BIN=str(stub2))
        r = run([str(DELEGATE_CODEX), "--print-argv", "--role", "reviewer", "--mode", "safe",
                 "--last-message", "--prompt", "p"], penv)
        pargv = r.stdout.splitlines()
        lm_arg = pargv[pargv.index("--output-last-message") + 1] if "--output-last-message" in pargv else ""
        check("delegate-to-codex reviewer argv: -s read-only + wrapper-allocated --output-last-message",
              "-s" in pargv and pargv[pargv.index("-s") + 1] == "read-only"
              and lm_arg.endswith("/outputs/<task-id>.last-message.txt")
              and "--dangerously-bypass-approvals-and-sandbox" not in pargv, r.stdout + r.stderr)
        # a caller-supplied path is not accepted as a destination: the next token is the prompt flag, not an output file
        victim = tmp / "victim.txt"
        victim.write_text("keep")
        r = run([str(DELEGATE_CODEX), "--print-argv", "--role", "reviewer", "--mode", "safe",
                 "--last-message", str(victim), "--prompt", "p"], penv)
        check("delegate-to-codex rejects a caller-chosen last-message path and leaves the file alone",
              r.returncode != 0 and "Unknown option" in (r.stdout + r.stderr) and victim.read_text() == "keep", r.stdout + r.stderr)
        # run the stub against an allocated path (skip the leading binary path line)
        outs = tmp / "outputs"
        outs.mkdir(exist_ok=True)
        lm = outs / f"codex-test-1{cr.CODEX_LAST_MESSAGE_SUFFIX}"
        pargv = [x if x != lm_arg else str(lm) for x in pargv]
        subprocess.run(pargv, env=penv, capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
        check("stub codex wrote last message", lm.exists() and "CODEX REVIEW BODY" in lm.read_text())
        cr.OUTPUTS = outs

        # collect imports the content as codex.md once the dispatch is terminal
        (rd / ".round-dispatch.json").write_text(json.dumps({"dispatch": {"codex": "codex-test-1"}}))
        cr._delegation_record = lambda task_id: {"id": task_id, "agent": "codex", "status": "running"}
        check("collect waits for terminal dispatch", cr._extract_codex_contribution(rd).startswith("not-terminal"))
        cr._delegation_record = lambda task_id: {"id": task_id, "agent": "codex", "status": "done"}
        res = cr._extract_codex_contribution(rd)
        check("collect records codex.md", res == "recorded" and "CODEX REVIEW BODY" in (rd / "codex.md").read_text(), res)
        check("collect wrote import receipt", (rd / ".codex.import.json").exists())
        check("collect idempotent", cr._extract_codex_contribution(rd) == "present")

        # tier0 --help exits 0 without running the gate
        r = run([str(TIER0), "--help"], env)
        check("tier0 --help rc=0 with usage", r.returncode == 0 and "Usage:" in r.stdout, r.stderr)

    print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
