#!/usr/bin/env python3
"""Tests for aq-research v2 (local paper/notes search, unified source scoring, live connectors, memory schema)."""
from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
AQ_RESEARCH_PATH = REPO_ROOT / "scripts" / "ai" / "aq-research"


def _load_aq_research():
    loader = importlib.machinery.SourceFileLoader("aq_research_v2", str(AQ_RESEARCH_PATH))
    spec = importlib.util.spec_from_loader("aq_research_v2", loader)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


aq = _load_aq_research()


class TestAqResearchV2(unittest.TestCase):
    def test_local_papers_finds_saria_harnessmm_actionrag(self) -> None:
        saria_hits = aq._search_local_papers(REPO_ROOT, "KV caching", aq._keywords("KV caching"))
        saria_ids = [p["arxiv_id"] for p in saria_hits]
        self.assertIn("2610.31169v1", saria_ids, f"Expected SARIA 2610.31169v1 in {saria_ids}")

        harness_hits = aq._search_local_papers(REPO_ROOT, "HarnessMM", aq._keywords("HarnessMM"))
        self.assertTrue(
            any("harnessmm" in (p["title"] + " " + p["summary"]).lower() for p in harness_hits),
            f"Expected HarnessMM paper in {harness_hits}",
        )

        action_hits = aq._search_local_papers(REPO_ROOT, "ActionRAG", aq._keywords("ActionRAG"))
        self.assertTrue(
            any("actionrag" in (p["title"] + " " + p["summary"]).lower() for p in action_hits),
            f"Expected ActionRAG paper in {action_hits}",
        )

    def test_score_sources_unified_registry_counts(self) -> None:
        summary = aq.score_sources(REPO_ROOT)
        self.assertEqual(summary["version"], "2.0")
        self.assertGreater(summary["total_sources"], 80)
        self.assertGreater(summary["per_registry"]["sources_yaml"], 0)
        self.assertGreater(summary["per_registry"]["frontier_radar_registry"], 0)
        self.assertGreater(summary["per_registry"]["curated_web_research_sources"], 0)
        self.assertEqual(
            summary["total_sources"],
            sum(summary["per_registry"].values()),
        )
        self.assertTrue(summary["by_pillar"])
        self.assertTrue(summary["by_trust_tier"])
        self.assertGreater(summary["backlog"]["total_items"], 0)
        self.assertIsNotNone(summary["backlog"]["adopt_rate"])

    def test_parse_github_search_response(self) -> None:
        sample = {
            "items": [
                {
                    "full_name": "LMCache/LMCache",
                    "stargazers_count": 4200,
                    "updated_at": "2026-12-01T00:00:00Z",
                    "description": "KV cache layer for LLM serving",
                    "html_url": "https://github.com/LMCache/LMCache",
                }
            ]
        }
        parsed = aq._parse_github_search_response(sample)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["name"], "LMCache/LMCache")
        self.assertEqual(parsed[0]["stars"], 4200)
        self.assertEqual(parsed[0]["url"], "https://github.com/LMCache/LMCache")

    def test_parse_arxiv_atom_xml(self) -> None:
        sample_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>http://arxiv.org/abs/2610.31169v1</id>
            <published>2026-10-22T12:25:27Z</published>
            <title>SARIA: Persistence-Aware KV Caching</title>
            <summary>Selective admission and reload for KV cache blocks.</summary>
            <link title="pdf" href="https://arxiv.org/pdf/2610.31169v1" rel="related" type="application/pdf"/>
          </entry>
        </feed>
        """
        parsed = aq._parse_arxiv_atom(sample_xml)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["id"], "2610.31169v1")
        self.assertIn("SARIA", parsed[0]["title"])
        self.assertEqual(parsed[0]["pdf_url"], "https://arxiv.org/pdf/2610.31169v1")

    def test_live_connectors_graceful_fallback_on_network_error(self) -> None:
        with mock.patch.object(aq, "_http_json", return_value=(False, {"error": "timeout"})):
            ok, results, err = aq._fetch_github_prior_art("kv cache")
            self.assertFalse(ok)
            self.assertEqual(results, [])
            self.assertIn("timeout", err)

        with mock.patch.object(aq, "_http_text", return_value=(False, "network down")):
            ok, results, err = aq._fetch_arxiv_frontier("kv cache")
            self.assertFalse(ok)
            self.assertEqual(results, [])
            self.assertIn("network down", err)

    def test_save_memory_posts_verified_schema(self) -> None:
        captured: list[dict] = []

        def fake_http_json(url: str, *, method: str = "GET", payload=None, **kwargs):
            if method == "POST" and url.endswith("/api/memory/facts"):
                captured.append(payload)
                return True, {"ok": True}
            return False, {"error": "skipped in test"}

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            args = argparse.Namespace(
                topic="KV caching test",
                topic_pos="",
                mode="frontier",
                live=False,
                score_sources=False,
                save_memory=True,
                json=True,
            )
            with (
                mock.patch.object(aq, "_find_repo_root", return_value=tmp_root),
                mock.patch.object(aq, "_resolve_coordinator_url", return_value="http://127.0.0.1:8003"),
                mock.patch.object(aq, "_http_json", side_effect=fake_http_json),
            ):
                brief = aq.run_research(args)

            self.assertEqual(len(captured), 1)
            facts = captured[0]["facts"]
            self.assertEqual(len(facts), 1)
            self.assertEqual(facts[0]["type"], "research")
            self.assertEqual(facts[0]["source"], "aq-research")
            self.assertEqual(facts[0]["agent_id"], "aq-research")
            self.assertIn("KV caching test", facts[0]["fact"])
            self.assertTrue(Path(brief["saved"]["markdown_path"]).exists())

    def test_cli_json_output_schema_and_saria_hit(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(AQ_RESEARCH_PATH), "--mode", "frontier", "KV caching", "--json"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        for key in (
            "version",
            "topic",
            "mode",
            "timestamp",
            "local_search_ms",
            "synthesis",
            "papers",
            "research_notes",
            "unified_sources",
            "rag_hits",
            "memory_facts",
            "local",
            "live",
            "saved",
        ):
            self.assertIn(key, data)
        paper_ids = [p["arxiv_id"] for p in data["papers"]]
        self.assertIn("2610.31169v1", paper_ids)
        self.assertLess(data["local_search_ms"], 1000.0)


if __name__ == "__main__":
    unittest.main()
