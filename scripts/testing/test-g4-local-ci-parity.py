#!/usr/bin/env python3
"""Unit and acceptance tests for slice G4-LOCAL-CI-PARITY."""
from __future__ import annotations

import importlib.util
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
GREENLIGHT_CLI = REPO_ROOT / "scripts/ai/aq-greenlight"
GREENLIGHT_LIB = REPO_ROOT / "scripts/ai/lib/greenlight.py"
INTEGRITY_SCANNER = REPO_ROOT / "scripts/ai/aq-integrity-scan"
ROUTING_PROFILE_TEST = REPO_ROOT / "scripts/testing/test-routing-profile-registry.py"


def load_module(name: str, path: Path) -> Any:
    loader = SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GreenlightCiParityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "repo"
        self.state = Path(self.temp.name) / "state"
        self.root.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@localhost")
        self.write("README.md", "initial\n")
        self.git("add", ".")
        self.git("commit", "-m", "base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-b", "feat/g4-parity")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def write(self, rel: str, content: str, *, executable: bool = False) -> Path:
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        if executable:
            target.chmod(0o755)
        return target

    def run_cli(
        self,
        *args: str,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        merged_env = os.environ.copy()
        merged_env.pop("AQ_GREENLIGHT_CI_CLEAN_ENV", None)
        merged_env["AQ_USAGE_TELEMETRY"] = "0"
        if env:
            merged_env.update(env)
        return subprocess.run(
            [sys.executable, str(GREENLIGHT_CLI), str(self.root), "--state-dir", str(self.state), "--json", *args],
            capture_output=True,
            text=True,
            env=merged_env,
        )

    def test_ci_gate_env_sets_utc_and_strips_git_locators(self) -> None:
        mod = load_module("greenlight_g4_env", GREENLIGHT_LIB)
        old_tz = os.environ.get("TZ")
        old_git_dir = os.environ.get("GIT_DIR")
        try:
            os.environ["TZ"] = "America/Los_Angeles"
            os.environ["GIT_DIR"] = "/tmp/fake-git-dir"
            env = mod.ci_gate_env()
            self.assertEqual(env["TZ"], "UTC")
            self.assertNotIn("GIT_DIR", env)
        finally:
            if old_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old_tz
            if old_git_dir is None:
                os.environ.pop("GIT_DIR", None)
            else:
                os.environ["GIT_DIR"] = old_git_dir

    def test_gate_subprocess_runs_with_tz_utc_and_clean_git_env(self) -> None:
        gate = shlex.join(
            [
                sys.executable,
                "-c",
                "import os; assert os.environ.get('TZ') == 'UTC', os.environ.get('TZ'); "
                "assert 'GIT_DIR' not in os.environ and 'GIT_INDEX_FILE' not in os.environ",
            ]
        )
        proc = self.run_cli(
            "--gate-cmd",
            f"tier0_pre_commit={gate}",
            "--gate-cmd",
            f"ci_test_coverage={gate}",
            env={
                "TZ": "America/Los_Angeles",
                "GIT_DIR": str(self.root / ".git"),
                "GIT_INDEX_FILE": str(self.root / ".git/index"),
            },
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        record = json.loads(proc.stdout)
        self.assertTrue(record["passed"])

    def test_ci_clean_env_flag_and_env_var_fail_closed_when_script_missing(self) -> None:
        pass_cmd = shlex.join([sys.executable, "-c", "pass"])
        for label, extra_args, extra_env in [
            ("flag", ("--ci-clean-env",), {}),
            ("env", (), {"AQ_GREENLIGHT_CI_CLEAN_ENV": "1"}),
        ]:
            with self.subTest(mode=label):
                proc = self.run_cli(
                    "--gate-cmd",
                    f"tier0_pre_commit={pass_cmd}",
                    "--gate-cmd",
                    f"ci_test_coverage={pass_cmd}",
                    *extra_args,
                    env=extra_env,
                )
                self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                record = json.loads(proc.stdout)
                self.assertFalse(record["passed"])
                self.assertTrue(record.get("ci_clean_env"))
                self.assertIn("ci_manifest_checks", record["gate_list"])
                self.assertEqual(record["results"]["ci_manifest_checks"]["status"], "FAIL")
                self.assertIn("scripts/governance/ci-clean-env.sh", record["results"]["ci_manifest_checks"]["detail"])

    def test_ci_clean_env_runs_wrapper_under_utc_and_fails_closed_on_pip_error(self) -> None:
        pass_cmd = shlex.join([sys.executable, "-c", "pass"])
        # First: simulate a venv/pip failure in ci-clean-env.sh — must FAIL, never silently pass.
        self.write(
            "scripts/governance/ci-clean-env.sh",
            "#!/usr/bin/env bash\n"
            "echo 'FAIL: could not install CI requirements; offline' >&2\n"
            "exit 1\n",
            executable=True,
        )
        self.git("add", ".")
        fail_proc = self.run_cli(
            "--ci-clean-env",
            "--gate-cmd",
            f"tier0_pre_commit={pass_cmd}",
            "--gate-cmd",
            f"ci_test_coverage={pass_cmd}",
        )
        self.assertNotEqual(fail_proc.returncode, 0, fail_proc.stdout + fail_proc.stderr)
        fail_record = json.loads(fail_proc.stdout)
        self.assertFalse(fail_record["passed"])
        self.assertIn("could not install CI requirements", fail_record["results"]["ci_manifest_checks"]["detail"])

        # Second: verify ci-clean-env.sh receives --changed --base <main_sha> and TZ=UTC, and passes.
        main_sha = self.git("rev-parse", "origin/main")
        self.write(
            "scripts/governance/ci-clean-env.sh",
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "test \"${TZ:-}\" = 'UTC'\n"
            f"test \"$*\" = '--changed --base {main_sha}'\n"
            "echo 'ci-clean-env ok'\n",
            executable=True,
        )
        self.git("add", ".")
        ok_proc = self.run_cli(
            "--ci-clean-env",
            "--gate-cmd",
            f"tier0_pre_commit={pass_cmd}",
            "--gate-cmd",
            f"ci_test_coverage={pass_cmd}",
            env={"TZ": "America/New_York"},
        )
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stdout + ok_proc.stderr)
        ok_record = json.loads(ok_proc.stdout)
        self.assertTrue(ok_record["passed"])
        self.assertTrue(ok_record["ci_clean_env"])
        self.assertEqual(ok_record["results"]["ci_manifest_checks"]["status"], "PASS")

        # --verify with --ci-clean-env passes for this record.
        verify_ok = self.run_cli("--verify", "--ci-clean-env")
        self.assertEqual(verify_ok.returncode, 0, verify_ok.stdout + verify_ok.stderr)

        # If a non-clean-env record is produced, --verify --ci-clean-env must reject it.
        self.write(
            "scripts/governance/run-ci-checks.sh",
            "#!/usr/bin/env bash\nexit 0\n",
            executable=True,
        )
        self.git("add", ".")
        plain_proc = self.run_cli(
            "--gate-cmd",
            f"tier0_pre_commit={pass_cmd}",
            "--gate-cmd",
            f"ci_test_coverage={pass_cmd}",
        )
        self.assertEqual(plain_proc.returncode, 0, plain_proc.stdout + plain_proc.stderr)
        verify_mismatch = self.run_cli("--verify", "--ci-clean-env")
        self.assertNotEqual(verify_mismatch.returncode, 0)
        self.assertIn("--ci-clean-env", verify_mismatch.stdout)

    def test_j5_clean_repo_parity_passes_locally_under_utc(self) -> None:
        """J5: unmodified main passes aq-greenlight locally with TZ=UTC and manifest checks."""
        self.git("checkout", "main")
        self.write(
            "scripts/governance/tier0.d/check-ci-test-coverage.sh",
            "#!/usr/bin/env bash\ntest \"${TZ:-}\" = 'UTC'\nexit 0\n",
            executable=True,
        )
        self.write(
            "scripts/governance/run-ci-checks.sh",
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "test \"${TZ:-}\" = 'UTC'\n"
            "echo \"args=$*\"\n",
            executable=True,
        )
        self.git("add", ".")
        self.git("commit", "-m", "add governance scripts")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

        pass_cmd = shlex.join([sys.executable, "-c", "import os; assert os.environ['TZ'] == 'UTC'"])
        proc = self.run_cli(
            "--gate-cmd",
            f"tier0_pre_commit={pass_cmd}",
            env={"TZ": "America/Los_Angeles"},
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        record = json.loads(proc.stdout)
        self.assertTrue(record["passed"])
        self.assertEqual(
            record["gate_list"],
            ["tier0_pre_commit", "evidence_sections", "ci_test_coverage", "ci_manifest_checks"],
        )
        self.assertEqual(record["results"]["ci_manifest_checks"]["status"], "PASS")
        self.assertIn(f"--changed --base {record['main_sha']}", record["results"]["ci_manifest_checks"]["detail"])
        verify_proc = self.run_cli("--verify")
        self.assertEqual(verify_proc.returncode, 0, verify_proc.stdout + verify_proc.stderr)


class LoadDerivedTimeoutTests(unittest.TestCase):
    def test_timeout_scales_with_load_and_size_within_floor_and_ceiling(self) -> None:
        mod = load_module("aq_integrity_scan_g4", INTEGRITY_SCANNER)
        low = mod.derive_scan_timeout(file_count=500, load_1m=0.0, cpu_count=16)
        high = mod.derive_scan_timeout(file_count=500, load_1m=25.0, cpu_count=16)
        large = mod.derive_scan_timeout(file_count=7000, load_1m=2.0, cpu_count=16)
        huge = mod.derive_scan_timeout(file_count=50000, load_1m=250.0, cpu_count=4)

        self.assertEqual(low["timeout_seconds"], mod.MIN_TIMEOUT_SECONDS)
        self.assertGreater(high["timeout_seconds"], low["timeout_seconds"])
        self.assertGreater(large["timeout_seconds"], low["timeout_seconds"])
        self.assertEqual(huge["timeout_seconds"], mod.MAX_TIMEOUT_SECONDS)
        self.assertGreaterEqual(low["timeout_seconds"], mod.MIN_TIMEOUT_SECONDS)
        self.assertLessEqual(huge["timeout_seconds"], mod.MAX_TIMEOUT_SECONDS)

    def test_timeout_always_fails_never_warns_silently(self) -> None:
        mod = load_module("aq_integrity_scan_g4_fail", INTEGRITY_SCANNER)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".agent").mkdir()
            (root / "scripts/ai").mkdir(parents=True)
            (root / "ai-stack/mcp-servers/hybrid-coordinator").mkdir(parents=True)
            (root / ".agent/doc.md").write_text("Use `aq-test`.\n", encoding="utf-8")
            mod.REPO_ROOT = root
            mod.AI_STACK = root / "ai-stack"
            mod.SCRIPTS_AI = root / "scripts/ai"
            mod.DOCS_DIR = root / ".agent"

            scanner = mod.IntegrityScanner(timeout_seconds=0.1, include_logical=False)
            # Force deadline to be exceeded immediately during scan.
            scanner._deadline_exceeded = lambda: True  # type: ignore[method-assign]
            scanner.run()
            self.assertTrue(scanner.meta["timed_out"])
            self.assertTrue(scanner.meta["truncated"])
            self.assertIsNotNone(scanner.meta["timeout_reason"])
            self.assertIn("timeout_reached", str(scanner.meta["timeout_reason"]))

        # CLI must exit non-zero (3) when timed out — never exit 0 / WARN.
        proc = subprocess.run(
            [sys.executable, str(INTEGRITY_SCANNER), "--json", "--timeout-seconds", "0.0001"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            env=os.environ | {"AQ_USAGE_TELEMETRY": "0"},
        )
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertIn("FAIL: aq-integrity-scan timed out:", proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["meta"]["timed_out"])
        self.assertTrue(payload["meta"]["timeout_reason"])


class RoutingProfileRegistryParityTests(unittest.TestCase):
    def test_routing_profile_registry_passes_without_service_env(self) -> None:
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"QDRANT_URL", "AI_STRICT_ENV", "LLAMA_CPP_BASE_URL", "AIDB_URL"}
        }
        proc = subprocess.run(
            [sys.executable, str(ROUTING_PROFILE_TEST)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            env=clean_env,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS:", proc.stdout)


if __name__ == "__main__":
    unittest.main()
