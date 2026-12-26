 # QA 0.10.44 cgroup attachment

Alert attn-b98c480889e74bd8 reported quarantined:cgroup-attach-failed. The monitor ran in system.slice and the probe selected user.slice. Linux cgroup v2 requires write access to the common ancestor for that migration. The service user lacked that access.

The probe now tries the current unified cgroup and its non-root parent before user.slice. DelegateSubgroup places the monitor in a leaf so the delegated service can host sibling cells under the 2048M limit. The ordering test uses synthetic membership. Live service activation remains pending.

Output from `python3 scripts/testing/test-execution-cell-adapter.py`

```text
execution-cell-adapter-receipt {"decision": "denied", "grant_digest": null, "reason": "epoch-unresolvable", "receipt_id": null, "ts": "2026-12-26T04:33:38Z"}
execution-cell-adapter-receipt {"decision": "denied", "grant_digest": null, "reason": "base-revision-unresolvable", "receipt_id": null, "ts": "2026-12-26T04:33:38Z"}
execution-cell-adapter-receipt {"decision": "denied", "grant_digest": "a2d5ea0579e451e5c10b5e829266f2e60a262911c6b896b77afad098a1d036b7", "reason": "runner-unreachable", "receipt_id": null, "ts": "2026-12-26T04:33:38Z"}
execution-cell-adapter-receipt {"decision": "denied", "grant_digest": "0ad453dbb107de8ebd32d42763dfbe3fb9abbc16008fad56b329d1f2d76ecec2", "reason": "bad-signature", "receipt_id": "7764bf358af34a208334aeebd42b4091", "ts": "2026-12-26T04:33:38Z"}
[PASS] monitor subtree precedes user.slice
[PASS] flag_default_is_off
[PASS] flag_explicit_zero_is_off
[PASS] flag_off_result_is_denied
[PASS] flag_off_reason_is_adapter_disabled
[PASS] flag_off_no_receipt_projected
[PASS] flag_off_no_grant_digest
[PASS] switchboard_flag_default_is_off
[PASS] switchboard_flag_off_never_imports_adapter
[PASS] classify_write_file_matches
[PASS] signed_grant_has_signature
[PASS] signed_grant_id_min_length
[PASS] signature_verifies_ok
[PASS] verify_grant_yields_verified_grant
[PASS] production_signer_is_not_test_only_sign
[PASS] read_file_not_classified
[PASS] absolute_path_not_classified
[PASS] traversal_path_not_classified
[PASS] non_string_content_not_classified
[PASS] tracked_public_key_hex_round_trip
[PASS] tracked_public_key_missing_file_denies
[PASS] tracked_public_key_non_hex_denies
[PASS] tracked_public_key_wrong_length_denies
[PASS] tracked_public_key_trailing_newline_loads
[PASS] missing_key_file_denies
[PASS] missing_key_file_reason
[PASS] missing_key_file_no_grant_digest
[PASS] missing_key_file_receipt_projected
[PASS] non_hex_key_denies
[PASS] wrong_length_hex_key_denies
[PASS] valid_hex_key_loads
[PASS] trailing_newline_hex_key_loads
[PASS] epoch_unresolvable_denies
[PASS] epoch_unresolvable_reason
[PASS] base_revision_unresolvable_denies
[PASS] base_revision_unresolvable_reason
[PASS] runner_unreachable_denies
[PASS] runner_unreachable_reason
[PASS] runner_unreachable_grant_digest_present
[PASS] dev_key_grant_rejected
[PASS] dev_key_grant_reason_is_bad_signature
[PASS] full_green_decision
[PASS] full_green_receipt_id_present
[PASS] full_green_grant_digest_present
[PASS] full_green_receipt_projected
[PASS] full_green_source_repo_untouched
[PASS] receipt_captured
[PASS] receipt_schema_conformant
[PASS] receipt_no_secret_markers
[PASS] receipt_no_raw_path

50/50 passed
AQ_QA_ADAPTER_FIXTURE={"denial":"signing-key-unavailable","success":"green"}
```
