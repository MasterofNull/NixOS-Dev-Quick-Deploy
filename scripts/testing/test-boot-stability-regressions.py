#!/usr/bin/env python3
"""Static regression checks for recent boot-stability fixes."""

import ast
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "nix" / "modules" / "core" / "base.nix"
SYNC = ROOT / "scripts" / "data" / "sync-aidb-library-catalog.sh"
P14S = ROOT / "nix" / "modules" / "host-classes" / "p14s-amd-ai-workstation.nix"
MONITORING = ROOT / "nix" / "modules" / "services" / "monitoring.nix"
MCP_SERVERS = ROOT / "nix" / "modules" / "services" / "mcp-servers.nix"
AUTO_REMEDIATE = ROOT / "scripts" / "automation" / "auto-remediate.sh"
HEALTH_SPIDER = ROOT / "scripts" / "ai" / "aq-health-spider"
AQ_APPROVE = ROOT / "scripts" / "ai" / "aq-approve"
APPARMOR_FIX_AGENT = ROOT / "scripts" / "automation" / "apparmor-fix-agent.py"


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> int:
    base_text = BASE.read_text(encoding="utf-8")
    sync_text = SYNC.read_text(encoding="utf-8")
    p14s_text = P14S.read_text(encoding="utf-8")
    monitoring_text = MONITORING.read_text(encoding="utf-8")
    mcp_servers_text = MCP_SERVERS.read_text(encoding="utf-8")
    auto_remediate_text = AUTO_REMEDIATE.read_text(encoding="utf-8")
    health_spider_text = HEALTH_SPIDER.read_text(encoding="utf-8")
    aq_approve_text = AQ_APPROVE.read_text(encoding="utf-8")
    apparmor_fix_text = APPARMOR_FIX_AGENT.read_text(encoding="utf-8")
    switchboard_text = (ROOT / "ai-stack" / "switchboard" / "switchboard.py").read_text(encoding="utf-8")
    qa_runner_text = (ROOT / "dashboard" / "backend" / "api" / "services" / "qa_runner.py").read_text(encoding="utf-8")
    qa_context_text = (ROOT / "scripts" / "testing" / "harness_qa" / "core" / "context.py").read_text(encoding="utf-8")
    phase0_text = (ROOT / "scripts" / "testing" / "harness_qa" / "phases" / "phase0.py").read_text(encoding="utf-8")

    assert_true(
        re.search(
            r'mutableUserServicePaths\s*=\s*lib\.unique\s*\(\s*'
            r'\[\s*mutableOptimizerDir\s*\]\s*'
            r'\+\+\s*lib\.optional\s*\(\s*!cfg\.roles\.aiStack\.enable\s*\)\s*'
            r'mutableLogDir\s*\)\s*;',
            base_text,
        ) is not None,
        "user service paths must always include optimizer dir and include log dir only when aiStack is disabled",
    )
    assert_true(
        'mutableSharedTraversePaths = [mutableStateDir];' in base_text,
        "base module should isolate shared traverse-only parents for user-run services",
    )
    assert_true(
        'map (path: "d ${path} 0711 root root -") mutableSharedTraversePaths' in base_text,
        "AI state root should stay root-owned but traversable so user-run services can reach their writable child dirs",
    )
    assert_true(
        'map (path: "d ${path} 0750 root root -") mutableRootProgramPaths' in base_text,
        "root-owned mutable state roots should stay protected by tmpfiles ownership",
    )
    assert_true(
        'map (path: "z ${path} 0711 root root -") mutableSharedTraversePaths' in base_text,
        "tmpfiles should repair the shared traverse-only state root during activation",
    )
    assert_true(
        base_text.index('map (path: "z ${path} 0711 root root -") mutableSharedTraversePaths')
        < base_text.index('map (path: "d ${path} 0750 root root -") mutableRootProgramPaths'),
        "tmpfiles should repair shared parent ownership before processing child paths",
    )
    assert_true(
        'map (path: "d ${path} 0750 ${cfg.primaryUser} ${primaryGroup} -") mutableUserServicePaths' in base_text,
        "optimizer and AI log workdirs should stay writable for user-run orchestration services",
    )
    assert_true(
        'map (path: "z ${path} 0750 ${cfg.primaryUser} ${primaryGroup} -") mutableUserServicePaths' in base_text,
        "tmpfiles should repair ownership on existing optimizer and AI log workdirs during activation",
    )
    assert_true(
        'wait_for_aidb_health()' in sync_text,
        "AIDB catalog sync should wait for local AIDB readiness before importing",
    )
    assert_true(
        'Waiting for AIDB health before import...' in sync_text,
        "AIDB catalog sync should log the readiness wait step",
    )
    assert_true(
        'lib.optional cfg.hardware.forceHpetClocksource "tsc=unstable"' in p14s_text,
        "P14s AMD host class should gate tsc=unstable behind mySystem.hardware.forceHpetClocksource",
    )
    assert_true(
        'hardware.amdgpu.overdrive.enable = lib.mkForce false;' in p14s_text,
        "P14s AMD host class should keep AMD overdrive disabled for stability",
    )
    assert_true(
        'config.hardware.amdgpu.overdrive.enable' in (ROOT / "nix" / "modules" / "roles" / "ai-stack.nix").read_text(encoding="utf-8"),
        "AI stack kernel tuning should respect the centralized AMD overdrive toggle",
    )
    assert_true(
        'amdgpu.dcdebugmask=0x10' not in p14s_text,
        "P14s AMD host class should not keep the amdgpu dcdebugmask boot override",
    )
    assert_true(
        'ENABLE_HDR_WSI = lib.mkForce "0";' in p14s_text,
        "P14s AMD host class should disable the global HDR session path for desktop stability",
    )
    assert_true(
        'DXVK_HDR = lib.mkForce "0";' in p14s_text,
        "P14s AMD host class should disable DXVK HDR on the conservative desktop profile",
    )
    assert_true(
        '${pkgs.coreutils}/bin/chmod 0644 "$tmp_file"' in monitoring_text,
        "AMD GPU exporter should make the emitted textfile world-readable for node_exporter",
    )
    assert_true(
        'prsi-orchestrator.py" queue' not in auto_remediate_text,
        "auto-remediate should not call removed PRSI queue subcommand",
    )
    assert_true(
        'prsi-orchestrator.py" cycle --since=1d --execute-limit=1' in auto_remediate_text,
        "auto-remediate should use the supported PRSI cycle command",
    )
    assert_true(
        '"d ${dataDir} 0755 ${svcUser} ${aiGroup} -"' not in mcp_servers_text,
        "post-deploy tmpfiles block should not duplicate the main /var/lib/ai-stack declaration",
    )
    assert_true(
        '"d ${mutableStateDir} 0755 ${svcUser} ${aiGroup} -"' not in mcp_servers_text,
        "post-deploy tmpfiles block should not fight base.nix ownership for mutable state root",
    )
    assert_true(
        '"f ${dataDir}/hybrid/telemetry/latest-aq-report.json 0664 ${svcUser} ${aiGroup} - -"' in mcp_servers_text,
        "latest aq-report artifact should be explicitly created with group-writable telemetry permissions",
    )
    assert_true(
        '"z ${mutableLogDir}                       0770 root ${aiGroup} -"' in mcp_servers_text,
        "AI log parent should be root-owned to avoid unsafe transitions to service-owned log files",
    )
    assert_true(
        "/tmp/ r," in mcp_servers_text and "/tmp/*.db rwk," in mcp_servers_text,
        "dashboard AppArmor profile should allow reading /tmp directory before opening tmp SQLite files",
    )
    assert_true(
        "/run/current-system/sw/bin/aq-qa ix," in mcp_servers_text,
        "dashboard AppArmor profile should execute the exact aq-qa symlink path used by qa_runner",
    )
    assert_true(
        "/nix/store/**/bin/bash ix," in mcp_servers_text
        and "/run/current-system/sw/bin/bash ix," in mcp_servers_text,
        "dashboard AppArmor profile should allow the explicit bash interpreter used by qa_runner",
    )
    assert_true(
        "def _qa_command()" in qa_runner_text
        and "harness_qa" in qa_runner_text
        and "sys.executable" in qa_runner_text
        and "return [_bash_bin(), _aq_qa_bin()]" in qa_runner_text,
        "dashboard qa_runner should prefer the Python harness_qa runner and keep bash aq-qa only as fallback",
    )
    assert_true(
        "def _bash_bin()" in qa_runner_text
        and "BASH_BIN" in qa_runner_text
        and '"scripts" / "ai" / "aq-qa"' in qa_runner_text
        and "await asyncio.create_subprocess_exec(\n        *_qa_command()," in qa_runner_text,
        "dashboard qa_runner should invoke repo aq-qa through explicit bash to avoid wrapper and /usr/bin/env shebang denials",
    )
    assert_true(
        'return await self._fix_apparmor(anomaly) != "covered"' in health_spider_text,
        "health spider should not fail a cycle for AppArmor denials when rules are already covered",
    )
    assert_true(
        "total += len(anomalies)" not in health_spider_text,
        "health spider should count unresolved anomalies after remediation handling",
    )
    assert_true(
        "def _failed_systemd_units" in health_spider_text
        and '["systemctl", "--failed", "--no-legend", "--no-pager"]' in health_spider_text,
        "health spider should include a global systemd failed-unit probe",
    )
    assert_true(
        '"type": "systemd_failed_units"' in health_spider_text
        and 'title=f"Systemd failed units detected: {len(units)}"' in health_spider_text,
        "health spider should surface failed systemd units to attention/telemetry",
    )
    assert_true(
        '"name": "routing-analytics"' in health_spider_text
        and '"required_keys": ["logic_discipline", "logic_discipline_rate"]' in health_spider_text,
        "health spider should catch stale dashboard routing analytics code by requiring logic-discipline telemetry keys",
    )
    assert_true(
        'missing = [key for key in (required_keys or []) if key not in data]' in health_spider_text
        and "missing_keys=" in health_spider_text,
        "health spider JSON probes should fail when required dashboard semantic keys are absent",
    )
    assert_true(
        '"name": "osi-layered"' in health_spider_text
        and '"semantic_checks": ["osi_layered_ready"]' in health_spider_text
        and '"osi_layered_no_results"' in health_spider_text
        and 'osi_layered_failed={failed}' in health_spider_text,
        "health spider should flag OSI layered probes with no results or failed layers",
    )
    assert_true(
        '"name": "ragas-faithfulness"' in health_spider_text
        and '"semantic_checks": ["ragas_faithfulness"]' in health_spider_text
        and "faithfulness_sample_count=0" in health_spider_text,
        "health spider should catch enabled RAGAS faithfulness metrics that render as 0.0%",
    )
    assert_true(
        '"name": "audit-integrity"' in health_spider_text
        and '"semantic_checks": ["audit_integrity"]' in health_spider_text
        and "audit_integrity_sealed" in health_spider_text,
        "health spider should catch operator audit integrity cards that are not fully sealed",
    )
    assert_true(
        '"semantic_checks": ["aggregate_services"]' in health_spider_text
        and "degraded_services=" in health_spider_text,
        "health spider aggregate probe should inspect child service status, not only top-level HTTP status",
    )
    assert_true(
        "block behind active inference" in switchboard_text
        and "connect=0.35" in switchboard_text
        and 'client.get(f"{LLAMA_URL}/metrics")' in switchboard_text,
        "switchboard /health should not block dashboard probes on optional llama metrics",
    )
    assert_true(
        "stderr={stderr_text[:2000]}" in qa_runner_text
        and "stdout={stdout_text[:2000]}" in qa_runner_text
        and "aq-qa exited {proc.returncode}{detail}" in qa_runner_text,
        "dashboard qa_runner should preserve stdout/stderr snippets for unexpected aq-qa exits",
    )
    assert_true(
        "DASHBOARD_DATA_DIR" in qa_runner_text
        and '"TMPDIR", "TEMP", "TMP"' in qa_runner_text
        and "PYTHONPYCACHEPREFIX" in qa_runner_text
        and "CARGO_TARGET_DIR" in qa_runner_text,
        "dashboard qa_runner should redirect subprocess temp/cache writes to dashboard writable state",
    )
    assert_true(
        "aq-qa emitted no stdout" in qa_runner_text
        and "aq-qa emitted non-JSON output" in qa_runner_text,
        "dashboard qa_runner should explain empty/non-JSON aq-qa output instead of logging raw JSONDecodeError",
    )
    assert_true(
        'AQ_QA_DASHBOARD_SAFE' in qa_runner_text
        and "dashboard_safe" in qa_context_text
        and "dashboard-safe mode: host-only probe" in phase0_text,
        "dashboard OSI health should skip host-only aq-qa probes before AppArmor-denied subprocesses run",
    )
    converge_text = (ROOT / "scripts" / "automation" / "post-deploy-converge.sh").read_text(encoding="utf-8")
    assert_true(
        re.search(r'AQ_QA_DASHBOARD_SAFE=1 run_with_timeout[^\n]*\\\n[^\n]*scripts/ai/aq-qa" 0 --json', converge_text)
        is not None,
        "post-deploy converge runs phase0 in a read-only, no-userns sandbox and must use dashboard-safe mode",
    )
    for check_id, fn in (
        ("0.10.29", "_check_state_authorities"),
        ("0.10.44", "_check_execution_cell_adapter_service_coverage"),
        ("0.10.64", "_check_frontier_fe2a_functional_eval"),
        ("0.10.66", "_check_aq_confine_behavioral"),
        ("0.10.69", "_check_autonomous_oncall_daemon"),
    ):
        assert_true(
            f"    if not ctx.dashboard_safe:\n        plan.append({fn})\n" in phase0_text
            and f'_dashboard_host_only_skip(5, "{check_id}",' in phase0_text,
            f"{check_id} needs repo writes or bwrap/userns: gate it in dashboard-safe mode and report an explicit host-only skip",
        )
    assert_true(
        'if ctx.dashboard_safe:' in phase0_text
        and 's.connect_ex(("127.0.0.1", 3000))' in phase0_text
        and 'plan.append(_check_local_payload_discipline)' in phase0_text,
        "dashboard-safe OSI should avoid ss/coreutils denials from Grafana and shell gate probes",
    )
    assert_true(
        "pwd.getpwuid" in qa_context_text
        and "pwd.getpwnam" in qa_context_text
        and '["stat", "-c", "%U"' not in qa_context_text
        and '["getent", "passwd"' not in qa_context_text,
        "harness RunContext should resolve primary user/home via Python stdlib, not AppArmor-sensitive stat/getent subprocesses",
    )
    assert_true(
        "def _apparmor_rules_already_present" in aq_approve_text
        and "Proposed AppArmor rule(s) already present" in aq_approve_text,
        "aq-approve should resolve AppArmor alerts when proposed rules are already committed",
    )
    assert_true(
        '"status": "applied_uncommitted"' in apparmor_fix_text
        and '_insert_rules_for_profile(target_profile, rules_tuples)' in apparmor_fix_text
        and not any(
            isinstance(node, ast.Constant) and node.value == "git"
            for node in ast.walk(ast.parse(apparmor_fix_text))
        ),
        "apparmor-fix-agent should apply rules without Git operations, including staging ignored HANDOFF.md",
    )
    assert_true(
        'operation == "mknod"' in apparmor_fix_text
        and 're.fullmatch(r"/tmp/[A-Za-z0-9_]{6,12}", path)' in apparmor_fix_text,
        "apparmor-fix-agent should ignore volatile mktemp mknod paths instead of proposing one-off /tmp rules",
    )

    hint_remediation_text = (ROOT / "scripts/automation/run-hint-adoption-remediation-bounded.sh").read_text(
        encoding="utf-8"
    )
    assert_true(
        'start_json="$(report_json)"' in hint_remediation_text
        and "report_json | total_injected" not in hint_remediation_text
        and "report_json | total_accepted" not in hint_remediation_text,
        "hint remediation must read pct/total/accepted from one aq-report snapshot "
        "(separate calls tear: accepted=13908 > injected=13902 on 2026-12-18)",
    )

    assert_true(
        "/.agent/oncall/" not in mcp_servers_text
        and "${config.services.aiOncalld.statusFile} r," in mcp_servers_text,
        "dashboard reads only the daemon's status snapshot, never the on-call incident database",
    )
    assert_true(
        "/.agent/triage/" not in mcp_servers_text
        and "${config.services.aiOncalld.triageStatusFile} r," in mcp_servers_text
        and "aq-durable-agent/sweeper-state.json r," in mcp_servers_text,
        "dashboard reads triage and sweeper status files only, never the triage database",
    )

    oncalld_nix = (ROOT / "nix/modules/services/oncalld.nix").read_text(encoding="utf-8")
    dashboard_nix = (ROOT / "nix/modules/services/command-center-dashboard.nix").read_text(encoding="utf-8")
    assert_true(
        "${repoSource}/ r," in mcp_servers_text
        and "/run/aq-network-policy/health.json r," in mcp_servers_text,
        "dashboard can import repo modules and read the sanitized network-policy health file",
    )
    assert_true(
        "@{HOME}/.codex/state_5.sqlite* rk," in oncalld_nix
        and "@{HOME}/.codex/**/*.jsonl r," in oncalld_nix
        and "/.codex/state_5.sqlite" not in mcp_servers_text,
        "only the on-call daemon measures Codex sessions; the dashboard reads its snapshot",
    )
    assert_true(
        'GIT_CONFIG_GLOBAL = "/dev/null";' in dashboard_nix,
        "dashboard git calls must not read the confined user git config",
    )

    print("PASS: boot stability regressions are covered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
