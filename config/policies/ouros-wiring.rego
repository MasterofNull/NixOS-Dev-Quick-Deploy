package main

import rego.v1

is_wiring_contract if {
	input["$id"] == "https://ouros.local/contracts/active-wiring-contract-v1.json"
}

is_wiring_contract if {
	input.title == "Ouros Active Wiring Contract v1"
}

is_asyncapi_spec if {
	input.asyncapi
}

is_asyncapi_spec if {
	input.info.title == "Ouros Live Event Spine"
}

is_asyncapi_spec if {
	input.channels
}

is_contract_entry if {
	input.schema_version == "ouros.active_wiring.v1"
}

is_contract_entry if {
	is_boolean(input.domain_exists)
}

deny contains msg if {
	not is_wiring_contract
	not is_asyncapi_spec
	not is_contract_entry
	msg := "Unknown policy input document: expected active-wiring-contract-v1.json, ouros-asyncapi.yaml, or a wiring/registry contract entry"
}

# a) contracts/active-wiring-contract-v1.json enforcement
deny contains msg if {
	is_wiring_contract
	not input.properties.active_callers
	msg := "active-wiring-contract-v1.json must define properties.active_callers"
}

deny contains msg if {
	is_wiring_contract
	input.properties.active_callers
	min_items := object.get(input.properties.active_callers, "minItems", 0)
	min_items < 1
	msg := sprintf("active-wiring-contract-v1.json active_callers.minItems must be >= 1, got %v", [min_items])
}

deny contains msg if {
	is_wiring_contract
	not "active_callers" in object.get(input, "required", [])
	msg := "active-wiring-contract-v1.json must include 'active_callers' in required"
}

deny contains msg if {
	is_wiring_contract
	not input.properties.traffic_state
	msg := "active-wiring-contract-v1.json must define properties.traffic_state"
}

deny contains msg if {
	is_wiring_contract
	input.properties.traffic_state
	states := object.get(input.properties.traffic_state, "enum", [])
	not "IDLE_HEARTBEAT" in states
	msg := "active-wiring-contract-v1.json traffic_state enum must contain 'IDLE_HEARTBEAT'"
}

# b) contracts/events/ouros-asyncapi.yaml enforcement
required_subjects := {
	"ouros.defense.sweep",
	"ouros.vet.result",
	"ouros.research.finding",
	"ouros.agent.iteration",
}

declared_addresses contains addr if {
	some ch in input.channels
	addr := ch.address
}

declared_addresses contains name if {
	some name, _ in input.channels
}

deny contains msg if {
	is_asyncapi_spec
	ver := object.get(input, "asyncapi", "")
	not startswith(ver, "3.")
	msg := sprintf("ouros-asyncapi.yaml must declare AsyncAPI 3.x, got %q", [ver])
}

deny contains msg if {
	is_asyncapi_spec
	not input.servers["ai-nats"]
	msg := "ouros-asyncapi.yaml must declare servers.ai-nats"
}

deny contains msg if {
	is_asyncapi_spec
	some subj in required_subjects
	not subj in declared_addresses
	msg := sprintf("ouros-asyncapi.yaml missing required channel subject %q", [subj])
}

# c) Convergence guard: prevent duplicate shadow registries/scripts when domain already exists
valid_convergence_actions := {"extends", "replaces"}

has_valid_target_artifact(doc) if {
	target := doc.target_artifact
	is_string(target)
	trim_space(target) != ""
}

deny contains msg if {
	input.domain_exists == true
	action := object.get(input, "convergence_action", "")
	not action in valid_convergence_actions
	msg := sprintf(
		"Convergence guard violation for %q: domain_exists=true requires convergence_action in {\"extends\", \"replaces\"}, got %q",
		[object.get(input, "producer", "<unknown>"), action],
	)
}

deny contains msg if {
	input.domain_exists == true
	not has_valid_target_artifact(input)
	msg := sprintf(
		"Convergence guard violation for %q: domain_exists=true requires a non-empty target_artifact",
		[object.get(input, "producer", "<unknown>")],
	)
}
