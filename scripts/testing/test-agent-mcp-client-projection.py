#!/usr/bin/env python3
"""Validate that admitted MCPs reach the native Claude and Codex config stores."""

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
import tomllib


ROOT = Path(__file__).resolve().parents[2]
HOME_BASE = ROOT / "nix" / "home" / "base.nix"
CATALOG = ROOT / "config" / "agent-mcp-catalog.json"


def codex_projection_json(repo: str) -> str:
    """Mirror of nix `mcpCodex` (base.nix let-block) for the extracted yq transform."""
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    hybrid_env = {
        "HYBRID_URL": "http://127.0.0.1:8003",
        "AIDB_URL": "http://127.0.0.1:8002",
        "HYBRID_API_KEY_FILE": "/run/secrets/hybrid_coordinator_api_key",
        "AIDB_API_KEY_FILE": "/run/secrets/aidb_api_key",
        "AQ_MCP_TIMEOUT_SCALE": "1",
    }
    out = {}
    for name, spec in catalog["servers"].items():
        if "codex" not in spec["lanes"] or "codex" in spec.get("externally_managed_lanes", []):
            continue
        if "url" in spec:
            entry = {"url": spec["url"]}
        else:
            entry = {"command": spec["command"].replace("{repo}", repo),
                     "args": [a.replace("{repo}", repo) for a in spec["args"]]}
            env = dict(hybrid_env) if spec.get("nix_env") == "hybrid" else {}
            env.update(spec.get("env", {}))
            if env:
                entry["env"] = env
        entry["default_tools_approval_mode"] = spec.get("codex_approval", "prompt")
        out[name] = entry
    return json.dumps(out)


def lane_servers(lane: str) -> dict:
    """Mirror of nix `mcpLaneServers` + `mcpClaude`/`mcpCodex` key sets and entries."""
    if lane == "codex":
        return json.loads(codex_projection_json("/workspace/NixOS-Dev-Quick-Deploy"))
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    out = {}
    for name, spec in catalog["servers"].items():
        if lane not in spec["lanes"] or lane in spec.get("externally_managed_lanes", []):
            continue
        out[name] = {"type": "http", "url": spec["url"]} if "url" in spec else {"type": "stdio", "command": spec["command"]}
        if "nix_env" in spec:
            out[name]["nix_env"] = spec["nix_env"]
    return out


# Every server the pre-catalog base.nix asserted per lane (HEAD of this test) must stay projected.
REQUIRED_SERVERS = {
    "claude": ("hybrid-coordinator", "osint-tools", "github"),
    "codex": ("hybrid-coordinator", "osint-tools", "openaiDeveloperDocs"),
}


def require(text: str, needle: str, message: str) -> None:
    if needle not in text:
        raise AssertionError(message)


def extract_codex_yq_transform(base: str) -> str:
    match = re.search(
        r"""\$\{pkgs\.yq-go\}/bin/yq -p toml -o toml '\n(?P<transform>.*?)\n    ' "\$codex_cfg" > "\$codex_tmp\"""",
        base,
        flags=re.DOTALL,
    )
    if match is None:
        raise AssertionError("could not extract the Home Manager Codex yq transform")
    return (
        match.group("transform")
        .replace("${builtins.toJSON mcpCodex}", codex_projection_json("/workspace/NixOS-Dev-Quick-Deploy"))
        .replace("${repoPath}", "/workspace/NixOS-Dev-Quick-Deploy")
        .replace("${codexDefaultModel}", "test-model")
    )


