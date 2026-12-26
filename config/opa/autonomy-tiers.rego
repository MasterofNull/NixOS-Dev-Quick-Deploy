package aqos.autonomy

import rego.v1

# Ouros Pillar 13: 4-Tier Autonomy Risk Blast-Radius Classifier & Hard Circuit Breakers.
# Fail-closed by default: any unrecognized action, missing/paused mode, or tripped
# circuit breaker evaluates allow := false.

default allow := false

# --- Normalized inputs ---

action := lower(trim_space(object.get(input, "action", "")))

actor := lower(trim_space(object.get(input, "actor", "agent")))

current_mode := lower(trim_space(object.get(input, "current_mode", "")))

paths := object.get(input, "paths", [])

daily_prs := object.get(input, "daily_prs", 0)

rollbacks_24h := object.get(input, "rollbacks_24h", 0)

# --- Mode caps ---

mode_caps := {
	"paused": -1,
	"tier0-only": 0,
	"tier1": 1,
	"tier2": 2,
	"full": 2,
}

mode_known if {
	_ := mode_caps[current_mode]
}

mode_max_tier := mode_caps[current_mode]

# --- Action tables ---

tier0_actions := {
	"auto_heal",
	"restart_service",
	"restart_wedged_service",
	"clear_stale_lock",
	"clear_kv_slot",
	"prune_worktrees",
	"prune_scratch",
	"reconcile_alerts",
	"gc_worktrees",
}

tier1_actions := {
	"auto_pr",
	"bug_fix",
	"bugfix",
	"test_fix",
	"add_test",
	"pkg_bump",
	"non_breaking_pkg_bump",
	"gepa_prompt",
	"semgrep_guard",
	"docs_update",
	"rag_seed",
	"code_pr",
	"open_pr",
}

tier2_actions := {
	"auto_switch",
	"comin_switch",
	"os_switch",
	"nixos_switch",
	"model_adopt",
	"aq_model_adopt",
	"canary_promote",
	"canary_promotion",
}

tier3_actions := {
	"owner_gate",
	"delete_user_data",
	"spend_cap_change",
	"self_modify_policy",
}

# --- Protected path classifiers ---

tier3_path_keywords := {
	"lanzaboote",
	"luks",
	"sops",
	"firewall",
	"apparmor",
	"auth",
	"boot.kernelpackages",
	"secrets.nix",
}

paths_invalid if {
	not is_array(paths)
}

paths_invalid if {
	is_array(paths)
	some raw_path in paths
	not is_string(raw_path)
}

paths_invalid if {
	is_array(paths)
	some raw_path in paths
	is_string(raw_path)
	p := trim_space(raw_path)
	is_unsafe_path(p)
}

is_unsafe_path(p) if {
	startswith(p, "/")
}

is_unsafe_path(p) if {
	contains(p, "..")
}

is_unsafe_path(p) if {
	contains(p, "//")
}

is_unsafe_path(p) if {
	contains(p, "/./")
}

is_unsafe_path(p) if {
	contains(p, "\\")
}

is_unsafe_path(p) if {
	endswith(p, "/.")
}

is_unsafe_path(p) if {
	p == "."
}

is_unsafe_path(p) if {
	norm := lower(normalize_path(p))
	norm == ".git"
}

is_unsafe_path(p) if {
	norm := lower(normalize_path(p))
	startswith(norm, ".git/")
}

is_unsafe_path(p) if {
	norm := lower(normalize_path(p))
	contains(norm, "/.git/")
}

is_unsafe_path(p) if {
	norm := lower(normalize_path(p))
	endswith(norm, "/.git")
}

normalize_path(raw) := p if {
	p0 := trim_space(raw)
	p1 := trim_prefix(p0, "./")
	p := trim_prefix(p1, "/")
}

touches_immutable_policy if {
	actor == "agent"
	is_array(paths)
	some raw_path in paths
	is_string(raw_path)
	p := lower(normalize_path(raw_path))
	p in {"config/opa/autonomy-tiers.rego", "scripts/ai/aq-autonomy"}
}

