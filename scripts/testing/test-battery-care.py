#!/usr/bin/env python3
"""Contract & runtime tests for Wave F3 ThinkPad Battery Care."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_PATH = REPO_ROOT / "scripts/system/aq-battery-mode"
TOUCHED_NIX_FILES = [
    REPO_ROOT / "nix/modules/hardware/battery-care.nix",
    REPO_ROOT / "nix/modules/hardware/default.nix",
    REPO_ROOT / "nix/modules/host-classes/p14s-amd-ai-workstation.nix",
    REPO_ROOT / "nix/modules/core/ouros-branding.nix",
]


def _make_mock_sysfs(
    root: Path,
    battery: str = "BAT0",
    *,
    capacity: int = 80,
    status: str = "Not charging",
    start: int = 75,
    end: int = 80,
) -> Path:
    bat_dir = root / battery
    bat_dir.mkdir(parents=True, exist_ok=True)
    (bat_dir / "capacity").write_text(f"{capacity}\n", encoding="utf-8")
    (bat_dir / "status").write_text(f"{status}\n", encoding="utf-8")
    (bat_dir / "charge_control_start_threshold").write_text(f"{start}\n", encoding="utf-8")
    (bat_dir / "charge_control_end_threshold").write_text(f"{end}\n", encoding="utf-8")
    return bat_dir


class TestBatteryCare(unittest.TestCase):
    def test_cli_executable_and_usage_hook(self) -> None:
        self.assertTrue(CLI_PATH.is_file(), "aq-battery-mode must exist")
        mode = CLI_PATH.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR, "aq-battery-mode must be executable (0755)")
        text = CLI_PATH.read_text(encoding="utf-8")
        self.assertIn("# aq-usage-hook", text)
        self.assertNotIn("subprocess", text, "aq-battery-mode must never shell out to sudo")

    def test_status_json_modes_on_mock_sysfs(self) -> None:
        cases = [
            (75, 80, "conservation"),
            (80, 85, "conservation"),
            (95, 100, "travel"),
            (60, 90, "custom"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            sysfs_root = Path(tmp)
            for start, end, expected_mode in cases:
                _make_mock_sysfs(sysfs_root, start=start, end=end, capacity=79, status="Charging")
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(CLI_PATH),
                        "--sysfs-root",
                        str(sysfs_root),
                        "status",
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                data = json.loads(proc.stdout)
                self.assertEqual(data["battery"], "BAT0")
                self.assertTrue(data["available"])
                self.assertEqual(data["capacity"], 79)
                self.assertEqual(data["status"], "Charging")
                self.assertEqual(data["start_threshold"], start)
                self.assertEqual(data["end_threshold"], end)
                self.assertEqual(data["mode"], expected_mode)

    def test_mode_switch_writable_and_readonly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sysfs_root = Path(tmp)
            bat_dir = _make_mock_sysfs(sysfs_root, start=95, end=100)

            # Writable: switch from 95/100 to conservation (75/80)
            proc = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "--sysfs-root",
                    str(sysfs_root),
                    "conservation",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            self.assertTrue(res["applied"])
            self.assertEqual(
                (bat_dir / "charge_control_start_threshold").read_text(encoding="utf-8").strip(),
                "75",
            )
            self.assertEqual(
                (bat_dir / "charge_control_end_threshold").read_text(encoding="utf-8").strip(),
                "80",
            )

            # Writable: switch back to travel (95/100)
            proc_t = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "--sysfs-root",
                    str(sysfs_root),
                    "travel",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_t.returncode, 0, proc_t.stderr)
            self.assertEqual(
                (bat_dir / "charge_control_end_threshold").read_text(encoding="utf-8").strip(),
                "100",
            )
            self.assertEqual(
                (bat_dir / "charge_control_start_threshold").read_text(encoding="utf-8").strip(),
                "95",
            )

            # Read-only: prints exact tee command without failing or invoking sudo
            if os.geteuid() != 0:
                start_f = bat_dir / "charge_control_start_threshold"
                end_f = bat_dir / "charge_control_end_threshold"
                start_f.chmod(0o444)
                end_f.chmod(0o444)
                try:
                    proc_ro = subprocess.run(
                        [
                            sys.executable,
                            str(CLI_PATH),
                            "--sysfs-root",
                            str(sysfs_root),
                            "conservation",
                            "--json",
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc_ro.returncode, 0, proc_ro.stderr)
                    ro_data = json.loads(proc_ro.stdout)
                    self.assertFalse(ro_data["applied"])
                    self.assertIn("tee", ro_data["command"])
                    self.assertIn("75", ro_data["command"])
                    self.assertIn("80", ro_data["command"])
                finally:
                    start_f.chmod(0o644)
                    end_f.chmod(0o644)

    def test_nix_eval_hyperd_ai_dev_battery_care(self) -> None:
        nix_bin = shutil.which("nix")
        if not nix_bin:
            self.skipTest("nix binary not available in PATH")

        attr = (
            f"path:{REPO_ROOT}#nixosConfigurations.hyperd-ai-dev"
            ".config.mySystem.hardware.batteryCare"
        )
        proc = subprocess.run(
            [nix_bin, "eval", "--json", attr],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0 and any(
            tok in proc.stderr.lower()
            for tok in ("daemon-socket", "operation not permitted", "cannot connect to socket")
        ):
            self.skipTest(f"nix daemon unavailable in sandbox: {proc.stderr.strip()}")

        self.assertEqual(proc.returncode, 0, proc.stderr)
        cfg = json.loads(proc.stdout)
        self.assertIs(cfg["enable"], True)
        self.assertEqual(cfg["startThreshold"], 75)
        self.assertEqual(cfg["endThreshold"], 80)
        self.assertEqual(cfg["batteryName"], "BAT0")

    def test_alejandra_check_touched_nix_files(self) -> None:
        alejandra = shutil.which("alejandra")
        if not alejandra:
            self.skipTest("alejandra not available in PATH")

        proc = subprocess.run(
            [alejandra, "--check", *[str(p) for p in TOUCHED_NIX_FILES]],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"alejandra --check failed:\n{proc.stdout}\n{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
