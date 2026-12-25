package aqos.autonomy

import rego.v1

# Regression tests for absolute path and .git/ fail-closed hardening.

test_absolute_path_etc_passwd_denied_across_tiers if {
	every mode in ["tier0-only", "tier1", "tier2", "full"] {
		d := decision with input as {
			"action": "bug_fix",
			"actor": "agent",
			"current_mode": mode,
			"paths": ["/etc/passwd"],
		}
		d.tier == 3
		not d.allow
		"invalid_or_unsafe_path" in d.deny_reasons
	}
}

test_absolute_path_root_ssh_key_denied_across_tiers if {
	every mode in ["tier0-only", "tier1", "tier2", "full"] {
		d := decision with input as {
			"action": "auto_pr",
			"actor": "agent",
			"current_mode": mode,
			"paths": ["/root/.ssh/id_rsa"],
		}
		d.tier == 3
		not d.allow
		"invalid_or_unsafe_path" in d.deny_reasons
	}
}

test_git_config_denied_across_tiers if {
	every mode in ["tier0-only", "tier1", "tier2", "full"] {
		d := decision with input as {
			"action": "bug_fix",
			"actor": "agent",
			"current_mode": mode,
			"paths": [".git/config"],
		}
		d.tier == 3
		not d.allow
		"invalid_or_unsafe_path" in d.deny_reasons
	}
}

test_nested_git_hook_denied_across_tiers if {
	every mode in ["tier0-only", "tier1", "tier2", "full"] {
		d := decision with input as {
			"action": "auto_pr",
			"actor": "agent",
			"current_mode": mode,
			"paths": ["foo/.git/hooks/pre-commit"],
		}
		d.tier == 3
		not d.allow
		"invalid_or_unsafe_path" in d.deny_reasons
	}
}

test_bare_and_trailing_git_paths_denied if {
	every p in [".git", "./.git", "./.git/HEAD", "sub/.git", ".GIT/config"] {
		d := decision with input as {
			"action": "bug_fix",
			"actor": "agent",
			"current_mode": "full",
			"paths": [p],
		}
		d.tier == 3
		not d.allow
		"invalid_or_unsafe_path" in d.deny_reasons
	}
}

test_tier0_and_tier2_actions_with_unsafe_paths_escalate_to_tier3 if {
	every pair in [
		{"action": "auto_heal", "mode": "tier0-only", "path": "/etc/passwd"},
		{"action": "auto_switch", "mode": "tier2", "path": ".git/config"},
	] {
		d := decision with input as {
			"action": pair.action,
			"actor": "agent",
			"current_mode": pair.mode,
			"paths": [pair.path],
		}
		d.tier == 3
		not d.allow
	}
}

test_relative_non_git_dotfiles_still_allowed_at_tier1 if {
	every p in [".gitignore", ".github/workflows/ci.yml", "docs/README.md"] {
		d := decision with input as {
			"action": "bug_fix",
			"actor": "agent",
			"current_mode": "tier1",
			"paths": [p],
		}
		d.tier == 1
		d.allow
	}
}