def test_codex_yq_transform(base: str) -> None:
    yq = shutil.which("yq")
    if yq is None:
        raise AssertionError("MISSING_TOOL: yq is required to validate the actual Codex projection")

    fixture = """
sentinel = "preserve"
approval_policy = "never"
approvals_reviewer = "auto_review"
sandbox_mode = "danger-full-access"

[sandbox_workspace_write]
network_access = false
writable_roots = ["/"]
exclude_slash_tmp = true
exclude_tmpdir_env_var = true

[features]
codex_hooks = true
hooks = false
other_feature = true

[projects."/"]
trust_level = "trusted"

[projects."/existing"]
trust_level = "untrusted"

[mcp_servers.existing]
command = "preserve-me"
"""
    transform = extract_codex_yq_transform(base)
    with tempfile.TemporaryDirectory(prefix="agent-mcp-projection-") as temp_dir:
        source = Path(temp_dir) / "input.toml"

        def project(text: str) -> tuple[str, dict]:
            if not text:
                seed = re.search(r"printf '([^']+)' > \"\$codex_cfg\"", base)
                assert seed is not None, "fresh Codex config must seed a TOML document"
                text = seed.group(1).replace("\\n", "\n")
            source.write_text(text, encoding="utf-8")
            proc = subprocess.run(
                [yq, "-p", "toml", "-o", "toml", transform, str(source)],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            )
            if proc.returncode != 0:
                raise AssertionError(f"actual Codex yq transform failed: {proc.stderr.strip()}")
            parsed = tomllib.loads(proc.stdout)
            assert parsed["approval_policy"] == "on-request"
            assert parsed["approvals_reviewer"] == "user"
            assert parsed["model_auto_compact_token_limit"] == 150000
            return proc.stdout, parsed

        output, projected = project(fixture)
        assert project(output)[1] == projected, "Codex projection must be idempotent"
        fresh_output, fresh = project("")
        assert project(fresh_output)[1] == fresh
        expected_sandbox = {
            "network_access": True,
            "writable_roots": ["/workspace/NixOS-Dev-Quick-Deploy"],
            "exclude_slash_tmp": False,
            "exclude_tmpdir_env_var": False,
        }
        for parsed in (fresh, projected):
            assert parsed["sandbox_mode"] == "workspace-write"
            assert parsed["sandbox_workspace_write"] == expected_sandbox

        for modern_fixture in (
            'default_permissions = ":workspace"\n',
            '[permissions.custom]\nextends = ":workspace"\n'
            '[permissions.custom.network]\nenabled = false\n',
            'default_permissions = "custom"\n'
            '[permissions.custom]\nextends = ":workspace"\n'
            '[permissions.custom.network]\nenabled = true\n',
        ):
            original = tomllib.loads(modern_fixture)
            modern_output, modern = project(modern_fixture)
            assert "sandbox_mode" not in modern
            assert "sandbox_workspace_write" not in modern
            for key in ("permissions", "default_permissions"):
                assert modern.get(key) == original.get(key)
            assert project(modern_output)[1] == modern

    assert projected["sentinel"] == "preserve"
    assert projected["features"]["hooks"] is True
    assert projected["features"]["other_feature"] is True
    assert "codex_hooks" not in projected["features"]
    assert "/" not in projected["projects"]
    assert projected["projects"]["/existing"]["trust_level"] == "untrusted"
    assert (
        projected["projects"]["/workspace/NixOS-Dev-Quick-Deploy"]["trust_level"]
        == "trusted"
    )
    assert projected["mcp_servers"]["existing"]["command"] == "preserve-me"
    assert projected["mcp_servers"]["hybrid-coordinator"]["command"] == "python3"
    assert projected["mcp_servers"]["hybrid-coordinator"]["env"]["HYBRID_URL"].endswith(
        ":8003"
    )
    assert projected["mcp_servers"]["hybrid-coordinator"]["env"]["AIDB_URL"].endswith(
        ":8002"
    )
    assert projected["mcp_servers"]["osint-tools"]["default_tools_approval_mode"] == "prompt"
    # catalog semgrep-mcp lists codex in agent_access; the repo .mcp.json and Gemini config already carry it
    semgrep = projected["mcp_servers"]["semgrep"]
    # semgrep runs behind the runtime tool_allowlist filter launcher
    assert semgrep["command"].endswith("/scripts/ai/mcp-semgrep-filtered")
    assert semgrep["args"] == []
    assert semgrep["env"]["SEMGREP_SEND_METRICS"] == "off"
    assert (
        projected["mcp_servers"]["openaiDeveloperDocs"]["default_tools_approval_mode"]
        == "auto"
    )


