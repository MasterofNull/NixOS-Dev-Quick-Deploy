#!/usr/bin/env python3
"""Tests for Open Factory Spec Domain Packs (contracts/factory-domain-pack-v1.json & factory/packs/)."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "contracts" / "factory-domain-pack-v1.json"
CATALOG_PATH = REPO_ROOT / "factory" / "packs" / "packs-catalog.json"
FACTORY_YAML = REPO_ROOT / "factory" / "factory.yaml"


class TestFactoryDomainPacks(unittest.TestCase):
    def test_schema_and_catalog_exist(self) -> None:
        self.assertTrue(SCHEMA_PATH.exists(), f"Missing schema {SCHEMA_PATH}")
        self.assertTrue(CATALOG_PATH.exists(), f"Missing catalog {CATALOG_PATH}")
        self.assertTrue(FACTORY_YAML.exists(), f"Missing Open Factory Spec {FACTORY_YAML}")

    def test_active_domain_packs_conform_to_schema_and_exist(self) -> None:
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        required = set(schema["required"])
        id_pat = re.compile(schema["properties"]["pack_id"]["pattern"])
        valid_statuses = set(schema["properties"]["status"]["enum"])
        valid_iso = set(schema["properties"]["isolation_mode"]["enum"])

        active_count = 0
        for entry in catalog["packs"]:
            self.assertIn(entry["status"], valid_statuses)
            self.assertRegex(entry["pack_id"], id_pat)
            if entry["status"] == "active":
                active_count += 1
                manifest_path = REPO_ROOT / entry["manifest"]
                self.assertTrue(manifest_path.exists(), f"Missing active pack manifest: {manifest_path}")
                pack = json.loads(manifest_path.read_text(encoding="utf-8"))
                self.assertTrue(required.issubset(pack.keys()), f"Missing required keys in {manifest_path}")
                self.assertEqual(pack["schema_version"], "1.0.0")
                self.assertIn(pack["isolation_mode"], valid_iso)
                self.assertTrue((REPO_ROOT / pack["entry_manifest"]).exists(), pack["entry_manifest"])
                self.assertTrue((REPO_ROOT / pack["parity_test"]).exists(), pack["parity_test"])
                for layer in pack["layers"]:
                    self.assertTrue((REPO_ROOT / layer).exists(), f"Missing layer path: {layer}")
        self.assertGreaterEqual(active_count, 1)


if __name__ == "__main__":
    unittest.main()
