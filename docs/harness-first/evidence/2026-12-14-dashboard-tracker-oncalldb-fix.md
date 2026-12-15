# Dashboard, tracker and on-call database verification

The iframe sandbox omitted `allow-same-origin`, giving dashboard scripts an opaque origin. On-call storage requested WAL mode on each connection with a two-second timeout, making startup vulnerable to lock contention. The tracker's trailing `$` anchors missed PR references followed by more text, and grouped items omitted PR numbers.

Both test suites passed. Tracker verification failed its shipping criterion. The projection reports 44% rollup, zero shipped items and 22 missing activation subjects.

<details><summary><code>python3 scripts/testing/test-dashboard-program-progress.py</code></summary>

```text
test_accessible_and_reduced_motion (__main__.StaticContractTests.test_accessible_and_reduced_motion) ... ok
test_aq_pm_tracker_aggregate_mode_exists (__main__.StaticContractTests.test_aq_pm_tracker_aggregate_mode_exists) ... ok
test_complete_portfolio_controls_and_tracking_actions_are_live (__main__.StaticContractTests.test_complete_portfolio_controls_and_tracking_actions_are_live) ... ok
test_dependency_and_kanban_oracle (__main__.StaticContractTests.test_dependency_and_kanban_oracle) ... ok
test_dependency_map_and_status_board_contract (__main__.StaticContractTests.test_dependency_map_and_status_board_contract)
The operational projections remain live-data driven and safe for old manifests. ... ok
test_exact_path_header_exception (__main__.StaticContractTests.test_exact_path_header_exception) ... ok
test_exact_runtime_inventory_exists (__main__.StaticContractTests.test_exact_runtime_inventory_exists) ... ok
test_live_fetch_and_refresh_contract (__main__.StaticContractTests.test_live_fetch_and_refresh_contract) ... ok
test_live_verifier_regressions (__main__.StaticContractTests.test_live_verifier_regressions) ... ok
test_loading_and_error_states_present (__main__.StaticContractTests.test_loading_and_error_states_present) ... ok
test_no_hardcoded_progress_data (__main__.StaticContractTests.test_no_hardcoded_progress_data)
The old mockup baked plan/gate/issue/authority arrays straight into ... ok
test_phase0_registration (__main__.StaticContractTests.test_phase0_registration) ... ok
test_plan_scoped_marker_oracle (__main__.StaticContractTests.test_plan_scoped_marker_oracle)
Distinct plan graphs never reuse an SVG document ID or fragment ref. ... ok
test_pm_route_shells_out_not_imports_projection (__main__.StaticContractTests.test_pm_route_shells_out_not_imports_projection)
Same BARE-python posture as approvals.py: never import aq-pm-tracker's ... ok
test_portfolio_coverage_and_unresolved_filter_present (__main__.StaticContractTests.test_portfolio_coverage_and_unresolved_filter_present) ... ok
test_portfolio_unresolved_total_reconciles_with_index (__main__.StaticContractTests.test_portfolio_unresolved_total_reconciles_with_index) ... ok
test_program_panel_embed_contract (__main__.StaticContractTests.test_program_panel_embed_contract) ... ok
test_program_rollup_route_wired_into_main (__main__.StaticContractTests.test_program_rollup_route_wired_into_main) ... ok
test_status_legend_present (__main__.StaticContractTests.test_status_legend_present) ... ok
test_tab_controller_contract (__main__.StaticContractTests.test_tab_controller_contract) ... ok
test_tracker_is_self_contained_except_same_origin_api (__main__.StaticContractTests.test_tracker_is_self_contained_except_same_origin_api)
No external asset/script sources — but the live /api/pm/progress ... ok
test_git_error_is_unavailable_not_not_started (__main__.ProjectionProvenanceTests.test_git_error_is_unavailable_not_not_started) ... ok
test_git_read_path_never_fetches_or_updates_refs (__main__.ProjectionProvenanceTests.test_git_read_path_never_fetches_or_updates_refs) ... ok
test_malformed_and_escaped_provenance_are_defensive (__main__.ProjectionProvenanceTests.test_malformed_and_escaped_provenance_are_defensive) ... ok
test_malformed_shallow_probe_fails_closed (__main__.ProjectionProvenanceTests.test_malformed_shallow_probe_fails_closed) ... ok
test_oneshot_service_empty_timestamps_timer_never_triggered (__main__.ProjectionProvenanceTests.test_oneshot_service_empty_timestamps_timer_never_triggered)
Oneshot with deactivated empty timestamps, timer never triggered -> IN-PROGRESS 40. ... ok
test_oneshot_service_empty_timestamps_timer_triggered_accepted (__main__.ProjectionProvenanceTests.test_oneshot_service_empty_timestamps_timer_triggered_accepted)
Oneshot with deactivated empty timestamps, timer triggered, success, accepted -> SHIPPED 100. ... ok
test_oneshot_service_empty_timestamps_timer_triggered_unaccepted (__main__.ProjectionProvenanceTests.test_oneshot_service_empty_timestamps_timer_triggered_unaccepted)
Oneshot with deactivated empty timestamps, timer triggered, success, unaccepted -> IN-PROGRESS 70. ... ok
test_oneshot_service_failed_result_returns_blocked (__main__.ProjectionProvenanceTests.test_oneshot_service_failed_result_returns_blocked)
Oneshot with failed Result -> BLOCKED 0. ... ok
test_portfolio_runner_uses_active_python_without_path_lookup (__main__.ProjectionProvenanceTests.test_portfolio_runner_uses_active_python_without_path_lookup) ... ok
test_program_projection_embeds_complete_canonical_portfolio (__main__.ProjectionProvenanceTests.test_program_projection_embeds_complete_canonical_portfolio) ... ok
test_rollup_excludes_unknown_evidence (__main__.ProjectionProvenanceTests.test_rollup_excludes_unknown_evidence) ... ok
test_shallow_history_marks_missing_commit_evidence_unknown (__main__.ProjectionProvenanceTests.test_shallow_history_marks_missing_commit_evidence_unknown) ... ok
test_live_pm_progress_endpoint (__main__.LiveHeaderTests.test_live_pm_progress_endpoint) ... ok
test_live_tracker_and_negative_headers (__main__.LiveHeaderTests.test_live_tracker_and_negative_headers) ... ok

----------------------------------------------------------------------
Ran 35 tests in 13.829s

OK
```

