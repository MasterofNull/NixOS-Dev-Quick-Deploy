#!/usr/bin/env python3
"""Exercise the kernel audit and pin freshness command-line interfaces."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

AI = Path(__file__).resolve().parents[1] / "ai"


def run(tool, *args):
    return subprocess.run([str(AI / tool), *map(str, args)], capture_output=True,
                          text=True, timeout=10)


class KernelAuditTests(unittest.TestCase):
    def audit(self, overrides=None, status="Mitigation: enabled"):
        sysctls = dict(kptr_restrict=2, dmesg_restrict=1, unprivileged_bpf_disabled=1)
        sysctls["yama/ptrace_scope"] = 1
        sysctls.update(overrides or {})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.json"
            path.write_text(json.dumps(dict(sysctls=sysctls, vulnerabilities={"spectre_v2": status})))
            result = run("aq-kernel-audit", "--fixture", path)
        return result.returncode, json.loads(result.stdout)

    def test_pass(self):
        code, report = self.audit()
        self.assertEqual((code, report["verdict"]), (0, "PASS"))
        self.assertEqual(len(report["checks"]), 4)

    def test_failing_sysctl(self):
        code, report = self.audit({"dmesg_restrict": 0})
        self.assertEqual((code, report["verdict"]), (1, "FAIL"))
        self.assertEqual([c["name"] for c in report["checks"] if not c["passed"]], ["dmesg_restrict"])

    def test_vulnerable_cpu(self):
        code, report = self.audit(status="Vulnerable: mitigation unavailable")
        self.assertEqual((code, report["verdict"]), (1, "FAIL"))
        self.assertFalse(report["vulnerabilities"][0]["passed"])


class DependencyFreshnessTests(unittest.TestCase):
    def test_fresh_and_stale(self):
        today = datetime.now(timezone.utc).date()
        with tempfile.TemporaryDirectory() as directory:
            for name, age in (("fresh", 0), ("stale", 91)):
                (Path(directory) / f"{name}.json").write_text(json.dumps({
                    "current": {"date": str(today - timedelta(days=age))},
                }))
            result = run("aq-dep-freshness", "--pins-dir", directory, "--max-age-days", 90)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual([pin["name"] for pin in report["fresh_pins"]], ["fresh"])
        self.assertEqual([pin["name"] for pin in report["stale_pins"]], ["stale"])
        self.assertEqual(report["reciprocity_policy"], "propose-not-push")

    def test_draft_pr_body(self):
        result = run("aq-dep-freshness", "--draft-pr-body", "example-pin")
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ("example-pin", "Upstream changes reviewed", "validated the live config"):
            self.assertIn(text, result.stdout)


if __name__ == "__main__":
    unittest.main()
