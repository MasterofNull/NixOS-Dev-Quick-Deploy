#!/usr/bin/env bash
# tier0.d: verify portable factory kit parity between
# factory/packs/dp1-portable-core-kit.json, contracts/factory-domain-pack-v1.json,
# and scripts/ai/aq-factory (software-dev-factory-rollout K11).
# Env override: KIT_PARITY_ROOT (defaults to repo root; used by unit tests).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${KIT_PARITY_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
export KIT_PARITY_ROOT="$REPO_ROOT"

python3 - <<'PY'
import json
import os
import re
import sys
from pathlib import Path

TAG = "[tier0.d/check-kit-parity]"
root = Path(os.environ["KIT_PARITY_ROOT"]).resolve()

pack_path = root / "factory" / "packs" / "dp1-portable-core-kit.json"
schema_path = root / "contracts" / "factory-domain-pack-v1.json"
cli_path = root / "scripts" / "ai" / "aq-factory"

errors: list[str] = []

for label, p in (
    ("portable kit manifest", pack_path),
    ("domain pack schema", schema_path),
    ("aq-factory CLI", cli_path),
):
    if not p.is_file():
        errors.append(f"missing {label}: {p.relative_to(root)}")

if errors:
    for err in errors:
        print(f"{TAG} FAIL: {err}", file=sys.stderr)
    sys.exit(1)

try:
    pack = json.loads(pack_path.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError) as exc:
    print(f"{TAG} FAIL: invalid JSON in {pack_path.relative_to(root)}: {exc}", file=sys.stderr)
    sys.exit(1)

try:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError) as exc:
    print(f"{TAG} FAIL: invalid JSON in {schema_path.relative_to(root)}: {exc}", file=sys.stderr)
    sys.exit(1)

if not isinstance(pack, dict):
    errors.append("dp1-portable-core-kit.json root must be a JSON object")
else:
    required = set(schema.get("required", []))
    props = schema.get("properties", {})
    missing_keys = sorted(required - set(pack.keys()))
    if missing_keys:
        errors.append(f"dp1-portable-core-kit.json missing required keys: {', '.join(missing_keys)}")

    if schema.get("additionalProperties") is False:
        extra_keys = sorted(set(pack.keys()) - set(props.keys()))
        if extra_keys:
            errors.append(f"dp1-portable-core-kit.json has disallowed extra keys: {', '.join(extra_keys)}")

    expected_ver = props.get("schema_version", {}).get("const")
    if expected_ver and pack.get("schema_version") != expected_ver:
        errors.append(f"schema_version={pack.get('schema_version')!r} != expected {expected_ver!r}")

    pack_id_pat = props.get("pack_id", {}).get("pattern")
    pack_id = str(pack.get("pack_id") or "")
    if pack_id_pat and not re.fullmatch(pack_id_pat, pack_id):
        errors.append(f"pack_id={pack_id!r} does not match schema pattern {pack_id_pat!r}")

    valid_statuses = set(props.get("status", {}).get("enum", []))
    if valid_statuses and pack.get("status") not in valid_statuses:
        errors.append(f"status={pack.get('status')!r} not in {sorted(valid_statuses)}")

    valid_iso = set(props.get("isolation_mode", {}).get("enum", []))
    if valid_iso and pack.get("isolation_mode") not in valid_iso:
        errors.append(f"isolation_mode={pack.get('isolation_mode')!r} not in {sorted(valid_iso)}")

    for path_key in ("entry_manifest", "parity_test"):
        rel = pack.get(path_key)
        if not isinstance(rel, str) or not rel.strip():
            errors.append(f"{path_key} must be a non-empty string")
        elif not (root / rel).exists():
            errors.append(f"{path_key} target missing on disk: {rel}")

    layers = pack.get("layers")
    if not isinstance(layers, list) or not layers:
        errors.append("layers must be a non-empty list")
    else:
        for layer in layers:
            if not isinstance(layer, str) or not layer.strip():
                errors.append(f"invalid layer entry: {layer!r}")
            elif not (root / layer).exists():
                errors.append(f"declared layer missing on disk: {layer}")
        if "scripts/ai/aq-factory" not in layers:
            errors.append("scripts/ai/aq-factory must be declared in dp1-portable-core-kit.json layers")
        if "contracts/factory-domain-pack-v1.json" not in layers:
            errors.append("contracts/factory-domain-pack-v1.json must be declared in dp1-portable-core-kit.json layers")

cli_text = cli_path.read_text(encoding="utf-8")
required_cli_symbols = (
    "DEFAULT_KIT_ROOT",
    "def cmd_init(",
    "def cmd_doctor(",
    "def cmd_retrofit(",
    "def cmd_update(",
    "def cmd_validate_pack(",
)
for sym in required_cli_symbols:
    if sym not in cli_text:
        errors.append(f"scripts/ai/aq-factory missing required parity symbol: {sym}")

if errors:
    for err in errors:
        print(f"{TAG} FAIL: {err}", file=sys.stderr)
    sys.exit(1)

print(
    f"{TAG} PASS (pack={pack['pack_id']}, layers={len(pack['layers'])}, "
    f"cli_symbols={len(required_cli_symbols)})"
)
PY
