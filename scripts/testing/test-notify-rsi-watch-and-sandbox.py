#!/usr/bin/env python3
"""
scripts/testing/test-notify-rsi-watch-and-sandbox.py

Wave C3 validation suite:
1. aq-notify-rsi-watch: benign-noise filtering, actionable error extraction across
   notifications/alerts/journal, persistent SHA-256 deduplication cursor, graceful
   handling of missing sources, and non-mutating `--dry-run --json` output.
2. aq-bwrap-sandbox: pluggable SandboxProvider (`bwrap` default + `microvm` fail-closed
   diagnostic when microvm/firecracker is absent on host).
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
WATCH_SCRIPT = REPO_ROOT / "scripts" / "ai" / "aq-notify-rsi-watch"
SANDBOX_SCRIPT = REPO_ROOT / "scripts" / "security" / "aq-bwrap-sandbox"


def _load_module(name: str, path: Path) -> Any:
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    loader.exec_module(mod)
    return mod


def _write_fake_aq_rsi(path: Path, log_file: Path) -> None:
    path.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        f"with open({str(log_file)!r}, 'a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "print(json.dumps({'ok': True, 'incident': 'inc-test'}))\n",
        encoding="utf-8",
    )
    path.chmod(0o755)


def test_benign_noise_filtering() -> None:
    mod = _load_module("aq_notify_rsi_watch_under_test", WATCH_SCRIPT)
    is_benign = mod.is_benign_noise

    # Benign noise must be filtered out
    assert is_benign("dbus-broker-launch", "Ignoring duplicate name 'org.freedesktop.Notifications'", "")
    assert is_benign("gnome-keyring-daemon", "asked to register item, already registered", "")
    assert is_benign("cosmic-notifications", "Desktop notification daemon started", "")
    assert is_benign("notify-send", "Smoke test failed in /tmp/test-hud-123/foo.log", "")
    assert is_benign("health-spider", "Synthetic test alert for verification", "")

    # Real errors must be preserved (including real /tmp runtime failures)
    assert not is_benign("dbus-broker-launch", "Activation request failed: unit not found", "")
    assert not is_benign("gnome-keyring-daemon", "Failed to unlock login keyring: permission denied", "")
    assert not is_benign("systemd", "ai-aidb.service: Failed with result 'exit-code'.", "")
    assert not is_benign("health-spider", "Service ai-hybrid-coordinator failed health probe on :8003", "")
    assert not is_benign("postgres", "could not write /tmp/pgsql.sock: No space left on device", "")
    assert not is_benign("ai-coordinator", "failed: OSError writing /tmp/model-cache/x.bin", "")
    print("PASS: test_benign_noise_filtering")


def test_actionable_extraction_and_dedup_cursor() -> None:
    assert WATCH_SCRIPT.exists(), f"Missing {WATCH_SCRIPT}"
    assert os.access(WATCH_SCRIPT, os.X_OK), f"{WATCH_SCRIPT} must be executable"
    mod = _load_module("aq_notify_rsi_watch_run", WATCH_SCRIPT)
    run_watch = mod.run_watch

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        history_file = tmp / "notifications-history.json"
        alerts_file = tmp / "alerts.json"
        journal_file = tmp / "journal.jsonl"
        cursor_file = tmp / "notify-watch-cursor.json"
        fake_rsi = tmp / "fake-aq-rsi"
        rsi_log = tmp / "rsi-calls.jsonl"
        _write_fake_aq_rsi(fake_rsi, rsi_log)

        history_file.write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "id": "dbus:1:benign1",
                            "ts": 1700000001,
                            "source": "dbus-broker-launch",
                            "severity": "error",
                            "title": "Ignoring duplicate name 'org.freedesktop.Notifications'",
                            "body": "",
                        },
                        {
                            "id": "dbus:2:benign2",
                            "ts": 1700000002,
                            "source": "notify-send",
                            "severity": "error",
                            "title": "Synthetic failure in /tmp/pytest-notify/case1",
                            "body": "",
                        },
                        {
                            "id": "dbus:3:info",
                            "ts": 1700000003,
                            "source": "ouros-update",
                            "severity": "info",
                            "title": "System up to date",
                            "body": "No action needed",
                        },
                        {
                            "id": "dbus:4:real",
                            "ts": 1700000004,
                            "source": "health-spider",
                            "severity": "error",
                            "title": "ai-hybrid-coordinator health check failed on :8003",
                            "body": "HTTP 503 after 3 retries",
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        alerts_file.write_text(
            json.dumps(
                {
                    "alerts": [
                        {
                            "id": "alrt-1",
                            "status": "pending",
                            "severity": "critical",
                            "source": "ai-stack-health-monitor",
                            "title": "llama-cpp service down",
                            "detail": "Connection refused on :8080",
                        },
                        {
                            "id": "alrt-2",
                            "status": "resolved",
                            "severity": "high",
                            "source": "ai-stack-health-monitor",
                            "title": "old resolved alert",
                            "detail": "already fixed",
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        journal_file.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "SYSLOG_IDENTIFIER": "gnome-keyring-daemon",
                            "PRIORITY": "3",
                            "MESSAGE": "asked to register item, already registered",
                        }
                    ),
                    json.dumps(
                        {
                            "SYSLOG_IDENTIFIER": "systemd",
                            "_SYSTEMD_UNIT": "ai-aidb.service",
                            "PRIORITY": "3",
                            "MESSAGE": "ai-aidb.service: Failed with result 'exit-code'.",
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        # 1. Dry-run CLI check: reports 3 actionable items, does not create cursor or call aq-rsi
        dry_proc = subprocess.run(
            [
                sys.executable,
                str(WATCH_SCRIPT),
                "--history-file",
                str(history_file),
                "--alerts-file",
                str(alerts_file),
                "--journal-file",
                str(journal_file),
                "--cursor",
                str(cursor_file),
                "--dry-run",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert dry_proc.returncode == 0, f"--dry-run --json failed: {dry_proc.stderr}"
        dry_payload = json.loads(dry_proc.stdout)
        assert dry_payload["dry_run"] is True
        assert dry_payload["actionable_count"] == 3, f"expected 3 actionable, got {dry_payload}"
        assert dry_payload["reported_count"] == 0
        assert dry_payload["filtered_benign"] == 3, f"expected 3 benign filtered, got {dry_payload}"
        assert dry_payload["filtered_duplicate"] == 0
        assert not cursor_file.exists(), "--dry-run must not create cursor file"

        # 2. Live run with fake aq-rsi: emits all 3 and persists SHA-256 cursor
        res1 = run_watch(
            history_path=history_file,
            alerts_file=alerts_file,
            journal_file=journal_file,
            cursor_path=cursor_file,
            dry_run=False,
            aq_rsi_bin=fake_rsi,
        )
        assert res1["actionable_count"] == 3
        assert res1["reported_count"] == 3
        assert cursor_file.is_file(), "cursor file must be created on live run"
        calls1 = [json.loads(line) for line in rsi_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(calls1) == 3, f"expected 3 aq-rsi report calls, got {len(calls1)}"
        assert all(c[0] == "report" for c in calls1)

        # 3. Second run with identical inputs: 100% deduplicated
        res2 = run_watch(
            history_path=history_file,
            alerts_file=alerts_file,
            journal_file=journal_file,
            cursor_path=cursor_file,
            dry_run=False,
            aq_rsi_bin=fake_rsi,
        )
        assert res2["actionable_count"] == 0, f"expected 0 new actionable on repeat, got {res2}"
        assert res2["reported_count"] == 0
        assert res2["filtered_duplicate"] == 3

        # 4. Graceful handling when all sources are absent
        res_empty = run_watch(
            history_path=tmp / "nonexistent-history.json",
            alerts_file=tmp / "nonexistent-alerts.json",
            journal_file=tmp / "nonexistent-journal.jsonl",
            cursor_path=tmp / "empty-cursor.json",
            dry_run=True,
        )
        assert res_empty["actionable_count"] == 0
        assert res_empty["sources"] == {"notifications": 0, "alerts": 0, "journal": 0}

    print("PASS: test_actionable_extraction_and_dedup_cursor")


def test_sandbox_provider_microvm_fail_closed() -> None:
    assert SANDBOX_SCRIPT.exists(), f"Missing {SANDBOX_SCRIPT}"
    tmp_dir = tempfile.gettempdir()

    # 1. Explicit --provider bwrap --dry-run preserves existing behavior
    bwrap_dry = subprocess.run(
        [
            str(SANDBOX_SCRIPT),
            "--provider",
            "bwrap",
            "--worktree",
            tmp_dir,
            "--no-net",
            "--dry-run",
            "--",
            "echo",
            "OK",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bwrap_dry.returncode == 0, f"bwrap provider dry-run failed: {bwrap_dry.stderr}"
    assert "--unshare-net" in bwrap_dry.stdout
    assert "--tmpfs /run/secrets" in bwrap_dry.stdout

    # 2. --provider microvm fails closed with clear diagnostic when microvm/firecracker is absent
    clean_env = dict(os.environ)
    clean_env["PATH"] = "/nonexistent-empty-bin"
    microvm_res = subprocess.run(
        [
            sys.executable,
            str(SANDBOX_SCRIPT),
            "--provider",
            "microvm",
            "--worktree",
            tmp_dir,
            "--no-net",
            "--",
            "echo",
            "SHOULD_NOT_RUN",
        ],
        capture_output=True,
        text=True,
        env=clean_env,
        check=False,
    )
    assert microvm_res.returncode == 127, (
        f"expected fail-closed rc=127 for missing microvm/firecracker, got {microvm_res.returncode}: {microvm_res.stderr}"
    )
    assert "microvm" in microvm_res.stderr.lower() and "firecracker" in microvm_res.stderr.lower(), (
        f"expected clear diagnostic mentioning microvm & firecracker, got: {microvm_res.stderr!r}"
    )

    # 3. --provider microvm also fails closed on --dry-run when runtime binary is missing
    microvm_dry = subprocess.run(
        [
            sys.executable,
            str(SANDBOX_SCRIPT),
            "--provider",
            "microvm",
            "--worktree",
            tmp_dir,
            "--dry-run",
            "--",
            "echo",
            "SHOULD_NOT_RUN",
        ],
        capture_output=True,
        text=True,
        env=clean_env,
        check=False,
    )
    assert microvm_dry.returncode == 127, f"expected fail-closed dry-run rc=127, got {microvm_dry.returncode}"

    # 4. --provider microvm still rejects forbidden worktrees (rc=2)
    bad_wt = subprocess.run(
        [
            sys.executable,
            str(SANDBOX_SCRIPT),
            "--provider",
            "microvm",
            "--worktree",
            "/run/secrets",
            "--",
            "echo",
            "NO",
        ],
        capture_output=True,
        text=True,
        env=clean_env,
        check=False,
    )
    assert bad_wt.returncode == 2, f"expected rc=2 for forbidden worktree, got {bad_wt.returncode}"

    # 5. Verify script file mode includes executable bit
    mode = WATCH_SCRIPT.stat().st_mode
    assert bool(mode & stat.S_IXUSR), "aq-notify-rsi-watch must be user-executable (0755)"

    print("PASS: test_sandbox_provider_microvm_fail_closed")


def main() -> int:
    test_benign_noise_filtering()
    test_actionable_extraction_and_dedup_cursor()
    test_sandbox_provider_microvm_fail_closed()
    print("ALL WAVE C3 NOTIFY-RSI-WATCH & SANDBOX PROVIDER TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
