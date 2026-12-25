#!/usr/bin/env python3
"""Top 10 Tasks #7 & #9 validation tests.

Verifies:
1. Task #7 (FE-9 / SARIA): `--slot-save-path` is supported by the live `llama-server --help`
   and wired to `/var/lib/llama-cpp/kv-cache` in `nix/modules/roles/ai-stack.nix` with
   `StateDirectory` / `tmpfiles` and valid Nix syntax (`nix-instantiate --parse`).
2. Task #9 (`aq-research --live` GitHub query-expansion fallback):
   - Unit test of `_distill_github_query` prioritizing technical proper nouns / acronyms.
   - Unit test of `_fetch_github_prior_art` fallback when an exact 6-8 word query returns 0 repos.
   - Live CLI test: `aq-research --mode prior-art --live "NixOS COSMIC Quickshell developer desktop Wayland" --json`
     confirming `len(live.results) > 0`.
3. Zero regressions in `test-aq-research-v2.py` and `test-wave4d-frontier.py`.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
AI_STACK_NIX = REPO_ROOT / "nix" / "modules" / "roles" / "ai-stack.nix"
AQ_RESEARCH_PATH = REPO_ROOT / "scripts" / "ai" / "aq-research"
TEST_AQ_RESEARCH_V2 = REPO_ROOT / "scripts" / "testing" / "test-aq-research-v2.py"
TEST_WAVE4D_FRONTIER = REPO_ROOT / "scripts" / "testing" / "test-wave4d-frontier.py"


def _load_aq_research():
    loader = importlib.machinery.SourceFileLoader("aq_research_top10", str(AQ_RESEARCH_PATH))
    spec = importlib.util.spec_from_loader("aq_research_top10", loader)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _find_llama_server() -> str | None:
    found = shutil.which("llama-server")
    if found:
        return found
    try:
        proc = subprocess.run(
            ["systemctl", "cat", "llama-cpp.service"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        m = re.search(r"(/nix/store/[^\s]+llama-server)", proc.stdout)
        if m:
            return m.group(1)
    except OSError:
        pass
    return None


aq = _load_aq_research()


class TestTop10InferenceAndResearch(unittest.TestCase):
    def test_slot_save_path_supported_and_wired_in_ai_stack_nix(self) -> None:
        nix_text = AI_STACK_NIX.read_text(encoding="utf-8")
        self.assertIn("--slot-save-path", nix_text)
        self.assertIn("/var/lib/llama-cpp/kv-cache", nix_text)
        self.assertIn("llama-cpp/kv-cache", nix_text)

        llama_bin = _find_llama_server()
        if llama_bin is not None:
            proc = subprocess.run(
                [llama_bin, "--help"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            help_text = proc.stdout + "\n" + proc.stderr
            self.assertEqual(proc.returncode, 0, f"llama-server --help failed: {help_text[:300]}")
            self.assertIn("--slot-save-path", help_text, "Live llama-server --help missing --slot-save-path")
        elif os.environ.get("CI") != "true":
            self.assertIsNotNone(llama_bin, "Could not locate live llama-server binary")

        if shutil.which("nix-instantiate"):
            parse_proc = subprocess.run(
                ["nix-instantiate", "--parse", str(AI_STACK_NIX)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                parse_proc.returncode,
                0,
                f"nix-instantiate --parse failed:\n{parse_proc.stderr}",
            )

    def test_distill_github_query_prioritizes_technical_nouns(self) -> None:
        q1 = aq._distill_github_query(
            "NixOS COSMIC Quickshell developer desktop Wayland",
            max_terms=3,
        )
        self.assertEqual(q1, "NixOS COSMIC Quickshell")

        q2 = aq._distill_github_query(
            "OpenTelemetry eBPF Tetragon runtime security observability tracing",
            max_terms=3,
        )
        self.assertEqual(q2, "OpenTelemetry eBPF Tetragon")

        q3 = aq._distill_github_query(
            "MCP agent durable execution Temporal workflow orchestration",
            max_terms=2,
        )
        self.assertEqual(q3, "MCP Temporal")

    def test_fetch_github_prior_art_expands_on_zero_results(self) -> None:
        seen_urls: list[str] = []

        def fake_http_json(url: str, **kwargs):
            seen_urls.append(url)
            if "NixOS%20COSMIC%20Quickshell%20developer%20desktop%20Wayland" in url:
                return True, {"total_count": 0, "items": []}
            if "NixOS%20COSMIC%20Quickshell" in url:
                return True, {"total_count": 0, "items": []}
            if "NixOS%20COSMIC" in url:
                return True, {
                    "total_count": 2,
                    "items": [
                        {
                            "full_name": "lilyinstarlight/nixos-cosmic",
                            "stargazers_count": 900,
                            "updated_at": "2026-12-01T00:00:00Z",
                            "description": "NixOS module for COSMIC desktop",
                            "html_url": "https://github.com/lilyinstarlight/nixos-cosmic",
                        }
                    ],
                }
            return True, {"total_count": 0, "items": []}

        with mock.patch.object(aq, "_http_json", side_effect=fake_http_json):
            ok, repos, err = aq._fetch_github_prior_art(
                "NixOS COSMIC Quickshell developer desktop Wayland"
            )
        self.assertTrue(ok, err)
        self.assertEqual(err, "")
        self.assertEqual(len(repos), 1)
        self.assertEqual(repos[0]["name"], "lilyinstarlight/nixos-cosmic")
        self.assertEqual(len(seen_urls), 3, f"Expected exact -> 3-term -> 2-term, got {seen_urls}")

    def test_live_cli_prior_art_github_fallback(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(AQ_RESEARCH_PATH),
                "--mode",
                "prior-art",
                "--live",
                "NixOS COSMIC Quickshell developer desktop Wayland",
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        live = data["live"]
        self.assertTrue(live["enabled"])
        self.assertEqual(live["provider"], "github")
        self.assertTrue(live["ok"], f"Live GitHub query failed: {live.get('error')}")
        self.assertGreater(
            len(live["results"]),
            0,
            f"Expected >0 GitHub repos after query-expansion fallback, got: {live}",
        )

    def test_existing_regression_suites(self) -> None:
        for script in (TEST_AQ_RESEARCH_V2, TEST_WAVE4D_FRONTIER):
            proc = subprocess.run(
                [sys.executable, str(script)],
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"{script.name} failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
