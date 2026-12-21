#!/usr/bin/env python3
"""Validate enabled external MCP candidates stay pinned and bounded."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PLAYWRIGHT_LAUNCHER = ROOT / "scripts/ai/mcp-playwright-sandboxed"


def load_json(path: str):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def assert_playwright_config(entry: dict) -> None:
    args = entry.get("args") or []
    joined = " ".join(args)
    assert str(entry.get("command", "")).endswith("scripts/ai/mcp-playwright-sandboxed"), "Playwright must use the sandboxed launcher"
    assert "-y" not in args and "@playwright/mcp" not in joined, "npx chain is obsolete; the server is the Nix playwright-mcp binary"
    assert "--allow-unrestricted-file-access" not in args, "unrestricted file access must remain disabled"
    assert "--no-sandbox" not in args, "browser sandbox must not be disabled"
    assert "--isolated" in args, "Playwright MCP must use isolated browser context"
    assert "--headless" in args, "Playwright MCP must run headless by default"
    assert "--block-service-workers" in args, "service workers must be blocked"
    assert "--allowed-origins" in args, "allowed origins must be explicit"


def assert_playwright_enabled(candidate: dict) -> None:
    assert candidate["state"] == "enabled"
    assert candidate["review_status"] == "accepted-with-mitigations"
    assert candidate["pinned_version"] == "nixpkgs"
    assert not candidate.get("blocked_reason")
    assert candidate["permissions"]["secrets"] is False
    assert candidate["permissions"]["writes"] is False

    launcher = PLAYWRIGHT_LAUNCHER.read_text(encoding="utf-8")
    assert "verify_admission" in launcher and "verify_apparmor_confinement" in launcher
    # The profiles list is root-only; confinement is proven by an attach probe.
    assert 'aa-exec -p "${APPARMOR_PROFILE}" -- cat /proc/self/attr/apparmor/current' in launcher
    assert '"${APPARMOR_PROFILE} (enforce)"' in launcher
    assert 'catalog_doc.get("entries"' in launcher, "capability catalog key is `entries`"
    assert '"${real_bin}" != /nix/store/*' in launcher, "server binary must resolve into /nix/store"
    assert "npx" not in launcher.split("set -euo pipefail", 1)[1], "no npx execution path"
    assert (
        'aa-exec -p "${APPARMOR_PROFILE}" -- "${real_bin}" --output-dir "${run_home}/output" "$@"'
        in launcher
    ), "Playwright MCP must write output under its private AppArmor-permitted run home"
    assert "lib/mcp_tool_filter.py" in launcher, "runtime tool_allowlist filter must wrap the server"
    assert 'export HOME="${run_home}"' in launcher and "XDG_CONFIG_HOME" in launcher
    assert "exec systemd-run --user" not in launcher, "unverified user-scope fallback must not execute Playwright"

    stale = subprocess.run(
        [str(PLAYWRIGHT_LAUNCHER), "-y", "@playwright/mcp@0.0.76", "--headless"],
        cwd=ROOT, text=True, capture_output=True, check=False, timeout=10,
    )
    assert stale.returncode != 0, "stale npx-style args must be refused"


def assert_rea_config(entry: dict) -> None:
    args = entry.get("args") or []
    assert "rea" in args
    assert "scripts/ai/mcp-rea-sandboxed" in entry.get("command", "") or "mcp-rea-sandboxed" in entry.get("command", "")

def assert_semgrep_config(entry: dict) -> None:
    # Nix-provided `semgrep mcp`; the uvx semgrep-mcp package is deprecated upstream.
    env = entry.get("env") or {}
    # The launcher execs the Nix `semgrep mcp` behind the runtime tool_allowlist filter.
    assert str(entry.get("command", "")).endswith("scripts/ai/mcp-semgrep-filtered"), "Semgrep MCP must use the filtered launcher"
    assert entry.get("args") == [], "Semgrep MCP launcher takes no args"
    assert "SEMGREP_APP_TOKEN" not in env, "Semgrep cloud token must not be configured"
    # Default tracing exports git user/repo/branch to Semgrep's collector.
    assert env.get("SEMGREP_MCP_DISABLE_TRACING") == "true", "Semgrep MCP tracing must be disabled"
    assert env.get("SEMGREP_SEND_METRICS") == "off", "Semgrep metrics must be off"


def assert_enabled_candidate(entry: dict, update_plan: str) -> None:
    # Assert the update mechanism, not a frozen version: a version literal here would be a pin
    # with no update plan and break on every refresh (owner 2026-12-18).
    assert entry["state"] == "enabled"
    assert entry.get("pinned_version"), f"{entry['id']} must record its reviewed version"
    assert entry.get("update_plan") == update_plan, f"{entry['id']} update_plan {entry.get('update_plan')!r} != {update_plan!r}"
    assert entry["review_status"] == "accepted-with-mitigations"
    assert entry.get("mitigations"), f"{entry['id']} must document mitigations"


def assert_understand_graph_complete() -> None:
    # The graph is a generated, untracked artifact: build it from the repo to prove the
    # producer works (deterministic, no LLM), instead of trusting whatever file is on disk.
    # In fast harness/stub mode (AQ_TEST_FORCE_STUB=1), reuse the freshly generated graph if present.
    import os
    import subprocess
    import tempfile
    existing_graph = ROOT / ".understand-anything" / "knowledge-graph.json"
    if os.environ.get("AQ_TEST_FORCE_STUB") == "1" and existing_graph.exists():
        payload = json.loads(existing_graph.read_text(encoding="utf-8"))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            graph = Path(tmp) / "knowledge-graph.json"
            subprocess.run([str(ROOT / "scripts/ai/aq-graph-build"), "--root", str(ROOT), "--out", str(graph)],
                           check=True, capture_output=True, timeout=300)
            payload = json.loads(graph.read_text(encoding="utf-8"))
    nodes = payload.get("nodes") or []
    edges = payload.get("edges") or []
    metadata = payload.get("metadata") or {}
    assert nodes, "Understand-Anything graph must contain nodes"
    assert edges, "Understand-Anything graph must contain edges"
    assert metadata.get("total_nodes") == len(nodes), "graph node count must match tracked metadata"
    assert metadata.get("total_edges") == len(edges), "graph edge count must match tracked metadata"
    assert metadata.get("generator") == "aq-graph-build" and metadata.get("git_head"), \
        "graph must record its deterministic generator and source commit"


def main() -> int:
    claude = load_json(".claude/settings.json")
    gemini = load_json(".gemini/settings.json")
    continue_cfg = load_json("ai-stack/continue/config.json")
    registry = load_json("config/agent-capability-intake-candidates.json")

    assert_playwright_config(claude["mcpServers"]["playwright"])
    assert_playwright_config(gemini["mcpServers"]["playwright"])
    cont_pw = next(item for item in continue_cfg["mcpServers"] if item["name"] == "Playwright MCP")
    assert_playwright_config(cont_pw)
    assert_rea_config(claude["mcpServers"]["rea"])
    assert_rea_config(gemini["mcpServers"]["rea"])
    cont_rea = next(item for item in continue_cfg["mcpServers"] if item["name"] == "REA MCP")
    assert_rea_config(cont_rea)
    assert_rea_config(load_json(".mcp.json")["mcpServers"]["rea"])
    assert_semgrep_config(load_json(".mcp.json")["mcpServers"]["semgrep"])
    assert_semgrep_config(claude["mcpServers"]["semgrep"])
    assert_semgrep_config(gemini["mcpServers"]["semgrep"])
    cont_semgrep = next(item for item in continue_cfg["mcpServers"] if item["name"] == "Semgrep MCP")
    assert_semgrep_config(cont_semgrep)

    candidates = {item["id"]: item for item in registry["candidates"]}
    assert_playwright_enabled(candidates["playwright-mcp"])
    assert_playwright_config(candidates["playwright-mcp"]["install"])
    assert_enabled_candidate(candidates["github-mcp-readonly"], "nixpkgs-flake-lock")
    assert candidates["github-mcp-readonly"]["install"]["command"] == "scripts/ai/mcp-github-server"
    assert "--read-only" in (ROOT / "scripts/ai/mcp-github-server").read_text()
    assert candidates["github-mcp-readonly"]["permissions"]["writes"] is False
    assert_enabled_candidate(candidates["semgrep-mcp"], "nixpkgs-flake-lock")
    assert candidates["semgrep-mcp"]["install"]["command"] == "scripts/ai/mcp-semgrep-filtered"
    assert "mcp --transport stdio" in (ROOT / "scripts/ai/mcp-semgrep-filtered").read_text()
    assert candidates["semgrep-mcp"]["permissions"]["secrets"] is False
    assert_enabled_candidate(candidates["mcp-admission-controller"], "in-repo")
    assert candidates["mcp-admission-controller"]["permissions"]["network"] is False
    assert candidates["mcp-admission-controller"]["permissions"]["secrets"] is False
    assert_enabled_candidate(candidates["trivy"], "nixpkgs-flake-lock")
    assert "--skip-db-update" in candidates["trivy"]["install"]["args"]
    assert candidates["trivy"]["permissions"]["secrets"] is False
    assert_enabled_candidate(candidates["observability-query-skill"], "in-repo")
    assert candidates["observability-query-skill"]["install"]["command"] == "aq-report"
    assert candidates["observability-query-skill"]["permissions"]["network"] == "localhost"
    assert_enabled_candidate(candidates["nixos-specialist-tool-pack"], "nixpkgs-flake-lock")
    assert candidates["nixos-specialist-tool-pack"]["install"]["command"] == "scripts/governance/nix-static-analysis.sh"
    assert_enabled_candidate(candidates["osv-scanner"], "nixpkgs-flake-lock")
    assert candidates["osv-scanner"]["install"]["command"] == "osv-scanner"
    assert candidates["osv-scanner"]["permissions"]["secrets"] is False
    assert_enabled_candidate(candidates["syft-grype"], "nixpkgs-flake-lock")
    assert candidates["syft-grype"]["install"]["command"] == "syft"
    assert candidates["syft-grype"]["permissions"]["secrets"] is False
    # partial: queries live, graph stale pending regeneration (Rule: catalog honesty)
    graph_layer = candidates["code-intelligence-graph-layer"]
    assert graph_layer["state"] == "partial"
    assert graph_layer["pinned_version"] == "understand-anything-54754a6+graph-2026-07-01"
    assert graph_layer["review_status"] == "accepted-with-mitigations"
    assert graph_layer.get("mitigations")
    assert graph_layer["tool_allowlist"] == ["graph_query"]
    assert_understand_graph_complete()

    print("PASS: enabled external MCP candidates are pinned and bounded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
