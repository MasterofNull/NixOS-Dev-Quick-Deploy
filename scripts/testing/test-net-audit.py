#!/usr/bin/env python3
"""Exercise aq-net-audit fixture verdicts through its CLI."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "ai" / "aq-net-audit"


class NetAuditTests(unittest.TestCase):
    def setUp(self):
        self.fixture = {
            "ports": [8080, 8002],
            "listeners": [{"address": "127.0.0.1", "port": 8080}],
            "headers": {
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": "default-src 'self'",
            },
        }

    def check_fixture(self, expected_status, expected_findings):
        with tempfile.TemporaryDirectory() as directory:
            fixture_path = Path(directory) / "fixture.json"
            fixture_path.write_text(json.dumps(self.fixture), encoding="utf-8")
            result = subprocess.run(
                [str(CLI), "--fixture", str(fixture_path)],
                capture_output=True,
                text=True,
                timeout=10,
            )
        self.assertEqual(result.returncode, expected_status, result.stderr or result.stdout)
        self.assertEqual(json.loads(result.stdout), {
            "verdict": "FAIL" if expected_status else "PASS",
            "findings": expected_findings,
            "checked_ports": [8002, 8080],
        })

    def test_pass(self):
        self.check_fixture(0, [])

    def test_non_loopback_binding(self):
        self.fixture["listeners"][0]["address"] = "0.0.0.0"
        self.check_fixture(1, [{"code": "non_loopback_binding", "address": "0.0.0.0", "port": 8080}])

    def test_wildcard_cors_with_credentials(self):
        self.fixture["headers"].update({
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Credentials": "true",
        })
        self.check_fixture(1, [{"code": "wildcard_cors_with_credentials"}])

    def test_missing_security_header(self):
        del self.fixture["headers"]["Content-Security-Policy"]
        self.check_fixture(1, [{
            "code": "missing_or_invalid_security_header",
            "header": "content-security-policy",
        }])


if __name__ == "__main__":
    unittest.main()
