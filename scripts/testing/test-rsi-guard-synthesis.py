#!/usr/bin/env python3
"""Tests for aq-guard-fast and aq-rsi synthesize-guard + auto-archive."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
GUARD_FAST = REPO_ROOT / "scripts" / "governance" / "aq-guard-fast"
AQ_RSI = REPO_ROOT / "scripts" / "ai" / "aq-rsi"

DIAG_RE = re.compile(r"^(FAIL|WARN) \| .+:\d+ \| [a-z0-9_/-]+ \| .+ \| Fix: .+$")


def _run(cmd: list[str], env: dict[str, str] | None = None) -> tuple[subprocess.CompletedProcess[str], float]:
    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, env=env)
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    return proc, elapsed_ms


def test_guard_fast_clean_and_poisoned() -> None:
    with tempfile.TemporaryDirectory(prefix="aq-guard-fast-test-") as td:
        tmp = Path(td)

        # Clean files
        clean_py = tmp / "clean.py"
        clean_py.write_text(
            "from pathlib import Path\n"
            "import subprocess\n\n"
            "def handle_read(request, base: Path) -> str:\n"
            "    target = (base / request).resolve()\n"
            "    assert target.is_relative_to(base.resolve())\n"
            "    with open(target, encoding='utf-8') as fh:\n"
            "        return fh.read()\n\n"
            "def run_safe() -> None:\n"
            "    subprocess.run(['echo', 'ok'], check=True)\n",
            encoding="utf-8",
        )
        clean_js = tmp / "clean.js"
        clean_js.write_text(
            "function render(el, name) {\n"
            "  el.innerHTML = '';\n"
            "  el.textContent = name;\n"
            "}\n",
            encoding="utf-8",
        )
        clean_sh = tmp / "clean.sh"
        clean_sh.write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "mv old.txt .agent/archive/20261224-old.txt\n",
            encoding="utf-8",
        )

        for path in (clean_py, clean_js, clean_sh):
            proc, ms = _run([str(GUARD_FAST), str(path)])
            assert proc.returncode == 0, f"expected clean pass for {path.name}, got {proc.returncode}: {proc.stdout} {proc.stderr}"
            assert ms < 500.0, f"aq-guard-fast took {ms:.1f}ms (>500ms) on {path.name}"
            assert "PASS |" in proc.stdout, f"expected PASS banner: {proc.stdout}"

        # Poisoned Python
        bad_py = tmp / "poisoned_handler.py"
        fixture_path_lit = "/run/" + "secrets/api_key"
        bad_py.write_text(
            "import subprocess\n\n"
            "def handle_download(request):\n"
            "    subprocess.run('ls ' + request, shell=True)\n"
            "    eval('1 + 1')\n"
            f"    key_path = '{fixture_path_lit}'\n"
            "    with open(request) as fh:\n"
            "        return fh.read() + key_path\n",
            encoding="utf-8",
        )
        proc, ms = _run([str(GUARD_FAST), str(bad_py)])
        assert proc.returncode == 1, f"expected FAIL on poisoned Python, got {proc.returncode}: {proc.stdout}"
        assert ms < 500.0, f"aq-guard-fast took {ms:.1f}ms (>500ms) on poisoned Python"
        fail_lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("FAIL |")]
        assert len(fail_lines) == 4, f"expected 4 FAIL diagnostics, got {len(fail_lines)}:\n{proc.stdout}"
        for ln in fail_lines:
            assert DIAG_RE.match(ln), f"diagnostic does not match File:Line | Rule | Fix format: {ln}"
        rules = {ln.split(" | ")[2] for ln in fail_lines}
        assert rules == {
            "py/subprocess-shell-true",
            "py/eval-exec",
            "py/hardcoded-secret-path",
            "py/unguarded-open-in-handler",
        }, f"unexpected rules: {rules}"

        # God-file warning (>250KB)
        god_py = tmp / "god_file.py"
        god_py.write_text("# padding\n" * 30000, encoding="utf-8")
        proc, ms = _run([str(GUARD_FAST), str(god_py)])
        assert proc.returncode == 0, f"god-file should warn (exit 0), got {proc.returncode}: {proc.stdout}"
        assert ms < 500.0, f"aq-guard-fast took {ms:.1f}ms (>500ms) on god file"
        warn_lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("WARN |")]
        assert len(warn_lines) == 1 and "py/god-file" in warn_lines[0], f"expected god-file WARN: {proc.stdout}"
        assert DIAG_RE.match(warn_lines[0]), f"WARN format mismatch: {warn_lines[0]}"

        # Poisoned JS
        bad_js = tmp / "poisoned.js"
        bad_js.write_text("function show(el, user) {\n  el.innerHTML = `<b>${user}</b>`;\n}\n", encoding="utf-8")
        proc, ms = _run([str(GUARD_FAST), str(bad_js)])
        assert proc.returncode == 1, f"expected FAIL on poisoned JS, got {proc.returncode}: {proc.stdout}"
        assert ms < 500.0, f"aq-guard-fast took {ms:.1f}ms (>500ms) on poisoned JS"
        assert any("js/unsafe-innerhtml" in ln and DIAG_RE.match(ln) for ln in proc.stdout.splitlines()), proc.stdout

        # Poisoned Bash
        bad_sh = tmp / "poisoned.sh"
        bad_sh.write_text(
            "#!/usr/bin/env bash\n"
            "git commit --no-verify -m 'oops'\n"
            "rm -rf /tmp/some-dir\n",
            encoding="utf-8",
        )
        proc, ms = _run([str(GUARD_FAST), str(bad_sh)])
        assert proc.returncode == 1, f"expected FAIL on poisoned Bash, got {proc.returncode}: {proc.stdout}"
        assert ms < 500.0, f"aq-guard-fast took {ms:.1f}ms (>500ms) on poisoned Bash"
        sh_lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("FAIL |")]
        assert len(sh_lines) == 2, f"expected 2 Bash FAIL diagnostics:\n{proc.stdout}"
        for ln in sh_lines:
            assert DIAG_RE.match(ln), f"Bash diagnostic format mismatch: {ln}"

    print("PASS: test_guard_fast_clean_and_poisoned")


def test_aq_rsi_help_and_synthesize_guard() -> None:
    proc, _ = _run([sys.executable, str(AQ_RSI), "--help"])
    assert proc.returncode == 0, f"aq-rsi --help failed: {proc.stderr}"
    assert "synthesize-guard" in proc.stdout, f"synthesize-guard missing from --help:\n{proc.stdout}"

    # 1. Semgrep YAML synthesis
    proc, _ = _run([
        sys.executable, str(AQ_RSI), "synthesize-guard",
        "--signature", "py/path-injection",
        "--kind", "semgrep",
        "--dry-run",
    ])
    assert proc.returncode == 0, f"semgrep synthesis failed: {proc.stderr}"
    parsed = yaml.safe_load(proc.stdout)
    assert isinstance(parsed, dict) and "rules" in parsed and len(parsed["rules"]) == 1, f"invalid semgrep YAML:\n{proc.stdout}"
    rule = parsed["rules"][0]
    assert rule["id"] == "ouros.py.path-injection", f"unexpected rule id: {rule}"
    assert "Fix:" in rule["message"], f"missing Fix hint in semgrep message: {rule['message']}"

    # 2. OPA Rego synthesis + live opa test validation
    proc, _ = _run([
        sys.executable, str(AQ_RSI), "synthesize-guard",
        "--signature", "py/path-injection",
        "--kind", "rego",
        "--dry-run",
    ])
    assert proc.returncode == 0, f"rego synthesis failed: {proc.stderr}"
    assert "package ouros.guards.path_injection" in proc.stdout
    assert "deny contains msg if" in proc.stdout
    opa = shutil.which("opa")
    if opa:
        with tempfile.TemporaryDirectory(prefix="aq-rsi-rego-test-") as td:
            rego_file = Path(td) / "path_injection.rego"
            rego_file.write_text(proc.stdout, encoding="utf-8")
            opa_proc, _ = _run([opa, "test", str(rego_file)])
            assert opa_proc.returncode == 0, f"opa test failed on synthesized Rego:\n{opa_proc.stdout}\n{opa_proc.stderr}"
            # Also check via aq-guard-fast
            gf_proc, _ = _run([str(GUARD_FAST), str(rego_file)])
            assert gf_proc.returncode == 0, f"aq-guard-fast failed on synthesized Rego:\n{gf_proc.stdout}"

    # 3. Tier0 Python check synthesis + self-test
    proc, _ = _run([
        sys.executable, str(AQ_RSI), "synthesize-guard",
        "--signature", "erofs-readwritepaths",
        "--kind", "tier0",
        "--dry-run",
    ])
    assert proc.returncode == 0, f"tier0 synthesis failed: {proc.stderr}"
    compile(proc.stdout, "synthesized_tier0.py", "exec")
    with tempfile.TemporaryDirectory(prefix="aq-rsi-tier0-test-") as td:
        t0_file = Path(td) / "check_erofs.py"
        t0_file.write_text(proc.stdout, encoding="utf-8")
        st_proc, _ = _run([sys.executable, str(t0_file), "--self-test"])
        assert st_proc.returncode == 0, f"synthesized tier0 --self-test failed: {st_proc.stdout} {st_proc.stderr}"

    # 4. --from-incident against isolated ledger
    with tempfile.TemporaryDirectory(prefix="aq-rsi-incident-test-") as td:
        env = dict(os.environ)
        env.pop("AQ_RUNTIME_DIR", None)
        env["RSI_RUNTIME_DIR"] = td
        ledger = Path(td) / "rsi-incidents.json"
        env["RSI_INCIDENTS_FILE"] = str(ledger)
        env["PRSI_INCIDENTS_FILE"] = str(ledger)
        env["RSI_STATE_DIR"] = td
        ledger.write_text(json.dumps({
            "version": 1,
            "incidents": {
                "inc-clear-1": {
                    "id": "inc-clear-1",
                    "status": "open",
                    "producer": "code-scanning",
                    "path": "server.py",
                    "error": "py/clear-text-logging-sensitive-data",
                    "root_fix": "redact tokens before logging",
                }
            },
        }), encoding="utf-8")
        proc, _ = _run([
            sys.executable, str(AQ_RSI), "synthesize-guard",
            "--from-incident", "inc-clear-1",
            "--kind", "semgrep",
            "--dry-run",
        ], env=env)
        assert proc.returncode == 0, f"--from-incident failed: {proc.stderr}"
        parsed = yaml.safe_load(proc.stdout)
        assert parsed["rules"][0]["id"] == "ouros.py.clear-text-logging", parsed

    print("PASS: test_aq_rsi_help_and_synthesize_guard")


def test_auto_archive_before_cap() -> None:
    with tempfile.TemporaryDirectory(prefix="aq-rsi-auto-archive-") as td:
        env = dict(os.environ)
        env["RSI_RUNTIME_DIR"] = td
        env["RSI_STATE_DIR"] = td
        env["RSI_INCIDENTS_FILE"] = str(Path(td) / "rsi-incidents.json")
        env["PRSI_INCIDENTS_FILE"] = str(Path(td) / "rsi-incidents.json")
        env["RSI_BACKLOG_FILE"] = str(Path(td) / "backlog.md")
        env["RSI_WORKAROUNDS_FILE"] = str(Path(td) / "workarounds.md")
        ledger = Path(td) / "rsi-incidents.json"
        incidents = {
            f"res-{i:04d}": {
                "id": f"res-{i:04d}",
                "status": "resolved",
                "resolved_at": "2026-12-24T00:00:00Z",
                "producer": "test",
                "path": "test.py",
                "error": f"err-{i}",
            }
            for i in range(155)
        }
        incidents["open-0001"] = {
            "id": "open-0001",
            "status": "open",
            "producer": "test",
            "path": "test.py",
            "error": "still-open",
        }
        ledger.write_text(json.dumps({"version": 1, "incidents": incidents}), encoding="utf-8")

        # Reporting a new incident triggers _maybe_auto_archive (>=150 resolved) first
        proc, _ = _run([
            sys.executable, str(AQ_RSI), "report", "new-failure",
            "--producer", "test", "--path", "test.py",
        ], env=env)
        assert proc.returncode == 0, f"aq-rsi report failed: {proc.stderr}"
        assert "auto-archived 155 resolved incidents" in proc.stderr, f"expected auto-archive notice in stderr: {proc.stderr}"
        after = json.loads(ledger.read_text(encoding="utf-8"))
        # Only the previously open incident + newly reported incident remain
        assert len(after["incidents"]) == 2, f"expected 2 incidents after auto-archive, got {len(after['incidents'])}"
        archives = list((Path(td) / "archive").glob("rsi-incidents-*.json"))
        assert len(archives) == 1, f"expected 1 archive file, got {archives}"

    print("PASS: test_auto_archive_before_cap")


if __name__ == "__main__":
    test_guard_fast_clean_and_poisoned()
    test_aq_rsi_help_and_synthesize_guard()
    test_auto_archive_before_cap()
    print("ALL TESTS PASSED")