def main() -> int:
    base = HOME_BASE.read_text(encoding="utf-8")

    require(
        base,
        "home.activation.reconcileAgentMcpClients",
        "Home Manager must reconcile native agent MCP configuration stores",
    )
    for needle, message in (
        ("builtins.fromJSON (builtins.readFile ../../config/agent-mcp-catalog.json)", "base.nix must read the MCP SSOT catalog"),
        ("builtins.toJSON mcpClaude", "Claude user config must be projected from the catalog"),
        ("builtins.toJSON mcpGemini", "Gemini user config must be projected from the catalog"),
        ("builtins.toJSON mcpOpencode", "opencode config must be projected from the catalog"),
    ):
        require(base, needle, message)
    if (
        "builtins.toJSON { mcpServers = mcpGeneric; }" not in base
        and "builtins.toJSON {mcpServers = mcpGeneric;}" not in base
    ):
        raise AssertionError("generic ~/.mcp config must be projected from the catalog")
    for lane, required in REQUIRED_SERVERS.items():
        projected_lane = lane_servers(lane)
        for server in required:
            assert server in projected_lane, f"{lane} lane must receive MCP server {server} from the catalog"
    assert lane_servers("codex")["hybrid-coordinator"]["env"]["HYBRID_URL"], "Codex hybrid-coordinator needs HYBRID_URL"
    assert lane_servers("claude")["hybrid-coordinator"].get("nix_env") == "hybrid", "Claude hybrid-coordinator must get the hybrid env"
    require(
        base,
        "del(.features.codex_hooks)",
        "Codex reconciliation must remove the deprecated codex_hooks feature key",
    )
    require(
        base,
        ".features.hooks = true",
        "Codex reconciliation must enable the supported hooks feature key",
    )
    require(
        base,
        'del(.projects."/")',
        "Codex reconciliation must not trust every filesystem project through '/'",
    )
    require(
        base,
        '.projects."${repoPath}".trust_level = "trusted"',
        "Codex reconciliation must explicitly trust only the configured repository path",
    )
    require(
        base,
        ".mcp_servers += ${builtins.toJSON mcpCodex}",
        "Codex config must receive the catalog projection",
    )
    require(
        base,
        'HYBRID_URL = "http://127.0.0.1:${toString aiHybridPort}"',
        "MCP projections must derive the coordinator port from the Nix port registry",
    )
    require(
        base,
        'AIDB_URL = "http://127.0.0.1:${toString aiAidbPort}"',
        "MCP projections must derive the AIDB port from the Nix port registry",
    )
    test_codex_yq_transform(base)

    # Repo-scoped lane configs have no nix projection, so they are checked against the SSOT
    # (config/agent-mcp-catalog.json) per lane; .agents/mcp_config.json drifted to 3/7 servers
    # before the 2026-12-18 bring-up sweep caught it.
    catalog = json.loads((ROOT / "config/agent-mcp-catalog.json").read_text(encoding="utf-8"))["servers"]
    for rel, lane in ((".mcp.json", "claude"), (".gemini/settings.json", "gemini"), (".agents/mcp_config.json", "gemini")):
        actual = json.loads((ROOT / rel).read_text(encoding="utf-8")).get("mcpServers", {})
        expected = {n: s for n, s in catalog.items() if lane in s.get("lanes", []) and "url" not in s}
        assert set(actual) == set(expected), (
            f"{rel} ({lane} lane) drifts from agent-mcp-catalog.json: "
            f"missing={sorted(set(expected) - set(actual))} extra={sorted(set(actual) - set(expected))}"
        )
        for name, spec in expected.items():
            # {repo} is an absolute checkout path in the tracked files; match it as any prefix.
            pat = lambda t: re.escape(t).replace(re.escape("{repo}"), r"/\S+")
            got = [actual[name].get("command", ""), *actual[name].get("args", [])]
            want = [spec["command"], *spec.get("args", [])]
            assert len(got) == len(want) and all(re.fullmatch(pat(w), g) for w, g in zip(want, got, strict=True)), (
                f"{rel}:{name} command/args drift from agent-mcp-catalog.json: {got} != {want}"
            )

    print("PASS: native Claude and Codex MCP projections are declared and executable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
