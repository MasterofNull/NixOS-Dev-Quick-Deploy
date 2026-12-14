#!/usr/bin/env python3
"""Tests for scripts/governance/check-cargo-deny-ignore-expiry.py."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "governance" / "check-cargo-deny-ignore-expiry.py"
spec = importlib.util.spec_from_file_location("expiry", SCRIPT)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def run(body: str) -> list[str]:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "deny.toml"
        p.write_text(body, encoding="utf-8")
        return mod.check(p, date.today())


def entry(days: int | None) -> str:
    reason = "r" if days is None else f"no upstream fix released yet; expires: {date.today() + timedelta(days=days)}"
    return f'[advisories]\nignore = [{{ id = "RUSTSEC-2099-0001", reason = "{reason}" }}]\n'


class Expiry(unittest.TestCase):
    def test_empty_ok(self) -> None:
        self.assertEqual(run("[advisories]\nignore = []\n"), [])

    def test_valid_ok(self) -> None:
        self.assertEqual(run(entry(30)), [])

    def test_missing_expiry_fails(self) -> None:
        self.assertTrue(run(entry(None)))

    def test_expiry_only_reason_fails(self) -> None:
        d = date.today() + timedelta(days=30)
        body = f'[advisories]\nignore = [{{ id = "RUSTSEC-2099-0001", reason = "expires: {d}" }}]\n'
        self.assertTrue(run(body))

    def test_bare_string_fails(self) -> None:
        self.assertTrue(run('[advisories]\nignore = ["RUSTSEC-2099-0001"]\n'))

    def test_expired_fails(self) -> None:
        self.assertTrue(run(entry(-1)))

    def test_over_90_days_fails(self) -> None:
        self.assertTrue(run(entry(91)))
        self.assertEqual(run(entry(90)), [])


if __name__ == "__main__":
    unittest.main()
