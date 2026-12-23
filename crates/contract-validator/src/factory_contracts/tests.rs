use super::*;

#[test]
fn validates_all_contracts() {
    let cases = [
        (
            "sarif.normalized.v1",
            r#","tool":"lint","findings":[{"rule_id":"R","severity":"warning","file":"x","line":1,"message":"m","fingerprint":"f"}]"#,
            "\"warning\"",
            "\"invalid\"",
        ),
        (
            "task.capability.v1",
            r#","task_id":"x","autonomy_tier":"T2","allowed_tools":[],"read_mounts":[],"write_mounts":[],"egress_allowlist":[],"token_budget":100,"max_ttl_seconds":60"#,
            "\"T2\"",
            "\"T4\"",
        ),
        (
            "probe.finding.v1",
            r#","probe_id":"p","severity":"high","file":"x","line":1,"evidence_trace":["e"],"claim":"c","confidence":0.5"#,
            "\"high\"",
            "\"invalid\"",
        ),
        (
            "judge.verdict.v1",
            r#","verdict":"PASS","verified_findings":["f"],"rejected_findings":[],"commit_sha":"012abc""#,
            "\"PASS\"",
            "\"MAYBE\"",
        ),
        (
            "ratchet.baseline.v1",
            r#","generated_at":"2026-12-21T00:00:00Z","metrics":{"ruff_warnings":0,"basedpyright_errors":0,"clippy_warnings":0,"aq_qa_pass_count":10}"#,
            "\"ruff_warnings\":0",
            "\"ruff_warnings\":-1",
        ),
    ];
    for (version, fields, valid, invalid) in cases {
        let prefix = format!(r#"{{"schema_version":"{version}""#);
        let payload = format!("{prefix}{fields}}}");
        assert_eq!(validate(version, &payload), Ok(()));
        assert!(validate(version, &payload.replace(valid, invalid)).is_err());
        assert!(validate(version, &format!("{prefix}}}")).is_err());
        assert!(validate(version, &payload.replace(version, "unknown")).is_err());
    }
    let negative = r#"{"schema_version":"task.capability.v1","task_id":"x","autonomy_tier":"T0","allowed_tools":[],"read_mounts":[],"write_mounts":[],"egress_allowlist":[],"token_budget":-1,"max_ttl_seconds":60}"#;
    assert!(validate("task.capability.v1", negative)
        .unwrap_err()
        .contains("token_budget"));
    assert!(validate(
        "task.capability.v1",
        &negative.replace("-1", "10").replace(":60", ":-1")
    )
    .unwrap_err()
    .contains("max_ttl_seconds"));
}

#[test]
fn classifies_highest_tier() {
    assert_eq!(classify_paths(&[]), "T0");
    assert_eq!(
        classify_paths(&["docs/setup.md", "tests/test_worker.py"]),
        "T0"
    );
    assert_eq!(classify_paths(&["docs/setup.md", "src/worker.py"]), "T1");
    assert_eq!(
        classify_paths(&["src/worker.py", "nix/modules/service.nix"]),
        "T2"
    );
    for path in [
        "nix/modules/core/options.nix",
        ".sops.yaml",
        "AGENTS.md",
        "CLAUDE.md",
        "prompts/example.md",
        "scripts/governance/gate.sh",
        "crates/contract-validator/src/main.rs",
        "contracts/schema.json",
    ] {
        assert_eq!(
            classify_paths(&["nix/modules/service.nix", path]),
            "T3",
            "{path}"
        );
    }
}

#[test]
fn detects_test_tampering_and_honors_override() {
    let diff = r#"diff --git a/tests/test_worker.py b/tests/test_worker.py
--- a/tests/test_worker.py
+++ b/tests/test_worker.py
@@ -1,3 +1,2 @@
-    assert ok
-    self.assertEqual(1, result)
+@pytest.mark.skip(reason="disabled")
+@unittest.skip("disabled")
diff --git a/tests/worker.rs b/tests/worker.rs
--- a/tests/worker.rs
+++ b/tests/worker.rs
@@ -1 +1 @@
-    assert_eq!(1, result);
+#[ignore]
diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -1 +0,0 @@
-assert ok
"#;
    assert_eq!(
        check_diff_for_test_tampering(diff, "").unwrap_err().len(),
        6
    );
    assert_eq!(
        check_diff_for_test_tampering(diff, "owner approved [TEST-OVERRIDE-APPROVED]"),
        Ok(())
    );
    assert_eq!(check_diff_for_test_tampering("--- a/tests/test_worker.py\n+++ b/tests/test_worker.py\n@@ -1 +1,2 @@\n assert ok\n+assert other", ""), Ok(()));
}
