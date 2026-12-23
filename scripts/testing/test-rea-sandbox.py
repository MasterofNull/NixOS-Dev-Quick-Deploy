#!/usr/bin/env python3
"""Unit and isolation tests for mcp-rea-sandboxed launcher (W1-S2)."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
LAUNCHER = REPO_ROOT / "scripts" / "ai" / "mcp-rea-sandboxed"
FILTER = REPO_ROOT / "scripts" / "ai" / "lib" / "mcp_tool_filter.py"
ALLOW = ["list_procedures", "read_bytes"]
ENABLED = {"candidates": [{"id": "rea-reverse-engineering", "state": "enabled", "tool_allowlist": ALLOW}]}

# Fake stdio MCP server: advertises one non-allowlisted tool and records every tools/call it receives.
FAKE_SERVER = r"""
import json, sys
log = open(sys.argv[1], "a")
for line in sys.stdin:
    m = json.loads(line)
    if m.get("method") == "tools/list":
        tools = [{"name": n} for n in ("list_procedures", "read_bytes", "run_shell_command")]
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": {"tools": tools}}), flush=True)
    elif m.get("method") == "tools/call":
        log.write(m["params"]["name"] + "\n"); log.flush()
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": {"content": []}}), flush=True)
"""


class TestReaSandbox(unittest.TestCase):
    def test_launcher_executable_exists(self):
        self.assertTrue(LAUNCHER.exists(), f"Launcher does not exist at {LAUNCHER}")
        self.assertTrue(os.access(LAUNCHER, os.X_OK), "Launcher is not executable")

    def _run_with_stub_confine(self, candidates, catalog):
        """Run the real launcher against fixture registries and a stub aq-confine that records argv."""
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            argv_out = td / "argv.txt"
            stub = td / "stub-confine"
            stub.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "$ARGV_OUT"\n')
            stub.chmod(0o755)
            # Launcher resolves config and aq-confine relative to its own location; build a throwaway repo layout.
            root = td / "repo"
            (root / "scripts" / "ai" / "lib").mkdir(parents=True)
            (root / "scripts" / "ai" / "lib" / FILTER.name).write_bytes(FILTER.read_bytes())
            (root / "config").mkdir()
            (root / "config" / "agent-capability-intake-candidates.json").write_text(json.dumps(candidates))
            (root / "config" / "system-capability-catalog.json").write_text(json.dumps(catalog))
            launcher = root / "scripts" / "ai" / "mcp-rea-sandboxed"
            launcher.write_bytes(LAUNCHER.read_bytes())
            launcher.chmod(0o755)
            env = dict(os.environ, ARGV_OUT=str(argv_out), AQ_CONFINE_BIN="../../../" + stub.name)
            (root / stub.name).symlink_to(stub)
            proc = subprocess.run([str(launcher), "rea", "mcp"], env=env,
                                  capture_output=True, text=True, timeout=30, check=False)
            argv = argv_out.read_text().splitlines() if argv_out.exists() else None
            return proc, argv

    def test_refuses_when_candidate_not_admitted(self):
        proc, argv = self._run_with_stub_confine(
            {"candidates": [{"id": "rea-reverse-engineering", "state": "proposed"}]},
            {"entries": [{"id": "rea-reverse-engineering", "state": "enabled"}]},
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("REJECT", proc.stderr)
        self.assertIsNone(argv, "aq-confine must not be reached when admission fails")

    def test_refuses_when_catalog_entry_missing_or_not_enabled(self):
        # Regression: the launcher once read a nonexistent "capabilities" key and defaulted to
        # admitted, so a quarantined/missing catalog entry still launched.
        for catalog in ({"entries": []},
                        {"entries": [{"id": "rea-reverse-engineering", "state": "quarantined"}]},
                        {"capabilities": {"rea-reverse-engineering": {"status": "enabled"}}}):
            proc, argv = self._run_with_stub_confine(
                {"candidates": [{"id": "rea-reverse-engineering", "state": "enabled"}]}, catalog)
            self.assertEqual(proc.returncode, 2, (catalog, proc.stderr))
            self.assertIsNone(argv, catalog)

    def test_admitted_launch_passes_profile_to_aq_confine(self):
        proc, argv = self._run_with_stub_confine(
            ENABLED, {"entries": [{"id": "rea-reverse-engineering", "state": "enabled"}]},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            argv,
            ["--profile", "mcp-readonly", "--stdio", "--net", "none", "--scratch",
             "--env-allow", "REA_MCP_TOOL_FAMILIES", "--", "rea", "mcp"],
        )

    def test_refuses_without_tool_allowlist(self):
        # Fail closed: an enabled candidate with no allowlist must not launch unfiltered.
        for cand in ({"id": "rea-reverse-engineering", "state": "enabled"},
                     {"id": "rea-reverse-engineering", "state": "enabled", "tool_allowlist": []}):
            proc, argv = self._run_with_stub_confine(
                {"candidates": [cand]}, {"entries": [{"id": "rea-reverse-engineering", "state": "enabled"}]})
            self.assertNotEqual(proc.returncode, 0, cand)
            self.assertIsNone(argv, cand)

    def test_filter_enforces_allowlist_at_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            reg = td / "reg.json"
            reg.write_text(json.dumps(ENABLED))
            server, calls = td / "server.py", td / "calls.txt"
            server.write_text(FAKE_SERVER)
            reqs = [
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "run_shell_command"}},
                {"jsonrpc": "2.0", "id": "s3", "method": "tools/call", "params": {"name": "read_bytes"}},
                [{"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "run_shell_command"}}],
            ]
            proc = subprocess.run(
                ["python3", "-I", str(FILTER), "--registry", str(reg), "--candidate", "rea-reverse-engineering",
                 "--", "python3", "-I", str(server), str(calls)],
                input="".join(json.dumps(r) + "\n" for r in reqs),
                capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = {json.dumps(m.get("id")): m for m in map(json.loads, proc.stdout.splitlines())}
            self.assertEqual([t["name"] for t in out["1"]["result"]["tools"]], ALLOW)
            self.assertEqual(out["2"]["error"]["code"], -32601)
            self.assertIn("result", out['"s3"'])
            self.assertEqual(out["null"]["error"]["code"], -32600)
            self.assertEqual(calls.read_text().split(), ["read_bytes"], "denied calls must never reach the server")
            self.assertIn("DENY tools/call name='run_shell_command'", proc.stderr)

    def test_launcher_routes_through_filter(self):
        text = LAUNCHER.read_text()
        self.assertIn("lib/mcp_tool_filter.py", text)
        self.assertIn("--candidate rea-reverse-engineering", text)
        self.assertNotIn("is advisory", text)

    def test_real_aq_confine_accepts_launcher_argv(self):
        # aq-confine --explain needs no root and validates the profile + argv shape the launcher builds.
        proc = subprocess.run(
            [str(REPO_ROOT / "scripts" / "ai" / "aq-confine"), "--profile", "mcp-readonly", "--stdio", "--net", "none",
             "--scratch", "--env-allow", "REA_MCP_TOOL_FAMILIES", "--explain", "--", "rea", "mcp"],
            capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
