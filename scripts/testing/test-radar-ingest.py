#!/usr/bin/env python3
"""
test-radar-ingest.py — Verification suite for aq-radar-ingest (list + discover).

Runs against a temp copy of the registry so the tracked config is never touched.
`scan` is excluded: it needs the network and writes under .agent/research/.
"""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest.mock
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
CLI = ROOT / "scripts/ai/aq-radar-ingest"
REGISTRY = ROOT / "config/frontier-radar-registry.json"


def _load_cli_module():
    loader = SourceFileLoader("aq_radar_ingest", str(CLI))
    spec = importlib.util.spec_from_loader("aq_radar_ingest", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_radar_lifecycle():
    assert CLI.is_file() and os.access(CLI, os.X_OK), "CLI missing or non-executable"

    with tempfile.TemporaryDirectory() as tmp:
        reg = Path(tmp) / "registry.json"
        shutil.copyfile(REGISTRY, reg)
        env = {**os.environ, "AQ_RADAR_REGISTRY_PATH": str(reg),
               "AQ_RADAR_STATE_PATH": str(Path(tmp) / "state.json")}

        res_list = subprocess.run([sys.executable, str(CLI), "list"], capture_output=True, text=True, env=env)
        assert res_list.returncode == 0
        assert "Frontier Radar Registry" in res_list.stdout
        assert "cisa-kev" in res_list.stdout

        res_disc = subprocess.run([
            sys.executable, str(CLI), "discover",
            "--id", "test-discovered-lab",
            "--name", "Test Frontier Lab",
            "--category", "discovered_targets",
            "--url", "https://example.org/feed.xml",
            "--type", "rss",
            "--trust-tier", "tier2_peer_reviewed",
            "--context", "Automated test discovery",
        ], capture_output=True, text=True, env=env)
        assert res_disc.returncode == 0
        assert "Dynamically registered new radar source" in res_disc.stdout

        data = json.loads(reg.read_text(encoding="utf-8"))
        assert "test-discovered-lab" in [s["id"] for s in data["sources"]]
    print("PASS: aq-radar-ingest lifecycle (list, discover, persistence) verified")


def test_keyword_scoring():
    mod = _load_cli_module()

    # Test CVE and OS systems confinement keywords
    score, matches, domains = mod.score_text_relevance(
        "[CVE-2026-1234] Linux kernel privilege escalation vulnerability in pypdf",
        "A memory corruption overflow bypass in the kernel module"
    )
    assert score >= 0.25, f"Expected score >= 0.25, got {score}"
    assert "os_systems_confinement" in domains, f"Expected os_systems_confinement in {domains}"
    assert any(k in matches for k in ("cve", "vulnerability", "kernel", "linux", "privilege escalation"))

    # Test agentic architecture keywords
    score_agent, matches_agent, domains_agent = mod.score_text_relevance(
        "IndyDevDan Tiny Software Factory with MCP and Claude Code",
        "Building coding agent harnesses with context window management"
    )
    assert score_agent >= 0.25, f"Expected score >= 0.25, got {score_agent}"
    assert "agentic_architecture" in domains_agent, f"Expected agentic_architecture in {domains_agent}"
    assert any(k in matches_agent for k in ("mcp", "software factory", "coding agent", "claude code", "indydevdan", "context window"))

    # Test agentic CI/CD gates keywords
    score_cicd, matches_cicd, domains_cicd = mod.score_text_relevance(
        "GitHub Next gh-aw Continuous AI and Agentic CI/CD Workflows",
        "Enforcing quality gate verification loop with pre-commit semgrep static analysis and dagger container-use"
    )
    assert score_cicd >= 0.25, f"Expected score >= 0.25, got {score_cicd}"
    assert "agentic_cicd_gates" in domains_cicd, f"Expected agentic_cicd_gates in {domains_cicd}"
    assert any(k in matches_cicd for k in ("ci/cd", "continuous ai", "quality gate", "semgrep", "dagger", "container-use"))

    print("PASS: multi-domain keyword relevance scoring verified (CVE + Agentic + CI/CD Gates)")


def test_fetch_security_advisories():
    mod = _load_cli_module()

    # 1. CISA KEV sorting by dateAdded descending
    cisa_payload = {
        "vulnerabilities": [
            {"cveID": "CVE-2021-0001", "vulnerabilityName": "Old Vuln", "shortDescription": "Old vuln desc", "dateAdded": "2021-01-01"},
            {"cveID": "CVE-2026-9999", "vulnerabilityName": "New Vuln", "shortDescription": "New vuln desc", "dateAdded": "2026-11-01"},
            {"cveID": "CVE-2024-5555", "vulnerabilityName": "Mid Vuln", "shortDescription": "Mid vuln desc", "dateAdded": "2024-06-15"},
        ]
    }

    class MockResp:
        def __init__(self, data_bytes): self._data = data_bytes
        def read(self): return self._data
        def __enter__(self): return self
        def __exit__(self, *args): pass

    with unittest.mock.patch("urllib.request.urlopen") as mock_url:
        mock_url.return_value = MockResp(json.dumps(cisa_payload).encode("utf-8"))
        items = mod.fetch_security_advisories("cisa-kev", "https://example.com/cisa.json", limit=2)
        assert len(items) == 2, f"Expected 2 items, got {len(items)}"
        assert items[0]["id"] == "CVE-2026-9999", f"Expected CVE-2026-9999 first, got {items[0]['id']}"
        assert items[0]["published"] == "2026-11-01"
        assert items[1]["id"] == "CVE-2024-5555"

    # 2. NixOS security advisories parsing
    nixos_payload = [
        {
            "ghsa_id": "GHSA-abcd-1234",
            "summary": "Nixpkgs package advisory",
            "description": "Critical security flaw in nixpkgs derivation",
            "html_url": "https://github.com/NixOS/nixpkgs/security/advisories/GHSA-abcd-1234",
            "published_at": "2026-10-30T00:00:00Z",
            "severity": "high"
        }
    ]
    with unittest.mock.patch("urllib.request.urlopen") as mock_url:
        mock_url.return_value = MockResp(json.dumps(nixos_payload).encode("utf-8"))
        items = mod.fetch_security_advisories("nixos-security-advisories", "https://api.github.com/repos/NixOS/nixpkgs/security-advisories", limit=5)
        assert len(items) == 1
        assert items[0]["id"] == "GHSA-abcd-1234"
        assert items[0]["severity"] == "high"

    # 3. Kernel.org releases parsing
    kernel_payload = {
        "releases": [
            {
                "version": "6.12.1",
                "moniker": "stable",
                "iseol": False,
                "source": "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.1.tar.xz",
                "released": {"isodate": "2026-11-01"}
            }
        ]
    }
    with unittest.mock.patch("urllib.request.urlopen") as mock_url:
        mock_url.return_value = MockResp(json.dumps(kernel_payload).encode("utf-8"))
        items = mod.fetch_security_advisories("kernel-org-releases", "https://www.kernel.org/releases.json", limit=5)
        assert len(items) == 1
        assert items[0]["id"] == "linux-kernel-6.12.1"
        assert "6.12.1" in items[0]["title"]
        assert items[0]["published"] == "2026-11-01"
        assert items[0]["severity"] == "info"

    print("PASS: fetch_security_advisories (CISA KEV sort, NixOS advisories, Kernel releases) verified")


def test_fetch_youtube_atom_feed():
    mod = _load_cli_module()

    yt_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/">
  <entry>
    <id>yt:video:dQw4w9WgXcQ</id>
    <yt:videoId>dQw4w9WgXcQ</yt:videoId>
    <title>Building Software Factories with Coding Agents</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=dQw4w9WgXcQ"/>
    <published>2026-10-25T12:00:00+00:00</published>
    <media:group>
      <media:description>In this video we explore MCP tools and harness architectures.</media:description>
    </media:group>
  </entry>
</feed>
"""

    class MockResp:
        def __init__(self, data_bytes): self._data = data_bytes
        def read(self): return self._data
        def __enter__(self): return self
        def __exit__(self, *args): pass

    with unittest.mock.patch("urllib.request.urlopen") as mock_url:
        mock_url.return_value = MockResp(yt_xml)
        papers = mod.fetch_arxiv_papers("https://www.youtube.com/feeds/videos.xml?channel_id=xyz", limit=5)
        assert len(papers) == 1, f"Expected 1 entry, got {len(papers)}"
        entry = papers[0]
        assert entry["arxiv_id"] == "yt-dQw4w9WgXcQ", f"Expected yt-dQw4w9WgXcQ, got {entry['arxiv_id']}"
        assert entry["title"] == "Building Software Factories with Coding Agents"
        assert entry["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        assert entry["summary"] == "In this video we explore MCP tools and harness architectures."
        assert entry["published"] == "2026-10-25T12:00:00+00:00"

    print("PASS: YouTube Atom feed parsing in fetch_arxiv_papers verified")


def test_fetch_rss2_and_atom_content():
    mod = _load_cli_module()

    class MockResp:
        def __init__(self, data_bytes): self._data = data_bytes
        def read(self): return self._data
        def __enter__(self): return self
        def __exit__(self, *args): pass

    # 1. RSS 2.0 (<rss><channel><item>)
    rss2_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Security CI Blog</title>
    <link>https://blog.example.com</link>
    <description>Feed description</description>
    <item>
      <title>Static Analysis Verification Loop for Coding Agents</title>
      <link>https://blog.example.com/posts/static-analysis-verification</link>
      <guid>https://blog.example.com/posts/static-analysis-verification</guid>
      <pubDate>Mon, 02 Nov 2026 12:00:00 GMT</pubDate>
      <description><![CDATA[<p>How we use <b>Semgrep</b> and <i>CodeQL</i> in agentic CI/CD gates.</p>]]></description>
    </item>
  </channel>
</rss>
"""
    with unittest.mock.patch("urllib.request.urlopen") as mock_url:
        mock_url.return_value = MockResp(rss2_xml)
        papers = mod.fetch_arxiv_papers("https://blog.example.com/feed/", limit=5)
        assert len(papers) == 1, f"Expected 1 entry, got {len(papers)}"
        item = papers[0]
        assert item["title"] == "Static Analysis Verification Loop for Coding Agents"
        assert item["url"] == "https://blog.example.com/posts/static-analysis-verification"
        assert item["arxiv_id"] == "static-analysis-verification"
        assert "<p>" not in item["summary"]
        assert "Semgrep" in item["summary"] and "CodeQL" in item["summary"]

    # 2. Atom <content> fallback (GitHub commits/releases atom feeds)
    atom_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>tag:github.com,2008:Repository/123/Release/456</id>
    <title>gh-aw v0.5.0: Agentic Quality Gate Verification</title>
    <link rel="alternate" href="https://github.com/githubnext/gh-aw/releases/tag/v0.5.0"/>
    <published>2026-11-01T10:00:00Z</published>
    <content type="html"><![CDATA[<div>Automated <b>pre-commit</b> checks and <i>merge gate</i> runner for coding agents.</div>]]></content>
  </entry>
</feed>
"""
    with unittest.mock.patch("urllib.request.urlopen") as mock_url:
        mock_url.return_value = MockResp(atom_xml)
        papers = mod.fetch_arxiv_papers("https://github.com/githubnext/gh-aw/releases.atom", limit=5)
        assert len(papers) == 1, f"Expected 1 entry, got {len(papers)}"
        entry = papers[0]
        assert entry["title"] == "gh-aw v0.5.0: Agentic Quality Gate Verification"
        assert entry["url"] == "https://github.com/githubnext/gh-aw/releases/tag/v0.5.0"
        assert "<div>" not in entry["summary"]
        assert "pre-commit" in entry["summary"] and "merge gate" in entry["summary"]

    print("PASS: RSS 2.0 and Atom <content> fallback parsing verified")


def test_cross_catalog_federation():
    mod = _load_cli_module()
    # When AQ_RADAR_REGISTRY_PATH is not set, load_registry merges sources.yaml RSS/arxiv-feed items
    data = mod.load_registry()
    source_ids = {s["id"] for s in data.get("sources", [])}
    assert "indydevdan-youtube" in source_ids
    assert "simonscrapes-youtube" in source_ids
    assert "sharbel-youtube" in source_ids
    assert "colemedin-youtube" in source_ids
    print("PASS: cross-catalog federation (sources.yaml -> registry) verified")


def main():
    test_radar_lifecycle()
    test_keyword_scoring()
    test_fetch_security_advisories()
    test_fetch_youtube_atom_feed()
    test_fetch_rss2_and_atom_content()
    test_cross_catalog_federation()
    print("ALL RADAR INGEST TESTS PASSED")


if __name__ == "__main__":
    main()
