use crate::json::{self, Json};

const SCHEMAS: &[&str] = &[
    include_str!("../../../contracts/sarif-normalized-v1.json"),
    include_str!("../../../contracts/task-capability-contract-v1.json"),
    include_str!("../../../contracts/probe-finding-v1.json"),
    include_str!("../../../contracts/judge-verdict-v1.json"),
    include_str!("../../../contracts/ratchet-baseline-v1.json"),
];

pub fn validate(version: &str, text: &str) -> Result<(), String> {
    for schema in SCHEMAS {
        let schema = json::parse(schema)?;
        if schema
            .get("properties")
            .and_then(|p| p.get("schema_version"))
            .and_then(|v| v.get("const"))
            .and_then(Json::as_str)
            == Some(version)
        {
            return validate_value(&schema, &json::parse(text)?, "$");
        }
    }
    Err(format!("unknown contract version: {version}"))
}

// Interpret the keywords used by the embedded contracts.
fn validate_value(schema: &Json, value: &Json, path: &str) -> Result<(), String> {
    if schema
        .get("const")
        .is_some_and(|expected| expected != value)
        || matches!(schema.get("enum"), Some(Json::Arr(values)) if !values.contains(value))
    {
        return Err(format!("{path}: unexpected value"));
    }
    let valid_type = match schema.get("type").and_then(Json::as_str) {
        Some("object") => matches!(value, Json::Obj(_)),
        Some("array") => matches!(value, Json::Arr(_)),
        Some("string") => matches!(value, Json::Str(_)),
        Some("number") => matches!(value, Json::Num(n) if n.is_finite()),
        Some("integer") => matches!(value, Json::Num(n) if n.fract() == 0.0),
        None => true,
        Some(other) => return Err(format!("{path}: unsupported schema type {other}")),
    };
    if !valid_type {
        return Err(format!("{path}: wrong type"));
    }
    if let Json::Num(n) = value {
        if matches!(schema.get("minimum"), Some(Json::Num(min)) if n < min)
            || matches!(schema.get("maximum"), Some(Json::Num(max)) if n > max)
        {
            return Err(format!("{path}: out of range"));
        }
    }
    if let Some(Json::Arr(required)) = schema.get("required") {
        for field in required {
            let name = field.as_str().ok_or("invalid required field in schema")?;
            if value.get(name).is_none() {
                return Err(format!("{path}.{name}: required"));
            }
        }
    }
    if let Some(Json::Obj(properties)) = schema.get("properties") {
        for (name, property) in properties {
            if let Some(field) = value.get(name) {
                validate_value(property, field, &format!("{path}.{name}"))?;
            }
        }
    }
    if let (Some(item), Json::Arr(values)) = (schema.get("items"), value) {
        for (index, value) in values.iter().enumerate() {
            validate_value(item, value, &format!("{path}[{index}]"))?;
        }
    }
    Ok(())
}

fn is_test(path: &str) -> bool {
    let name = path.rsplit('/').next().unwrap_or(path);
    path.split('/')
        .any(|part| matches!(part, "test" | "tests" | "__tests__"))
        || name.starts_with("test_")
        || name.contains("_test.")
        || name.contains(".test.")
        || name.contains(".spec.")
}

pub fn classify_paths(paths: &[&str]) -> &'static str {
    paths
        .iter()
        .map(|path| {
            let path = path.strip_prefix("./").unwrap_or(path);
            let name = path.rsplit('/').next().unwrap_or(path);
            if matches!(name, ".sops.yaml" | "AGENTS.md" | "CLAUDE.md")
                || [
                    "nix/modules/core/",
                    "prompts/",
                    "scripts/governance/",
                    "crates/contract-validator/",
                    "contracts/",
                ]
                .iter()
                .any(|prefix| path.starts_with(prefix))
            {
                "T3"
            } else if path.starts_with("nix/")
                || path.ends_with(".nix")
                || path.ends_with(".service")
                || path.ends_with(".socket")
                || path.starts_with(".github/workflows/")
                || path == "config/system-state-authorities.yaml"
            {
                "T2"
            } else if path.starts_with("docs/") || name.ends_with(".md") || is_test(path) {
                "T0"
            } else {
                "T1"
            }
        })
        .max()
        .unwrap_or("T0")
}

pub fn check_diff_for_test_tampering(diff_text: &str, commit_msg: &str) -> Result<(), Vec<String>> {
    if commit_msg.contains("[TEST-OVERRIDE-APPROVED]") {
        return Ok(());
    }
    let (mut old, mut new) = ("", "");
    let mut in_hunk = false;
    let mut violations = Vec::new();
    for line in diff_text.lines() {
        if line.starts_with("diff --git ") {
            (old, new) = ("", "");
            in_hunk = false;
        } else if line.starts_with("@@ ") {
            in_hunk = true;
        } else if !in_hunk {
            if let Some(path) = line.strip_prefix("--- ") {
                old = diff_path(path, "a/");
            } else if let Some(path) = line.strip_prefix("+++ ") {
                new = diff_path(path, "b/");
            }
        } else if let Some(body) = line.strip_prefix('-') {
            if is_test(old) && has_assertion(body) {
                violations.push(format!("{old}: removed assertion: {}", body.trim()));
            }
        } else if let Some(body) = line.strip_prefix('+') {
            let body = body.trim_start();
            if is_test(new)
                && ["@pytest.mark.skip", "@unittest.skip", "#[ignore"]
                    .iter()
                    .any(|marker| body.starts_with(marker))
            {
                violations.push(format!("{new}: added skip: {body}"));
            }
        }
    }
    if violations.is_empty() {
        Ok(())
    } else {
        Err(violations)
    }
}

fn diff_path<'a>(header: &'a str, prefix: &str) -> &'a str {
    let path = header
        .split('\t')
        .next()
        .unwrap_or(header)
        .trim_matches('"');
    path.strip_prefix(prefix).unwrap_or(path)
}

fn has_assertion(line: &str) -> bool {
    let line = line.trim_start();
    if line.starts_with('#') || line.starts_with("//") {
        return false;
    }
    line.split(|c: char| !c.is_alphanumeric() && c != '_')
        .any(|word| {
            matches!(
                word,
                "assert" | "assertEqual" | "assert_eq" | "assert_ne" | "debug_assert"
            )
        })
        || line.contains("self.assert")
}

#[cfg(test)]
mod tests;
