#!/usr/bin/env python3
"""Check the Wave-6a configuration and Warp workflow export."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


class Wave6aTests(unittest.TestCase):
    def test_promptfoo_config(self):
        config = yaml.safe_load((ROOT / "config/promptfoo/aq-eval.yaml").read_text())
        self.assertIsInstance(config["description"], str)
        self.assertTrue(all(isinstance(prompt, str) for prompt in config["prompts"]))
        provider, = config["providers"]
        self.assertTrue(provider["id"].startswith("openai:chat:"))
        self.assertEqual(provider["config"]["apiBaseUrl"], "http://127.0.0.1:8085/v1")
        self.assertIs(provider["config"]["passthrough"]["chat_template_kwargs"]["enable_thinking"], False)
        self.assertEqual(len(config["tests"]), 4)
        for case in config["tests"]:
            self.assertTrue(case["description"])
            self.assertTrue(case["vars"]["request"])
            self.assertTrue(case["assert"])
            for assertion in case["assert"]:
                self.assertIn(assertion["type"], {"icontains", "not-icontains", "regex", "is-json"})
                self.assertIn("value", assertion)

    def test_renovate_config(self):
        config = json.loads((ROOT / ".github/renovate.json").read_text())
        self.assertTrue(config["$schema"].endswith("/renovate-schema.json"))
        self.assertEqual(config["extends"], ["config:recommended"])
        self.assertIs(config["automerge"], False)
        self.assertIs(config["nix"]["enabled"], True)
        self.assertEqual(config["prConcurrentLimit"], 5)
        self.assertEqual(
            {manager for rule in config["packageRules"] if rule["pinDigests"] is True
             for manager in rule["matchManagers"]},
            {"cargo", "pep621", "pip_requirements", "github-actions"},
        )

    def test_warp_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            factory = directory / "factory.yaml"
            factory.write_text(
                "blueprint:\n  stages:\n"
                "    research: {worker: researcher}\n"
                "    work:\n      stages:\n"
                "        build: {command: 'echo build'}\n"
                "        validate: {commands: ['echo syntax', 'echo tests']}\n"
            )
            out_dir = directory / "workflows"
            args = [
                sys.executable, ROOT / "scripts/ai/aq-warp-bridge", "--factory", factory,
                "--out-dir", out_dir, "--json",
            ]
            preview = json.loads(subprocess.check_output([*args, "--dry-run"], cwd=ROOT))
            self.assertIs(preview["dry_run"], True)
            self.assertFalse(out_dir.exists())
            result = json.loads(subprocess.check_output(args, cwd=ROOT))
            self.assertIs(result["dry_run"], False)
            self.assertEqual(result["workflows"], preview["workflows"])
            expected = [
                {"name": "work / build", "command": "echo build"},
                {"name": "work / validate (1)", "command": "echo syntax"},
                {"name": "work / validate (2)", "command": "echo tests"},
            ]
            actual = [yaml.safe_load(path.read_text()) for path in sorted(out_dir.glob("*.yaml"))]
            self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
