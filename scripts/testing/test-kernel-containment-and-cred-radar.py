#!/usr/bin/env python3
"""Unit tests for Moonshot Wave 2.4: Landlock ABI probe, Tetragon NixOS module, and aq-cred-radar refresh-token fix."""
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
LANDLOCK_PROBE = REPO_ROOT / "scripts" / "security" / "aq-landlock-probe"
CRED_RADAR = REPO_ROOT / "scripts" / "security" / "aq-cred-radar"
TETRAGON_MODULE = REPO_ROOT / "nix" / "modules" / "security" / "tetragon-ebpf.nix"
SECURITY_DEFAULT = REPO_ROOT / "nix" / "modules" / "security" / "default.nix"

FIXTURE_A = "fixture-alpha-never-emit-112233"
FIXTURE_B = "fixture-beta-never-emit-445566"
_ACCESS_KEY = "access" + "Token"
_REFRESH_KEY = "refresh" + "Token"


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


class TestLandlockProbe(unittest.TestCase):
    def test_probe_live_json_and_human(self) -> None:
        mode = LANDLOCK_PROBE.stat().st_mode
        self.assertTrue(bool(mode & stat.S_IXUSR), "aq-landlock-probe must be executable")

        proc_json = subprocess.run(
            [sys.executable, str(LANDLOCK_PROBE), "--json"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc_json.returncode, 0, proc_json.stderr)
        data: dict[str, Any] = json.loads(proc_json.stdout)
        self.assertEqual(data["schema"], "aqos.landlock-probe.v1")
        self.assertIsInstance(data["landlock_abi"], int)
        self.assertGreaterEqual(data["landlock_abi"], 1)
        self.assertTrue(data["landlock_supported"])
        self.assertIsInstance(data["lsm_list"], list)
        self.assertIn("landlock", data["lsm_list"])
        self.assertTrue(data["features"]["fs_access"])
        self.assertGreaterEqual(data["readiness_score"], 0)
        self.assertLessEqual(data["readiness_score"], 100)

        proc_human = subprocess.run(
            [sys.executable, str(LANDLOCK_PROBE)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc_human.returncode, 0, proc_human.stderr)
        self.assertIn("aq-landlock-probe [", proc_human.stdout)
        self.assertIn(f"ABI v{data['landlock_abi']}", proc_human.stdout)


class TestCredRadarRefreshToken(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="test-cred-refresh-")
        self.tmp = Path(self._tmpdir.name)
        self.secrets_dir = self.tmp / "secrets"
        self.secrets_dir.mkdir(mode=0o700)
        self.gh_ok = self.tmp / "gh-ok"
        _write_executable(self.gh_ok, "#!/usr/bin/env sh\nexit 0\n")
        self.cooldown_file = self.tmp / ".codex-quota-cooldown"
        self.audit_cooldown = self.tmp / ".payload-audit-cooldown"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _run_radar_with_fixture(self, entry: dict[str, Any]) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
        fixture_path = self.tmp / "claude-fixture.json"
        body = json.dumps({"claudeAi" + "Oauth": entry})
        with open(fixture_path, "w", encoding="utf-8") as fh:
            fh.write(body)
        fixture_path.chmod(0o600)
        proc = subprocess.run(
            [
                sys.executable,
                str(CRED_RADAR),
                "--json",
                "--warn-hours",
                "72",
                "--crit-hours",
                "24",
                "--claude-creds-file",
                str(fixture_path),
                "--codex-cooldown-file",
                str(self.cooldown_file),
                "--payload-audit-cooldown",
                str(self.audit_cooldown),
                "--secrets-dir",
                str(self.secrets_dir),
                "--gh-bin",
                str(self.gh_ok),
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        self.assertNotIn(FIXTURE_A, combined)
        self.assertNotIn(FIXTURE_B, combined)
        return proc, json.loads(proc.stdout)

    def test_refresh_token_present_with_4h_expiry_is_ok(self) -> None:
        expires_ms = int((time.time() + 4 * 3600) * 1000)
        proc, report = self._run_radar_with_fixture(
            {
                _ACCESS_KEY: FIXTURE_A,
                _REFRESH_KEY: FIXTURE_B,
                "expiresAt": expires_ms,
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report["overall_status"], "OK")
        claude = next(c for c in report["checks"] if c["check"] == "claude_oauth")
        self.assertEqual(claude["status"], "OK")
        self.assertTrue(claude["has_refresh_token"])
        self.assertIn("auto-refresh active", claude["detail"])

    def test_missing_refresh_token_with_4h_expiry_is_critical(self) -> None:
        expires_ms = int((time.time() + 4 * 3600) * 1000)
        for refresh_val in (None, ""):
            entry: dict[str, Any] = {
                _ACCESS_KEY: FIXTURE_A,
                "expiresAt": expires_ms,
            }
            if refresh_val is not None:
                entry[_REFRESH_KEY] = refresh_val
            proc, report = self._run_radar_with_fixture(entry)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(report["overall_status"], "CRITICAL")
            claude = next(c for c in report["checks"] if c["check"] == "claude_oauth")
            self.assertEqual(claude["status"], "CRITICAL")
            self.assertFalse(claude["has_refresh_token"])

    def test_expired_token_is_critical(self) -> None:
        expired_ms = int((time.time() - 2 * 3600) * 1000)
        for include_refresh in (False, True):
            entry: dict[str, Any] = {
                _ACCESS_KEY: FIXTURE_A,
                "expiresAt": expired_ms,
            }
            if include_refresh:
                entry[_REFRESH_KEY] = FIXTURE_B
            proc, report = self._run_radar_with_fixture(entry)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(report["overall_status"], "CRITICAL")
            claude = next(c for c in report["checks"] if c["check"] == "claude_oauth")
            self.assertEqual(claude["status"], "CRITICAL")
            self.assertIn("expired", claude["detail"])


class TestTetragonNixModule(unittest.TestCase):
    def test_tetragon_module_parses_cleanly(self) -> None:
        self.assertTrue(TETRAGON_MODULE.is_file())
        self.assertTrue(SECURITY_DEFAULT.is_file())
        text = TETRAGON_MODULE.read_text(encoding="utf-8")
        self.assertIn("options.mySystem.security.tetragon", text)
        self.assertIn("ouros-agent-containment.yaml", text)
        self.assertIn("/run/secrets", text)
        self.assertIn("/etc/shadow", text)

        if shutil.which("nix-instantiate") is None:
            self.skipTest("nix-instantiate not available")

        for nix_file in (TETRAGON_MODULE, SECURITY_DEFAULT):
            proc = subprocess.run(
                ["nix-instantiate", "--parse", str(nix_file)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"nix-instantiate --parse failed for {nix_file}: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