touches_immutable_policy if {
	actor == "agent"
	is_array(paths)
	some raw_path in paths
	is_string(raw_path)
	p := lower(normalize_path(raw_path))
	endswith(p, "/config/opa/autonomy-tiers.rego")
}

touches_immutable_policy if {
	actor == "agent"
	is_array(paths)
	some raw_path in paths
	is_string(raw_path)
	p := lower(normalize_path(raw_path))
	endswith(p, "/scripts/ai/aq-autonomy")
}

is_tier3_path(raw_path) if {
	is_string(raw_path)
	p := lower(normalize_path(raw_path))
	startswith(p, "config/opa/")
}

is_tier3_path(raw_path) if {
	is_string(raw_path)
	p := lower(normalize_path(raw_path))
	contains(p, "/config/opa/")
}

is_tier3_path(raw_path) if {
	is_string(raw_path)
	p := lower(normalize_path(raw_path))
	startswith(p, "nix/modules/hardware/disk")
}

is_tier3_path(raw_path) if {
	is_string(raw_path)
	p := lower(normalize_path(raw_path))
	contains(p, "/nix/modules/hardware/disk")
}

is_tier3_path(raw_path) if {
	is_string(raw_path)
	p := lower(normalize_path(raw_path))
	some kw in tier3_path_keywords
	contains(p, kw)
}

has_tier3_path if {
	is_array(paths)
	some raw_path in paths
	is_tier3_path(raw_path)
}

# --- Tier classification (highest blast-radius wins; unknown fails closed to Tier 3) ---

is_tier3 if {
	paths_invalid
}

is_tier3 if {
	touches_immutable_policy
}

is_tier3 if {
	action in tier3_actions
}

is_tier3 if {
	has_tier3_path
}

is_tier2 if {
	action in tier2_actions
}

is_tier1 if {
	action in tier1_actions
}

is_tier0 if {
	action in tier0_actions
}

tier := 3 if {
	is_tier3
} else := 2 if {
	is_tier2
} else := 1 if {
	is_tier1
} else := 0 if {
	is_tier0
} else := 3

tier_names := {
	0: "auto_heal",
	1: "auto_pr",
	2: "auto_switch",
	3: "owner_gate",
}

tier_name := tier_names[tier]

# --- Hard Circuit Breakers ---

deny_reasons contains "immutable_autonomy_policy" if {
	touches_immutable_policy
}

deny_reasons contains "invalid_or_unsafe_path" if {
	paths_invalid
}

deny_reasons contains "autonomy_paused" if {
	current_mode == "paused"
}

deny_reasons contains "daily_pr_cap_reached" if {
	tier == 1
	daily_prs >= 5
}

deny_reasons contains "rollback_circuit_breaker_latched" if {
	tier == 2
	rollbacks_24h >= 1
}

deny_reasons contains "owner_gate_required" if {
	tier == 3
}

deny_reasons contains "invalid_or_missing_mode" if {
	not mode_known
}

deny_reasons contains "mode_cap_exceeded" if {
	tier < 3
	current_mode != "paused"
	mode_known
	tier > mode_max_tier
}

allow if {
	tier < 3
	count(deny_reasons) == 0
}

reason := "immutable_autonomy_policy" if {
	"immutable_autonomy_policy" in deny_reasons
} else := "invalid_or_unsafe_path" if {
	"invalid_or_unsafe_path" in deny_reasons
} else := "autonomy_paused" if {
	"autonomy_paused" in deny_reasons
} else := "rollback_circuit_breaker_latched" if {
	"rollback_circuit_breaker_latched" in deny_reasons
} else := "daily_pr_cap_reached" if {
	"daily_pr_cap_reached" in deny_reasons
} else := "owner_gate_required" if {
	"owner_gate_required" in deny_reasons
} else := "invalid_or_missing_mode" if {
	"invalid_or_missing_mode" in deny_reasons
} else := "mode_cap_exceeded" if {
	"mode_cap_exceeded" in deny_reasons
} else := "allowed" if {
	allow
} else := "denied"

decision := {
	"allow": allow,
	"tier": tier,
	"tier_name": tier_name,
	"reason": reason,
	"deny_reasons": sort([r | some r in deny_reasons]),
	"current_mode": current_mode,
	"actor": actor,
	"action": action,
}
