package main

import rego.v1

test_convergence_guard_allows_extends_with_target if {
	msgs := deny with input as {
		"schema_version": "ouros.active_wiring.v1",
		"producer": "scripts/ai/aq-research",
		"kind": "cli_script",
		"domain_exists": true,
		"convergence_action": "extends",
		"target_artifact": "scripts/ai/aq-research",
	}
	count(msgs) == 0
}

test_convergence_guard_allows_replaces_with_target if {
	msgs := deny with input as {
		"schema_version": "ouros.active_wiring.v1",
		"producer": "scripts/ai/aq-research-v2",
		"kind": "cli_script",
		"domain_exists": true,
		"convergence_action": "replaces",
		"target_artifact": "scripts/ai/aq-research",
	}
	count(msgs) == 0
}

test_convergence_guard_allows_new_domain_without_convergence_fields if {
	msgs := deny with input as {
		"schema_version": "ouros.active_wiring.v1",
		"producer": "scripts/ai/aq-brand-new",
		"kind": "cli_script",
		"domain_exists": false,
	}
	count(msgs) == 0
}

test_convergence_guard_denies_missing_action_and_target if {
	msgs := deny with input as {
		"schema_version": "ouros.active_wiring.v1",
		"producer": "scripts/ai/aq-shadow-research",
		"kind": "cli_script",
		"domain_exists": true,
	}
	count(msgs) == 2
}

test_convergence_guard_denies_invalid_action if {
	msgs := deny with input as {
		"schema_version": "ouros.active_wiring.v1",
		"producer": "scripts/ai/aq-shadow-research",
		"kind": "cli_script",
		"domain_exists": true,
		"convergence_action": "duplicates",
		"target_artifact": "scripts/ai/aq-research",
	}
	count(msgs) == 1
}

test_convergence_guard_denies_blank_target_artifact if {
	msgs := deny with input as {
		"schema_version": "ouros.active_wiring.v1",
		"producer": "scripts/ai/aq-shadow-research",
		"kind": "cli_script",
		"domain_exists": true,
		"convergence_action": "extends",
		"target_artifact": "   ",
	}
	count(msgs) == 1
}