</details>

<details><summary><code>python3 scripts/testing/test-aq-oncalld.py</code></summary>

```text
test_01_admission_and_deduplication (__main__.TestOnCallDaemon.test_01_admission_and_deduplication)
Test intake evaluation, confidence gating, and correlation deduplication. ... ok
test_02_monotonic_epoch_fencing (__main__.TestOnCallDaemon.test_02_monotonic_epoch_fencing)
Test monotonic epoch increment and rejection of stale worker claims. ... ok
test_03_credential_scrubbing_and_containment (__main__.TestOnCallDaemon.test_03_credential_scrubbing_and_containment)
Test ambient credential scrubbing and worktree boundary containment. ... ok
test_04_candidate_sha_binding_and_drift_detection (__main__.TestOnCallDaemon.test_04_candidate_sha_binding_and_drift_detection)
Test candidate SHA binding and drift detection. ... ok
test_05_independent_reviewer_gate (__main__.TestOnCallDaemon.test_05_independent_reviewer_gate)
Test Rule 18 independent model review gate and self-review rejection. ... ok
test_06_remediation_lifecycle_state_machine (__main__.TestOnCallDaemon.test_06_remediation_lifecycle_state_machine)
Test full incident lifecycle state progression. ... SIMULATED worktree (plain directory) in use for claim-test-inc-lifecycle-1 - test mode only
ok
test_07_cli_integration (__main__.TestOnCallDaemon.test_07_cli_integration)
Test aq-oncalld CLI invocation and command outputs. ... ok
test_08_f1_no_fabricated_pass_or_pr (__main__.TestOnCallDaemon.test_08_f1_no_fabricated_pass_or_pr) ... ok
test_09_f2_worktree_failure_fails_closed (__main__.TestOnCallDaemon.test_09_f2_worktree_failure_fails_closed) ... ok
test_09b_worktree_missing_git_is_typed_logged_error (__main__.TestOnCallDaemon.test_09b_worktree_missing_git_is_typed_logged_error)
A PATH without git (the systemd unit default) must fail closed, typed and logged. ... ok
test_09c_worktree_created_when_git_on_path (__main__.TestOnCallDaemon.test_09c_worktree_created_when_git_on_path) ... ok
test_09d_worktree_from_separate_clone_leaves_owner_repo_untouched (__main__.TestOnCallDaemon.test_09d_worktree_from_separate_clone_leaves_owner_repo_untouched) ... ok
test_09e_clone_failure_is_typed (__main__.TestOnCallDaemon.test_09e_clone_failure_is_typed) ... ok
test_09f_repairs_off_records_incident_without_worktree (__main__.TestOnCallDaemon.test_09f_repairs_off_records_incident_without_worktree) ... ok
test_09g_clone_dir_must_be_separate_from_source (__main__.TestOnCallDaemon.test_09g_clone_dir_must_be_separate_from_source) ... ok
test_09h_unsafe_branch_name_refused (__main__.TestOnCallDaemon.test_09h_unsafe_branch_name_refused) ... ok
test_09i_clone_git_calls_disable_hooks_and_fetch_from_source_path (__main__.TestOnCallDaemon.test_09i_clone_git_calls_disable_hooks_and_fetch_from_source_path) ... ok
test_09j_daemon_entrypoint_emits_info_logs (__main__.TestOnCallDaemon.test_09j_daemon_entrypoint_emits_info_logs)
Without logging config only WARNING+ reaches the journal; the INFO line must too. ... ok
test_10_f3_reproduction_is_confined_or_deferred (__main__.TestOnCallDaemon.test_10_f3_reproduction_is_confined_or_deferred) ... SIMULATED worktree (plain directory) in use for claim-f3-1 - test mode only
SIMULATED worktree (plain directory) in use for claim-f3b-1 - test mode only
ok
test_11_f4_one_implementer_per_incident (__main__.TestOnCallDaemon.test_11_f4_one_implementer_per_incident) ... ok
test_12_f5_route_offloads_blocking_calls (__main__.TestOnCallDaemon.test_12_f5_route_offloads_blocking_calls) ... ok
test_13_f6_heartbeat_only_from_daemon_loop (__main__.TestOnCallDaemon.test_13_f6_heartbeat_only_from_daemon_loop) ... ok
test_14_old_schema_duplicates_migrate_not_memory_fallback (__main__.TestOnCallDaemon.test_14_old_schema_duplicates_migrate_not_memory_fallback) ... ok
test_15_failed_claim_releases_and_operator_paths (__main__.TestOnCallDaemon.test_15_failed_claim_releases_and_operator_paths) ... ok
test_16_simulate_requires_test_mode_marker (__main__.TestOnCallDaemon.test_16_simulate_requires_test_mode_marker) ... ok
test_17_self_review_leaves_state_unchanged (__main__.TestOnCallDaemon.test_17_self_review_leaves_state_unchanged) ... ok
test_contended_startup_reads_persisted_claim (__main__.TestOnCallDaemon.test_contended_startup_reads_persisted_claim) ... ok

----------------------------------------------------------------------
Ran 27 tests in 4.039s

OK
=== Testing Autonomous On-Call Incident Daemon (DP-3) ===

27/27 fixtures passed.
ALL 27 FIXTURES PASS
```

