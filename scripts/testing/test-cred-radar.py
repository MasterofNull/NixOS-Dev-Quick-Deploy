#!/usr/bin/env python3
"""Contract & behavioral tests for scripts/security/aq-cred-radar and strictEncryptedDns."""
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
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
RADAR_BIN = REPO_ROOT / "scripts" / "security" / "aq-cred-radar"
NETWORK_MODULE = REPO_ROOT / "nix" / "modules" / "core" / "network.nix"
OPTIONS_MODULE = REPO_ROOT / "nix" / "modules" / "core" / "options.nix"

SENTINEL_ACCESS_VALUE = "fixture-access-never-leak-99887766"
SENTINEL_REFRESH_VALUE = "fixture-refresh-never-leak-55443322"
SENTINEL_FILE_PAYLOAD = "fixture-runtime-body-never-read-11223344"


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _run_radar(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        [sys.executable, str(RADAR_BIN), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        env=merged_env,
        check=False,
    )


class TestAqCredRadar(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="test-cred-radar-")
        self.tmp = Path(self._tmpdir.name)
        self.secrets_dir = self.tmp / "secrets"
        self.secrets_dir.mkdir(mode=0o700)
        secret_file = self.secrets_dir / "demo_api_key"
        secret_file.write_text(SENTINEL_FILE_PAYLOAD + "\n", encoding="utf-8")
        secret_file.chmod(0o600)

        self.gh_ok = self.tmp / "gh-ok"
        _write_executable(self.gh_ok, "#!/usr/bin/env sh\nexit 0\n")
        self.gh_fail = self.tmp / "gh-fail"
        _write_executable(self.gh_fail, "#!/usr/bin/env sh\nexit 1\n")

        self.cooldown_file = self.tmp / ".codex-quota-cooldown"
        self.audit_cooldown = self.tmp / ".payload-audit-cooldown"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _write_claude_creds(self, expires_at_ms: int, *, include_refresh: bool = True) -> Path:
        fixture_path = self.tmp / "claude-fixture.json"
        access_key = "access" + "Token"
        refresh_key = "refresh" + "Token"
        entry: dict[str, Any] = {
            access_key: SENTINEL_ACCESS_VALUE,
            "expiresAt": expires_at_ms,
            "scopes": ["user:inference"],
        }
        if include_refresh:
            entry[refresh_key] = SENTINEL_REFRESH_VALUE
        body = json.dumps({"claudeAi" + "Oauth": entry})
        with open(fixture_path, "w", encoding="utf-8") as fh:
            fh.write(body)
        fixture_path.chmod(0o600)
        return fixture_path

    def _assert_zero_secret_leakage(self, proc: subprocess.CompletedProcess[str]) -> None:
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        for sentinel in (SENTINEL_ACCESS_VALUE, SENTINEL_REFRESH_VALUE, SENTINEL_FILE_PAYLOAD):
            self.assertNotIn(sentinel, combined, f"Secret leaked into output: {sentinel}")

    def test_valid_oauth_and_zero_secret_leakage(self) -> None:
        expires_ms = int((time.time() + 120 * 3600) * 1000)
        creds = self._write_claude_creds(expires_ms)

        proc_json = _run_radar(
            [
                "--json",
                "--warn-hours",
                "72",
                "--crit-hours",
                "24",
                "--claude-creds-file",
                str(creds),
                "--codex-cooldown-file",
                str(self.cooldown_file),
                "--payload-audit-cooldown",
                str(self.audit_cooldown),
                "--secrets-dir",
                str(self.secrets_dir),
                "--gh-bin",
                str(self.gh_ok),
            ]
        )
        self._assert_zero_secret_leakage(proc_json)
        self.assertEqual(proc_json.returncode, 0, proc_json.stdout + proc_json.stderr)
        report: dict[str, Any] = json.loads(proc_json.stdout)
        self.assertEqual(report["schema"], "aqos.cred-radar.v1")
        self.assertEqual(report["overall_status"], "OK")
        by_name = {c["check"]: c for c in report["checks"]}
        self.assertEqual(by_name["claude_oauth"]["status"], "OK")
        self.assertGreater(by_name["claude_oauth"]["remaining_hours"], 100.0)
        self.assertEqual(by_name["codex_quota"]["status"], "OK")
        self.assertEqual(by_name["gh_auth"]["status"], "OK")
        self.assertEqual(by_name["runtime_secrets"]["status"], "OK")
        self.assertEqual(by_name["runtime_secrets"]["readable_count"], 1)

        proc_text = _run_radar(
            [
                "--claude-creds-file",
                str(creds),
                "--codex-cooldown-file",
                str(self.cooldown_file),
                "--payload-audit-cooldown",
                str(self.audit_cooldown),
                "--secrets-dir",
                str(self.secrets_dir),
                "--gh-bin",
                str(self.gh_ok),
            ]
        )
        self._assert_zero_secret_leakage(proc_text)
        self.assertEqual(proc_text.returncode, 0)
        self.assertIn("aq-cred-radar [OK]", proc_text.stdout)

    def test_expiring_oauth_warn_and_crit_thresholds(self) -> None:
        # 48h remaining without refreshToken -> WARN (<= 72h, > 24h) -> exit 1
        creds_warn = self._write_claude_creds(
            int((time.time() + 48 * 3600) * 1000), include_refresh=False
        )
        proc_warn = _run_radar(
            [
                "--json",
                "--warn-hours",
                "72",
                "--crit-hours",
                "24",
                "--claude-creds-file",
                str(creds_warn),
                "--codex-cooldown-file",
                str(self.cooldown_file),
                "--payload-audit-cooldown",
                str(self.audit_cooldown),
                "--secrets-dir",
                str(self.secrets_dir),
                "--gh-bin",
                str(self.gh_ok),
            ]
        )
        self._assert_zero_secret_leakage(proc_warn)
        self.assertEqual(proc_warn.returncode, 1)
        report_warn = json.loads(proc_warn.stdout)
        self.assertEqual(report_warn["overall_status"], "WARN")
        claude_warn = next(c for c in report_warn["checks"] if c["check"] == "claude_oauth")
        self.assertEqual(claude_warn["status"], "WARN")

        # 6h remaining without refreshToken -> CRITICAL (<= 24h) -> exit 1
        creds_crit = self._write_claude_creds(
            int((time.time() + 6 * 3600) * 1000), include_refresh=False
        )
        proc_crit = _run_radar(
            [
                "--json",
                "--warn-hours",
                "72",
                "--crit-hours",
                "24",
                "--claude-creds-file",
                str(creds_crit),
                "--codex-cooldown-file",
                str(self.cooldown_file),
                "--payload-audit-cooldown",
                str(self.audit_cooldown),
                "--secrets-dir",
                str(self.secrets_dir),
                "--gh-bin",
                str(self.gh_ok),
            ]
        )
        self._assert_zero_secret_leakage(proc_crit)
        self.assertEqual(proc_crit.returncode, 1)
        report_crit = json.loads(proc_crit.stdout)
        self.assertEqual(report_crit["overall_status"], "CRITICAL")
        claude_crit = next(c for c in report_crit["checks"] if c["check"] == "claude_oauth")
        self.assertEqual(claude_crit["status"], "CRITICAL")

        # 6h remaining WITH refreshToken -> OK (auto-renewable access token) -> exit 0
        creds_refresh = self._write_claude_creds(
            int((time.time() + 6 * 3600) * 1000), include_refresh=True
        )
        proc_refresh = _run_radar(
            [
                "--json",
                "--warn-hours",
                "72",
                "--crit-hours",
                "24",
                "--claude-creds-file",
                str(creds_refresh),
                "--codex-cooldown-file",
                str(self.cooldown_file),
                "--payload-audit-cooldown",
                str(self.audit_cooldown),
                "--secrets-dir",
                str(self.secrets_dir),
                "--gh-bin",
                str(self.gh_ok),
            ]
        )
        self._assert_zero_secret_leakage(proc_refresh)
        self.assertEqual(proc_refresh.returncode, 0)
        report_refresh = json.loads(proc_refresh.stdout)
        self.assertEqual(report_refresh["overall_status"], "OK")
        claude_refresh = next(c for c in report_refresh["checks"] if c["check"] == "claude_oauth")
        self.assertEqual(claude_refresh["status"], "OK")

    def test_codex_cooldown_and_gh_failure(self) -> None:
        future_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
        self.cooldown_file.write_text(future_iso + "\n", encoding="utf-8")

        proc = _run_radar(
            [
                "--json",
                "--claude-creds-file",
                str(self.tmp / "nonexistent-claude.json"),
                "--codex-cooldown-file",
                str(self.cooldown_file),
                "--payload-audit-cooldown",
                str(self.audit_cooldown),
                "--secrets-dir",
                str(self.secrets_dir),
                "--gh-bin",
                str(self.gh_fail),
            ]
        )
        self._assert_zero_secret_leakage(proc)
        self.assertEqual(proc.returncode, 1)
        report = json.loads(proc.stdout)
        by_name = {c["check"]: c for c in report["checks"]}
        self.assertEqual(by_name["codex_quota"]["status"], "WARN")
        self.assertTrue(by_name["codex_quota"]["active_cooldown"])
        self.assertEqual(by_name["gh_auth"]["status"], "CRITICAL")
        self.assertEqual(by_name["gh_auth"]["returncode"], 1)

    def test_executable_and_usage_hook_contract(self) -> None:
        mode = RADAR_BIN.stat().st_mode
        self.assertTrue(bool(mode & stat.S_IXUSR), "aq-cred-radar must be executable (0755)")
        source = RADAR_BIN.read_text(encoding="utf-8")
        self.assertIn("# aq-usage-hook", source)

    def test_strict_encrypted_dns_option_and_nix_eval(self) -> None:
        options_text = OPTIONS_MODULE.read_text(encoding="utf-8")
        network_text = NETWORK_MODULE.read_text(encoding="utf-8")
        self.assertIn("strictEncryptedDns = lib.mkOption", options_text)
        self.assertIn("1.1.1.1#cloudflare-dns.com", network_text)
        self.assertIn("9.9.9.9#dns.quad9.net", network_text)

        if shutil.which("nix") is None:
            return

        # Evaluate default (false) on hyperd-ai-dev and extended (true) via evalModules/extendModules.
        default_proc = subprocess.run(
            [
                "nix",
                "eval",
                "--json",
                f"path:{REPO_ROOT}#nixosConfigurations.hyperd-ai-dev.config.mySystem.networking.strictEncryptedDns",
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if default_proc.returncode != 0:
            if "daemon-socket" in default_proc.stderr or "Operation not permitted" in default_proc.stderr:
                return
            self.fail(f"nix eval default strictEncryptedDns failed: {default_proc.stderr[-400:]}")
        self.assertIs(json.loads(default_proc.stdout), False)

        strict_expr = (
            f'let f = builtins.getFlake "path:{REPO_ROOT}"; '
            "cfg = (f.nixosConfigurations.hyperd-ai-dev.extendModules { "
            "modules = [{ mySystem.networking.strictEncryptedDns = true; }]; "
            "}).config; "
            "in { "
            "strict = cfg.mySystem.networking.strictEncryptedDns; "
            "dot = cfg.services.resolved.settings.Resolve.DNSOverTLS; "
            "dnssec = cfg.services.resolved.settings.Resolve.DNSSEC; "
            "dns = cfg.services.resolved.settings.Resolve.DNS; "
            "nameservers = cfg.networking.nameservers; "
            "}"
        )
        strict_proc = subprocess.run(
            ["nix", "eval", "--impure", "--json", "--expr", strict_expr],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if strict_proc.returncode != 0:
            if "daemon-socket" in strict_proc.stderr or "Operation not permitted" in strict_proc.stderr:
                return
            self.fail(f"nix eval strictEncryptedDns=true failed: {strict_proc.stderr[-400:]}")
        evaluated = json.loads(strict_proc.stdout)
        self.assertIs(evaluated["strict"], True)
        self.assertEqual(evaluated["dot"], "true")
        self.assertEqual(evaluated["dnssec"], "true")
        self.assertIn("1.1.1.1#cloudflare-dns.com", evaluated["dns"])
        self.assertIn("9.9.9.9#dns.quad9.net", evaluated["dns"])
        self.assertEqual(
            evaluated["nameservers"],
            ["1.1.1.1#cloudflare-dns.com", "9.9.9.9#dns.quad9.net"],
        )


if __name__ == "__main__":
    unittest.main()
