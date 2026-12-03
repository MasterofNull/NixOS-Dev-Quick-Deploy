#!/usr/bin/env python3
"""Tests for Slice S2-FINDINGS: durable findings checkpoints & verbatim resume-brief."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
LIB = REPO / "scripts/ai/lib"
CLI = REPO / "scripts/ai/aq-ledger"
SKILL = REPO / ".agent/skills/slice-authoring/SKILL.md"
sys.path.insert(0, str(LIB))

import work_ledger as wl  # noqa: E402


class FindingsCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="aq-s2-findings-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "delegation"
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(wl.WINDOW_ENV, None)

    def run_cli(self, *args: str, rc: int = 0) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [str(CLI), "--delegation-dir", str(self.root), *args],
            capture_output=True,
            text=True,
            timeout=60,
            env={**os.environ, "AQ_USAGE_TELEMETRY": "0"},
        )
        self.assertEqual(result.returncode, rc, f"{args}: {result.stdout}{result.stderr}")
        return result


class FindingsLibraryTest(FindingsCase):
    def test_schema_validation_and_modes(self) -> None:
        self.assertEqual(wl.FINDING_KINDS, ("root_cause", "fix", "test", "fact"))
        old = os.umask(0)
        try:
            for kind in wl.FINDING_KINDS:
                rec = wl.append_finding(
                    "d-valid",
                    kind,
                    f"verified {kind} fact",
                    evidence_ref="scripts/ai/lib/work_ledger.py:450",
                    command="python3 -m py_compile scripts/ai/lib/work_ledger.py",
                    outcome="pass",
                    commit_sha="deadbeef" if kind == "fix" else None,
                    delegation_dir=self.root,
                )
                self.assertEqual(rec["schema"], 1)
                self.assertEqual(rec["kind"], kind)
        finally:
            os.umask(old)

        fpath = wl.findings_path("d-valid", self.root)
        self.assertEqual(fpath, self.root / "findings" / "d-valid.jsonl")
        self.assertEqual(stat.S_IMODE(fpath.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(fpath.stat().st_mode), 0o600)

        findings, torn = wl.read_findings("d-valid", self.root)
        self.assertFalse(torn)
        self.assertEqual(len(findings), 4)
        self.assertEqual([f["kind"] for f in findings], list(wl.FINDING_KINDS))

    def test_invalid_inputs_refused_without_side_effects(self) -> None:
        for bad_id in ("", "../escape", "a/b", ".hidden"):
            with self.subTest(bad_id=bad_id), self.assertRaises(wl.LedgerError):
                wl.append_finding(bad_id, "fact", "x", delegation_dir=self.root)
        for bad_kind in ("", "guess", "plan"):
            with self.subTest(bad_kind=bad_kind), self.assertRaises(wl.LedgerError):
                wl.append_finding("d1", bad_kind, "x", delegation_dir=self.root)
        for bad_fact in ("", "   ", "\n\t"):
            with self.subTest(bad_fact=bad_fact), self.assertRaises(wl.LedgerError):
                wl.append_finding("d1", "fact", bad_fact, delegation_dir=self.root)
        self.assertFalse(self.root.exists())

    def test_read_missing_and_torn_tail_tolerance(self) -> None:
        self.assertEqual(wl.read_findings("absent", self.root), ([], False))

        wl.append_finding("d-torn", "root_cause", "root cause line", delegation_dir=self.root)
        fpath = wl.findings_path("d-torn", self.root)
        valid_bytes = fpath.read_bytes()

        for fragment in (b'{"schema":1,"kind":"test"', b'{"schema":1}\n'):
            with self.subTest(fragment=fragment):
                fpath.write_bytes(valid_bytes + fragment)
                items, torn = wl.read_findings("d-torn", self.root)
                self.assertTrue(torn)
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["fact"], "root cause line")

        # Appending after a torn tail quarantines it cleanly without losing prior or new findings.
        fpath.write_bytes(valid_bytes + b'{"schema":1,"kind":"broken')
        wl.append_finding("d-torn", "fix", "quarantined cleanly", delegation_dir=self.root)
        items, torn = wl.read_findings("d-torn", self.root)
        self.assertFalse(torn)
        self.assertEqual([i["fact"] for i in items], ["root cause line", "quarantined cleanly"])
        self.assertTrue(Path(f"{fpath}.torn").is_file())

    def test_append_finding_never_mutates_ledger_file(self) -> None:
        wl.append_event("d-imm", "init", delegation_dir=self.root, lane="claude", role="implementer", task="fix bug")
        lpath = wl.ledger_path("d-imm", self.root)
        before = (lpath.read_bytes(), lpath.stat().st_mtime_ns)

        wl.append_finding("d-imm", "root_cause", "env var ignored", delegation_dir=self.root)
        wl.append_finding("d-imm", "test", "unit test passes", outcome="pass", delegation_dir=self.root)

        after = (lpath.read_bytes(), lpath.stat().st_mtime_ns)
        self.assertEqual(before, after)
        self.assertEqual(wl.reduce_ledger_file(lpath)["event_count"], 1)


class AcceptanceJ3CliTest(FindingsCase):
    def test_j3_interrupted_confirm_resume_brief_verbatim(self) -> None:
        dispatch_id = "claude-20261201-120000-j3test"
        fpath = wl.findings_path(dispatch_id, self.root)
        self.run_cli(
            "init",
            "--id", dispatch_id,
            "--lane", "claude",
            "--role", "implementer",
            "--task", "fix S2 findings persistence",
            "--worktree", "/tmp/wt-j3",
            "--branch", "feat/j3",
            "--findings-path", str(fpath),
            "--resume-policy", "confirm",
        )
        rc_fact = "dispatch_measured skipped findings suffix when appended after preflight"
        test_fact = "Ran 41 tests in 25.607s - OK"
        self.run_cli(
            "finding",
            "--id", dispatch_id,
            "--kind", "root_cause",
            "--fact", rc_fact,
            "--evidence-ref", "scripts/ai/delegate-to-local:441",
        )
        self.run_cli(
            "finding",
            "--id", dispatch_id,
            "--kind", "test",
            "--fact", test_fact,
            "--command", "python3 scripts/testing/test-work-ledger.py",
            "--outcome", "pass",
        )
        self.run_cli("status", "--id", dispatch_id, "--status", "interrupted", "--reason", "killed-mid-task")

        listed = json.loads(self.run_cli("findings", dispatch_id, "--json").stdout)
        self.assertEqual(len(listed["findings"]), 2)
        self.assertFalse(listed["torn_tail"])
        text_list = self.run_cli("findings", dispatch_id).stdout
        self.assertIn(rc_fact, text_list)
        self.assertIn(test_fact, text_list)

        brief = self.run_cli("resume-brief", dispatch_id).stdout
        for expected in (
            f"dispatch_id: {dispatch_id}",
            "status: interrupted",
            "resume_policy: confirm",
            "lane: claude",
            "role: implementer",
            "task: fix S2 findings persistence",
            "worktree: /tmp/wt-j3",
            "branch: feat/j3",
            f"findings_path: {fpath}",
            "kind=root_cause",
            rc_fact,
            "evidence_ref: scripts/ai/delegate-to-local:441",
            "kind=test",
            test_fact,
            "command: python3 scripts/testing/test-work-ledger.py",
            "outcome: pass",
            "Verify these recorded facts; do not re-derive them from scratch.",
        ):
            self.assertIn(expected, brief)

        brief_json = json.loads(self.run_cli("resume-brief", dispatch_id, "--json").stdout)
        self.assertEqual(brief_json["entry"]["resume_policy"], "confirm")
        self.assertEqual(len(brief_json["findings"]), 2)
        self.assertEqual(brief_json["brief"], brief.rstrip("\n"))

        self.run_cli("resume-brief", "missing-id", rc=2)


class WrapperAndSkillWiringTest(unittest.TestCase):
    def test_wrappers_and_skill_static_contract(self) -> None:
        for lane in ("codex", "gemini", "local", "claude"):
            text = (REPO / f"scripts/ai/delegate-to-{lane}").read_text(encoding="utf-8")
            with self.subTest(lane=lane):
                self.assertIn("--findings-path", text)
                self.assertIn("aq-ledger finding", text)
                self.assertIn("DURABLE FINDINGS CHECKPOINT", text)

        skill_text = SKILL.read_text(encoding="utf-8")
        self.assertIn("ledger_path:", skill_text)
        self.assertIn("findings_path:", skill_text)
        self.assertIn("aq-ledger finding", skill_text)
        self.assertIn("append as you go", skill_text.lower())

    def test_all_four_wrappers_wire_findings_path_and_prompt_block(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="aq-s2-wrappers-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        shutil.copytree(
            REPO / "scripts/ai",
            root / "scripts/ai",
            symlinks=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        (root / "config").mkdir()
        shutil.copy2(REPO / "config/remote-lane-egress.json", root / "config")
        shutil.copy2(REPO / "config/model-coordinator.json", root / "config")
        delegation = root / ".agents/delegation"
        (delegation / "outputs").mkdir(parents=True)

        argv_out = root / "captured_argv.json"
        stub = root / "stub-provider"
        stub.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "with open(os.environ['STUB_ARGV_OUT'], 'w', encoding='utf-8') as fh:\n"
            "    json.dump(sys.argv[1:], fh)\n"
            "print('stub-ok ' * 80)\n",
            encoding="utf-8",
        )
        stub.chmod(0o755)

        bin_dir = root / "bin"
        bin_dir.mkdir()
        py_shim = bin_dir / "python3"
        py_shim.write_text(
            "#!/bin/sh\n"
            'case "$1" in\n'
            "  */local_preflight.py) exit 0 ;;\n"
            "  */dispatch.py)\n"
            '    prompt=""\n'
            '    while [ "$#" -gt 0 ]; do\n'
            '      case "$1" in --task-id) task="$2" ;; --output) output="$2" ;; --prompt) prompt="$2" ;; esac\n'
            "      shift\n"
            "    done\n"
            '    "$REAL_PYTHON" -c "import json, os, sys; open(os.environ[\'STUB_ARGV_OUT\'], \'w\').write(json.dumps([sys.argv[1]]))" "$prompt"\n'
            '    printf "stub-ok\\n" > "$output"\n'
            '    printf \'{"id":"%s","status":"done"}\\n\' "$task" >> "$AQ_DELEGATION_DIR/registry.jsonl"\n'
            "    exit 0 ;;\n"
            "esac\n"
            'exec "$REAL_PYTHON" "$@"\n',
            encoding="utf-8",
        )
        py_shim.chmod(0o755)

        drop = ("GIT_", "DELEGATE_", "AQ_")
        base_env = {
            **{k: v for k, v in os.environ.items() if not k.startswith(drop)},
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "REAL_PYTHON": sys.executable,
            "HOME": str(root),
            "AQ_DELEGATION_DIR": str(delegation),
            "AQ_ALLOW_VOLATILE_DIR": "1",
            "AQ_USAGE_TELEMETRY": "0",
            "HYBRID_COORDINATOR_URL": "http://127.0.0.1:9",
            "A2A_BUDGET_BYPASS": "1",
            "DELEGATE_CODEX_IGNORE_COOLDOWN": "1",
            "CODEX_BIN": str(stub),
            "GEMINI_BIN": str(stub),
            "CLAUDE_BIN": str(stub),
            "STUB_ARGV_OUT": str(argv_out),
        }

        lane_args: dict[str, tuple[str, ...]] = {
            "codex": ("--shared", "--wait", "--prompt", "check findings"),
            "gemini": ("--wait", "--prompt", "check findings"),
            "claude": ("--wait", "--prompt", "check findings"),
            "local": ("--mode", "hybrid", "--no-consult", "--ignore-power-gate", "--wait", "--prompt", "check findings"),
        }
        for lane, args in lane_args.items():
            with self.subTest(lane=lane):
                shutil.rmtree(delegation / "ledger", ignore_errors=True)
                (delegation / "registry.jsonl").unlink(missing_ok=True)
                argv_out.unlink(missing_ok=True)
                proc = subprocess.run(
                    [str(root / f"scripts/ai/delegate-to-{lane}"), *args],
                    cwd=root,
                    env=base_env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                entries = wl.list_entries(delegation)
                self.assertEqual(len(entries), 1, entries)
                entry = entries[0]
                expected_findings = str(delegation / "findings" / f"{entry['id']}.jsonl")
                expected_ledger = str(delegation / "ledger" / f"{entry['id']}.jsonl")
                self.assertEqual(entry["findings_path"], expected_findings)

                deadline = time.monotonic() + 10
                while not argv_out.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                argv: list[str] = json.loads(argv_out.read_text(encoding="utf-8"))
                if lane in ("gemini", "claude"):
                    delivered = argv[argv.index("-p") + 1]
                else:
                    delivered = argv[-1]
                self.assertIn("DURABLE FINDINGS CHECKPOINT", delivered)
                self.assertIn(expected_ledger, delivered)
                self.assertIn(expected_findings, delivered)
                self.assertIn(f"aq-ledger finding --id {entry['id']}", delivered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