</details>

<details><summary><code>python3 scripts/ai/aq-pm-tracker --json .agents/plans/next-rebuild-switch-mvp-20261206</code></summary>

```text
{
  "shipped_unverified": 0,
  "shipped_recorded": 0,
  "unbacked_owner_acceptances": 0,
  "owner_verified_signed": 0,
  "plan": {
    "id": "next-rebuild-switch-mvp-20261206",
    "title": "December rebuild and platform work",
    "goal": "Track the rebuild, platform delivery and remaining operational repairs."
  },
  "phases": [],
  "items": [
    {
      "id": "S-957",
      "name": "Archive resolved RSI incidents before the capacity check",
      "phase": null,
      "kind": null,
      "goal": "Archive resolved RSI incidents before the capacity check",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-958",
      "name": "Handle blank triage lines and evaluate semantic routing",
      "phase": null,
      "kind": null,
      "goal": "Handle blank triage lines and evaluate semantic routing",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-959",
      "name": "Accelerate PR CI with sharding and caching",
      "phase": null,
      "kind": null,
      "goal": "Accelerate PR CI with sharding and caching",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-960",
      "name": "Gate review dispositions by severity",
      "phase": null,
      "kind": null,
      "goal": "Gate review dispositions by severity",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-961",
      "name": "Restore quality cache writes and trace switchboard routes",
      "phase": null,
      "kind": null,
      "goal": "Restore quality cache writes and trace switchboard routes",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-962",
      "name": "Route requests through tiered semantic classification",
      "phase": null,
      "kind": null,
      "goal": "Route requests through tiered semantic classification",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-963-964",
      "name": "Reuse subject-bound receipts and extract review subject governance",
      "phase": null,
      "kind": null,
      "goal": "Reuse subject-bound receipts and extract review subject governance",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-965",
      "name": "Wire model identity, cache reuse, health timer and gap import",
      "phase": null,
      "kind": null,
      "goal": "Wire model identity, cache reuse, health timer and gap import",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-966",
      "name": "Integrate host rebuilds, local overrides, current deployment and ledger sync",
      "phase": null,
      "kind": null,
      "goal": "Integrate host rebuilds, local overrides, current deployment and ledger sync",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-967",
      "name": "Ignore runtime scratch directories and synchronize the catch-up queue",
      "phase": null,
      "kind": null,
      "goal": "Ignore runtime scratch directories and synchronize the catch-up queue",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-968",
      "name": "Resolve CodeQL critical findings and insecure temporary files",
      "phase": null,
      "kind": null,
      "goal": "Resolve CodeQL critical findings and insecure temporary files",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-969-971",
      "name": "Repair test environments and slot release, ship polyglot tooling and private-repo check fallback",
      "phase": null,
      "kind": null,
      "goal": "Repair test environments and slot release, ship polyglot tooling and private-repo check fallback",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-973-978",
      "name": "Ship advisory intake, landing cycle tracking, type fixes, flake refresh and release workflow fixes",
      "phase": null,
      "kind": null,
      "goal": "Ship advisory intake, landing cycle tracking, type fixes, flake refresh and release workflow fixes",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-979-982",
      "name": "Ship the shared runner, usage hooks, Rust checks and Python lint ratchet",
      "phase": null,
      "kind": null,
      "goal": "Ship the shared runner, usage hooks, Rust checks and Python lint ratchet",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-972",
      "name": "Evaluate tool parity and repair skill creation",
      "phase": null,
      "kind": null,
      "goal": "Evaluate tool parity and repair skill creation",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "DESIGNED",
      "pct": 10,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "DESIGNED",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-947",
      "name": "Measure reproducible registry model coverage",
      "phase": null,
      "kind": null,
      "goal": "Measure reproducible registry model coverage",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "IN-PROGRESS",
      "pct": 60,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "IN-PROGRESS",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-GEMINI-SANDBOX",
      "name": "Isolate Gemini worktrees with Bubblewrap",
      "phase": null,
      "kind": null,
      "goal": "Isolate Gemini worktrees with Bubblewrap",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "DESIGNED",
      "pct": 10,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "DESIGNED",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-LOCAL-SLOT",
      "name": "Harden interactive slots and deduplicate RSI findings by PR",
      "phase": null,
      "kind": null,
      "goal": "Harden interactive slots and deduplicate RSI findings by PR",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "DESIGNED",
      "pct": 10,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "DESIGNED",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-MODEL-ROSTER",
      "name": "Refresh model roster and verify Gemini live IDs",
      "phase": null,
      "kind": null,
      "goal": "Refresh model roster and verify Gemini live IDs",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "DESIGNED",
      "pct": 10,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "DESIGNED",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-DASHBOARD-ONCALL",
      "name": "Restore the progress tracker and persistent on-call storage",
      "phase": null,
      "kind": null,
      "goal": "Restore the progress tracker and persistent on-call storage",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "DESIGNED",
      "pct": 10,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "DESIGNED",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-MEMORY-DISTILL",
      "name": "Expose durable memory distillation to the owner",
      "phase": null,
      "kind": null,
      "goal": "Expose durable memory distillation to the owner",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "DESIGNED",
      "pct": 10,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "DESIGNED",
      "activation_stale": false,
      "grants_unverified": false
    },
    {
      "id": "S-HYBRID-503",
      "name": "Restore local synthesis fallback and quality cache writes",
      "phase": null,
      "kind": null,
      "goal": "Restore local synthesis fallback and quality cache writes",
      "validation_goal": "Confirm the corresponding change on origin/main.",
      "deps": [],
      "status": "DESIGNED",
      "pct": 10,
      "hold": null,
      "acceptance_assurance": null,
      "status_label": "DESIGNED",
      "activation_stale": false,
      "grants_unverified": false
    }
  ],
  "issues": [],
  "rollup_pct": 44,
  "shipped": 0,
  "total": 22,
  "held": 0,
  "activation_stale": 0,
  "grants_unverified": 0,
  "missing_activation_subject": 22,
  "hold_config_errors": [],
  "known_items": 22,
  "unknown_items": 0,
  "source_health": "complete",
  "rollup_authoritative": true,
  "hold_degraded": false
}
```

</details>
