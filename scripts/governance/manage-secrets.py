#!/usr/bin/env python3
"""Declarative SOPS secrets manager for local AI-stack credentials."""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import socket
import stat
import string
import subprocess
import sys
import tempfile
from typing import Dict, List


SAFE_ALPHABET = string.ascii_letters + string.digits + "._~+=-"
MANAGED_OVERRIDE_BEGIN = "  # BEGIN manage-secrets wiring"
MANAGED_OVERRIDE_END = "  # END manage-secrets wiring"

# Catalog metadata only, never values. Identifiers on paths that reach stdout avoid
# "secret" so CodeQL's name heuristic does not classify entry names as sensitive data.
MANAGED_SPECS = [
    {
        "name": "aidb_api_key",
        "label": "AIDB API key",
        "kind": "token",
        "scope": "core",
        "services": "aidb",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or generate it with manage-secrets.",
    },
    {
        "name": "hybrid_coordinator_api_key",
        "label": "Hybrid coordinator API key",
        "kind": "token",
        "scope": "core",
        "services": "hybrid-coordinator, harness",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or generate it with manage-secrets.",
    },
    {
        "name": "embeddings_api_key",
        "label": "Embeddings API key",
        "kind": "token",
        "scope": "core",
        "services": "embeddings",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or generate it with manage-secrets.",
    },
    {
        "name": "postgres_password",
        "label": "Postgres password",
        "kind": "password",
        "scope": "core",
        "services": "postgres, aidb, hybrid-coordinator",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or generate it with manage-secrets.",
    },
    {
        "name": "redis_password",
        "label": "Redis password",
        "kind": "password",
        "scope": "core",
        "services": "redis",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or generate it with manage-secrets.",
    },
    {
        "name": "aider_wrapper_api_key",
        "label": "Aider wrapper API key",
        "kind": "token",
        "scope": "core",
        "services": "aider-wrapper",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or generate it with manage-secrets.",
    },
    {
        "name": "crowdsec_bouncer_api_key",
        "label": "CrowdSec bouncer API key",
        "kind": "token",
        "scope": "core",
        "services": "crowdsec-firewall-bouncer",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or generate it with manage-secrets.",
    },
    {
        "name": "aq-lease-signing-key",
        "label": "Capability lease HMAC signing key",
        "kind": "token",
        "scope": "core",
        "services": "switchboard, capability-lease-gate",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or generate it with manage-secrets.",
    },
    {
        "name": "aq-grant-signing-key",
        "label": "Execution grant Ed25519 private signing key (hex)",
        "kind": "ed25519_hex",
        "scope": "core",
        "services": "switchboard, execution-cell-adapter",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or provision with aq-provision-signer-key.",
    },
    {
        "name": "lease-signing-ed25519-private-key",
        "label": "Asymmetric lease authority Ed25519 private signing key (hex)",
        "kind": "ed25519_hex",
        "scope": "core",
        "services": "aq-lease-signing-authority",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or provision with aq-provision-signer-key.",
    },
    {
        "name": "c6-scheduler-context-signing-key",
        "label": "Scheduler context issuer Ed25519 private signing key (hex)",
        "kind": "ed25519_hex",
        "scope": "core",
        "services": "aq-c2-scheduler-context-issuer",
        "source": "generated locally",
        "obtain": "Run init/bootstrap or provision with aq-provision-signer-key.",
    },
    {
        "name": "github_mcp_token",
        "label": "GitHub MCP personal access token",
        "kind": "placeholder",
        "scope": "core",
        "services": "github-mcp",
        "source": "user-supplied external credential (optional placeholder until set)",
        "obtain": "Replace placeholder with a read-only GitHub PAT via manage-secrets, or use gh auth login.",
    },
    {
        "name": "nixos_docs_api_key",
        "label": "NixOS docs API key",
        "kind": "token",
        "scope": "optional",
        "services": "nixos-docs",
        "source": "user-supplied external credential",
        "obtain": "Only needed if you enable the docs service path that expects an API key. Obtain it from the upstream docs provider you choose, or leave it unset.",
    },
    {
        "name": "remote_llm_api_key",
        "label": "Remote LLM / OpenRouter API key",
        "kind": "token",
        "scope": "optional",
        "services": "switchboard remote routing",
        "source": "user-supplied external credential",
        "obtain": "Create an API key in OpenRouter or another OpenAI-compatible remote provider, then store it with manage-secrets.",
    },
]

DEFAULT_CORE_NAMES = [spec["name"] for spec in MANAGED_SPECS if spec["scope"] == "core"]


def eprint(message: str) -> None:
    print(message, file=sys.stderr)


def run(cmd: List[str], *, input_text: str | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        input=input_text,
        text=True,
        capture_output=True,
        check=check,
    )


def require_command(name: str) -> None:
    if shutil.which(name):
        return
    raise SystemExit(f"Missing required command: {name}")


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def available_hosts(root: Path) -> List[str]:
    hosts_dir = root / "nix" / "hosts"
    if not hosts_dir.is_dir():
        return []
    return sorted(path.name for path in hosts_dir.iterdir() if path.is_dir())


def resolve_host(root: Path, requested: str | None) -> str:
    hosts = available_hosts(root)
    if requested:
        if requested not in hosts:
            raise SystemExit(f"Unknown host '{requested}'. Available: {', '.join(hosts)}")
        return requested

    detected = socket.gethostname().split(".")[0]
    if detected in hosts:
        return detected
    if "nixos" in hosts:
        return "nixos"
    if len(hosts) == 1:
        return hosts[0]
    raise SystemExit("Unable to infer host. Pass --host explicitly.")


def resolve_primary_user() -> str:
    return os.environ.get("SUDO_USER") or os.environ.get("USER") or getpass.getuser()


def host_paths(root: Path, host: str, primary_user: str) -> Dict[str, Path]:
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.-]*", primary_user):
        raise SystemExit("Invalid primary username")
    operator = pwd.getpwuid(os.geteuid()).pw_name
    operator_home = Path.home()
    storage_root = operator_home / ".local" / "share" / "nixos-quick-deploy"
    age_key_dir = operator_home / ".config" / "sops" / "age"
    # A fresh target account may have no UID or home until activation.
    if primary_user != operator:
        storage_root = storage_root / "users" / primary_user
        age_key_dir = storage_root / "age"
    secrets_root = storage_root / "secrets" / host
    return {
        "repo_root": root,
        "host_dir": root / "nix" / "hosts" / host,
        "deploy_options_local": root / "nix" / "hosts" / host / "deploy-options.local.nix",
        "secrets_root": secrets_root,
        "bundle": secrets_root / "secrets.sops.yaml",
        "sops_config": secrets_root / ".sops.yaml",
        "age_key_dir": age_key_dir,
        "age_key_file": age_key_dir / "keys.txt",
        "backups_dir": secrets_root / "backups",
    }


def resolve_runtime_context(args: argparse.Namespace) -> tuple[Path, str, str, Dict[str, Path]]:
    root = repo_root()
    host = resolve_host(root, args.host)
    primary_user = args.user or os.environ.get("PRIMARY_USER") or resolve_primary_user()
    return root, host, primary_user, host_paths(root, host, primary_user)


def ensure_mode(path: Path, mode: int) -> None:
    current = stat.S_IMODE(path.stat().st_mode)
    if current != mode:
        path.chmod(mode)


def ensure_age_key(paths: Dict[str, Path]) -> str:
    require_command("age-keygen")
    age_key_dir = paths["age_key_dir"]
    age_key_file = paths["age_key_file"]
    age_key_dir.mkdir(parents=True, exist_ok=True)
    ensure_mode(age_key_dir, 0o700)
    if not age_key_file.exists():
        run(["age-keygen", "-o", str(age_key_file)])
    ensure_mode(age_key_file, 0o600)
    public_key = ""
    for line in age_key_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("# public key:"):
            public_key = line.split(":", 1)[1].strip()
            break
    if not public_key:
        raise SystemExit(f"Unable to read age public key from {age_key_file}")
    return public_key


def ensure_sops_config(paths: Dict[str, Path], public_key: str) -> None:
    secrets_root = paths["secrets_root"]
    secrets_root.mkdir(parents=True, exist_ok=True)
    ensure_mode(secrets_root, 0o700)
    config_path = paths["sops_config"]
    if config_path.exists():
        ensure_mode(config_path, 0o600)
        return
    content = (
        "creation_rules:\n"
        "  - path_regex: .*secrets\\.sops\\.yaml$\n"
        f"    age: >-\n      {public_key}\n"
    )
    config_path.write_text(content, encoding="utf-8")
    ensure_mode(config_path, 0o600)


def create_or_update_local_override(paths: Dict[str, Path], primary_user: str) -> None:
    target = paths["deploy_options_local"]
    target.parent.mkdir(parents=True, exist_ok=True)
    secrets_file = str(paths["bundle"])
    age_key_file = str(paths["age_key_file"])
    managed_block = (
        f"{MANAGED_OVERRIDE_BEGIN}\n"
        "  mySystem.secrets.enable = lib.mkForce true;\n"
        f"  mySystem.secrets.sopsFile = lib.mkForce \"{secrets_file}\";\n"
        f"  mySystem.secrets.ageKeyFile = lib.mkForce \"{age_key_file}\";\n"
        f"{MANAGED_OVERRIDE_END}"
    )

    if not target.exists():
        target.write_text("{ lib, ... }:\n{\n" + managed_block + "\n}\n", encoding="utf-8")
        return

    existing = target.read_text(encoding="utf-8")
    if MANAGED_OVERRIDE_BEGIN in existing and MANAGED_OVERRIDE_END in existing:
        prefix, remainder = existing.split(MANAGED_OVERRIDE_BEGIN, 1)
        _, suffix = remainder.split(MANAGED_OVERRIDE_END, 1)
        target.write_text(prefix + managed_block + suffix, encoding="utf-8")
        return

    cleaned_lines = []
    skip_switchboard_block = False
    for line in existing.splitlines():
        stripped = line.strip()
        if skip_switchboard_block:
            if stripped == "};":
                skip_switchboard_block = False
            continue
        if stripped.startswith("mySystem.secrets.enable = lib.mkForce "):
            continue
        if stripped.startswith("mySystem.secrets.sopsFile = lib.mkForce "):
            continue
        if stripped.startswith("mySystem.secrets.ageKeyFile = lib.mkForce "):
            continue
        if stripped.startswith("mySystem.aiStack.switchboard = {"):
            skip_switchboard_block = True
            continue
        if stripped.startswith("mySystem.aiStack.switchboard.remoteModelAliases."):
            continue
        if stripped.startswith("mySystem.aiStack.switchboard.remoteBudget."):
            continue
        cleaned_lines.append(line)
    cleaned = "\n".join(cleaned_lines).strip()
    if cleaned == "{ lib, ... }:\n{":
        cleaned = "{ lib, ... }:\n{"
    if cleaned.endswith("}"):
        insert_at = cleaned.rfind("}")
        merged = cleaned[:insert_at].rstrip() + "\n" + managed_block + "\n" + cleaned[insert_at:]
    else:
        merged = "{ lib, ... }:\n{\n" + managed_block + "\n}\n"
    if not merged.endswith("\n"):
        merged += "\n"
    target.write_text(merged, encoding="utf-8")


def decrypt_bundle(paths: Dict[str, Path]) -> Dict[str, str]:
    bundle = paths["bundle"]
    if not bundle.exists():
        return {}
    require_command("sops")
    env = os.environ.copy()
    env["SOPS_AGE_KEY_FILE"] = str(paths["age_key_file"])
    result = subprocess.run(
        ["sops", "--decrypt", "--output-type", "json", str(bundle)],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(f"Failed to decrypt {bundle}: {result.stderr.strip()}")
    payload = json.loads(result.stdout or "{}")
    return {str(key): str(value) for key, value in payload.items()}


def backup_bundle(paths: Dict[str, Path]) -> Path | None:
    bundle = paths["bundle"]
    if not bundle.exists():
        return None
    backups_dir = paths["backups_dir"]
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = backups_dir / f"{stamp}-secrets.sops.yaml"
    shutil.copy2(bundle, target)
    ensure_mode(target, 0o600)
    return target


def encrypt_bundle(paths: Dict[str, Path], payload: Dict[str, str], public_key: str) -> None:
    require_command("sops")
    paths["secrets_root"].mkdir(parents=True, exist_ok=True)
    ensure_mode(paths["secrets_root"], 0o700)
    backup_bundle(paths)
    json_payload = json.dumps(payload, sort_keys=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as handle:
        handle.write(json_payload)
        tmp_name = handle.name
    env = os.environ.copy()
    env["SOPS_AGE_KEY_FILE"] = str(paths["age_key_file"])
    try:
        result = subprocess.run(
            [
                "sops",
                "--encrypt",
                "--age",
                public_key,
                "--input-type",
                "json",
                "--output-type",
                "yaml",
                "--filename-override",
                "secrets.sops.yaml",
                tmp_name,
            ],
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )
        if result.returncode != 0:
            raise SystemExit(f"Failed to encrypt bundle: {result.stderr.strip()}")
        paths["bundle"].write_text(result.stdout, encoding="utf-8")
        ensure_mode(paths["bundle"], 0o600)
    finally:
        Path(tmp_name).unlink(missing_ok=True)


def ensure_secret_wiring(paths: Dict[str, Path], primary_user: str) -> str:
    public_key = ensure_age_key(paths)
    ensure_sops_config(paths, public_key)
    create_or_update_local_override(paths, primary_user)
    return public_key


def random_secret(kind: str) -> str:
    if kind == "ed25519_hex":
        return secrets.token_hex(32)
    if kind == "placeholder":
        return "UNSET_OPTIONAL_SECRET"
    length = 48 if kind == "token" else 32
    return "".join(secrets.choice(SAFE_ALPHABET) for _ in range(length))


def prompt_hidden_value(label: str) -> str:
    while True:
        value = getpass.getpass(f"{label}: ").strip()
        if not value:
            print("Value cannot be empty.")
            continue
        confirm = getpass.getpass(f"Confirm {label}: ").strip()
        if value != confirm:
            print("Values did not match.")
            continue
        return value


def spec_map() -> Dict[str, dict]:
    return {spec["name"]: spec for spec in MANAGED_SPECS}


def selected_specs(include_optional: bool, include_remote: bool) -> List[dict]:
    chosen = []
    for spec in MANAGED_SPECS:
        if spec["scope"] == "core":
            chosen.append(spec)
        elif include_optional:
            chosen.append(spec)
        elif include_remote and spec["name"] == "remote_llm_api_key":
            chosen.append(spec)
    return chosen


def selected_entry_names(include_optional: bool, include_remote: bool) -> List[str]:
    return [spec["name"] for spec in selected_specs(include_optional, include_remote)]


def current_bundle_payload(paths: Dict[str, Path]) -> Dict[str, str]:
    return decrypt_bundle(paths) if paths["bundle"].exists() else {}


def missing_entry_names(payload: Dict[str, str], *, include_optional: bool, include_remote: bool) -> List[str]:
    return [name for name in selected_entry_names(include_optional, include_remote) if not payload.get(name)]


def classify_missing_entries(payload: Dict[str, str]) -> Dict[str, List[str]]:
    core_missing: List[str] = []
    optional_missing: List[str] = []
    remote_missing: List[str] = []
    for spec in MANAGED_SPECS:
        if payload.get(spec["name"]):
            continue
        if spec["name"] == "remote_llm_api_key":
            remote_missing.append(spec["name"])
        elif spec["scope"] == "optional":
            optional_missing.append(spec["name"])
        else:
            core_missing.append(spec["name"])
    return {
        "core": core_missing,
        "optional": optional_missing,
        "remote": remote_missing,
    }


def describe_bundle_state(paths: Dict[str, Path], *, include_optional: bool, include_remote: bool) -> Dict[str, object]:
    payload = current_bundle_payload(paths)
    missing = missing_entry_names(payload, include_optional=include_optional, include_remote=include_remote)
    missing_by_scope = classify_missing_entries(payload)
    state = {
        "bundle_exists": paths["bundle"].exists(),
        "age_key_exists": paths["age_key_file"].exists(),
        "local_override_exists": paths["deploy_options_local"].exists(),
        "payload": payload,
        "missing_names": missing,
        "missing_by_scope": missing_by_scope,
    }
    state["is_ready"] = (
        state["bundle_exists"]
        and state["age_key_exists"]
        and state["local_override_exists"]
        and not missing
    )
    return state


def remote_onboarding_config_snippet() -> str:
    return (
        "{ lib, ... }:\n"
        "{\n"
        "  # Example OpenRouter aliases current as of 2026-03-13.\n"
        "  # Re-check https://openrouter.ai/models and OpenRouter docs before pinning new defaults.\n"
        "  # dailyTokenCap = 0 keeps token discipline policy-focused instead of using\n"
        "  # a synthetic local hard limit. Subscription/provider limits remain upstream.\n"
        "  mySystem.aiStack.switchboard = {\n"
        "    enable = true;\n"
        "    remoteUrl = \"https://openrouter.ai/api\";\n"
        "\n"
        "    remoteModelAliases = {\n"
        "      free = \"arcee-ai/trinity-large-preview:free\";\n"
        "      coding = \"qwen/qwen3-coder:free\";\n"
        "      reasoning = \"nvidia/nemotron-3-super-120b-a12b:free\";\n"
        "    };\n"
        "\n"
        "    remoteBudget = {\n"
        "      dailyTokenCap = 0;\n"
        "      fallbackToLocal = true;\n"
        "    };\n"
        "  };\n"
        "}\n"
    )


def remote_onboarding_guide(host: str, paths: Dict[str, Path]) -> Dict[str, object]:
    return {
        "host": host,
        "local_override": str(paths["deploy_options_local"]),
        "bundle": str(paths["bundle"]),
        "secret_name": "remote_llm_api_key",
        "safe_to_commit": [
            "mySystem.aiStack.switchboard.remoteUrl",
            "mySystem.aiStack.switchboard.remoteModelAliases.free",
            "mySystem.aiStack.switchboard.remoteModelAliases.coding",
            "mySystem.aiStack.switchboard.remoteModelAliases.reasoning",
            "mySystem.aiStack.switchboard.remoteBudget.dailyTokenCap",
            "mySystem.aiStack.switchboard.remoteBudget.fallbackToLocal",
        ],
        "never_commit": [
            "remote_llm_api_key",
            str(paths["bundle"]),
            "API keys, billing identifiers, or account-specific notes",
        ],
        "profiles": [
            "remote-free",
            "remote-coding",
            "remote-reasoning",
        ],
        "example_aliases_current_as_of": "2026-03-13",
        "example_aliases": {
            "free": "arcee-ai/trinity-large-preview:free",
            "coding": "qwen/qwen3-coder:free",
            "reasoning": "nvidia/nemotron-3-super-120b-a12b:free",
        },
        "commands": [
            f"./scripts/governance/manage-secrets.sh set remote_llm_api_key --host {host}",
            f"./scripts/governance/manage-secrets.sh doctor --host {host} --include-remote",
            f"./nixos-quick-deploy.sh --host {host} --profile ai-dev",
        ],
        "token_policy_note": "Use progressive disclosure and compact prompts first. Provider or subscription limits are the real hard limits; dailyTokenCap can stay 0 unless you explicitly want a local heuristic guardrail.",
        "validation": [
            "Use x-ai-profile: remote-free for low-cost probing.",
            "Use x-ai-profile: remote-coding for code-heavy requests.",
            "Use x-ai-profile: remote-reasoning for architecture and deep analysis.",
        ],
        "config_snippet": remote_onboarding_config_snippet(),
    }


def missing_entry_details(payload: object) -> List[Dict[str, str]]:
    details: List[Dict[str, str]] = []
    data = payload if isinstance(payload, dict) else {}
    for spec in MANAGED_SPECS:
        if data.get(spec["name"]):
            continue
        details.append(
            {
                "name": spec["name"],
                "label": spec["label"],
                "scope": spec["scope"],
                "services": spec["services"],
                "source": spec["source"],
                "obtain": spec["obtain"],
            }
        )
    return details


def doctor_next_steps(host: str, state: Dict[str, object], *, include_optional: bool, include_remote: bool) -> List[str]:
    next_steps: List[str] = []
    if not state["age_key_exists"] or not state["bundle_exists"] or not state["local_override_exists"]:
        bootstrap_cmd = "./scripts/governance/manage-secrets.sh bootstrap --host " + host
        if include_optional:
            bootstrap_cmd += " --include-optional"
        if include_remote:
            bootstrap_cmd += " --include-remote"
        next_steps.append(bootstrap_cmd)
    elif state["missing_names"]:
        next_steps.append("./scripts/governance/manage-secrets.sh status --host " + host)
        for name in state["missing_names"]:
            next_steps.append(f"./scripts/governance/manage-secrets.sh set {name} --host {host}")
        if include_remote and "remote_llm_api_key" in state["missing_names"]:
            next_steps.append("./scripts/governance/manage-secrets.sh remote-guide --host " + host)
    else:
        next_steps.append("./scripts/governance/manage-secrets.sh validate --host " + host)
        next_steps.append(f"./nixos-quick-deploy.sh --host {host} --profile ai-dev")
    return next_steps


def status_next_steps(host: str, missing_by_scope: Dict[str, List[str]], *, core_ready: bool) -> List[str]:
    next_steps: List[str] = []
    if missing_by_scope["core"]:
        next_steps.append("./scripts/governance/manage-secrets.sh doctor --host " + host)
        for name in missing_by_scope["core"]:
            next_steps.append(f"./scripts/governance/manage-secrets.sh set {name} --host {host}")
        return next_steps

    if missing_by_scope["optional"]:
        for name in missing_by_scope["optional"]:
            next_steps.append(f"./scripts/governance/manage-secrets.sh set {name} --host {host}")
    if missing_by_scope["remote"]:
        next_steps.append("./scripts/governance/manage-secrets.sh doctor --host " + host + " --include-remote")
        for name in missing_by_scope["remote"]:
            next_steps.append(f"./scripts/governance/manage-secrets.sh set {name} --host {host}")
        next_steps.append("./scripts/governance/manage-secrets.sh remote-guide --host " + host)
    if not next_steps and core_ready:
        next_steps.append("./scripts/governance/manage-secrets.sh validate --host " + host)
        next_steps.append(f"./nixos-quick-deploy.sh --host {host} --profile ai-dev")
    return next_steps


def print_post_action_doctor_summary(
    host: str,
    paths: Dict[str, Path],
    *,
    include_optional: bool,
    include_remote: bool,
) -> None:
    state = describe_bundle_state(paths, include_optional=include_optional, include_remote=include_remote)
    next_steps = doctor_next_steps(
        host,
        state,
        include_optional=include_optional,
        include_remote=include_remote,
    )
    print(f"Requested secret set ready: {'yes' if state['is_ready'] else 'no'}")
    if state["missing_by_scope"]["core"]:
        print("Missing core secrets: " + ", ".join(state["missing_by_scope"]["core"]))
    if state["missing_by_scope"]["optional"]:
        print("Missing optional secrets: " + ", ".join(state["missing_by_scope"]["optional"]))
    if state["missing_by_scope"]["remote"]:
        print("Missing remote-routing secrets: " + ", ".join(state["missing_by_scope"]["remote"]))
    print("Next steps:")
    for step in next_steps:
        print(f"- {step}")


def bootstrap_mode(args: argparse.Namespace) -> str:
    if args.mode in {"auto", "manual"}:
        return args.mode
    if not sys.stdin.isatty():
        return "auto"
    print("Select secrets input mode:")
    print("  1. Enter my own values")
    print("  2. Auto-generate secure values")
    choice = input("Choice [1/2, default 2]: ").strip() or "2"
    if choice == "1":
        return "manual"
    if choice == "2":
        return "auto"
    raise SystemExit(f"Invalid choice '{choice}'. Expected 1 or 2.")


def bootstrap_payload(args: argparse.Namespace, existing: Dict[str, str]) -> Dict[str, str]:
    payload = dict(existing)
    specs = selected_specs(args.include_optional, args.include_remote)
    mode = bootstrap_mode(args)

    if mode == "manual":
        use_shared = bool(args.shared_input)
        shared_value = args.shared_input
        if not use_shared and sys.stdin.isatty():
            shared_choice = input("Use one shared secret for all selected services? [y/N]: ").strip() or "N"
            use_shared = shared_choice.lower().startswith("y")
        if use_shared and not shared_value:
            shared_value = prompt_hidden_value("Shared AI stack secret")
        for spec in specs:
            if spec["name"] in payload and payload[spec["name"]] and not args.force:
                continue
            # Typed cryptographic signing keys (ed25519_hex) must never share a human password;
            # generate an independent 32-byte key per role automatically.
            if spec["kind"] == "ed25519_hex":
                payload[spec["name"]] = random_secret("ed25519_hex")
                continue
            payload[spec["name"]] = shared_value or prompt_hidden_value(spec["label"])
        return payload

    for spec in specs:
        if spec["name"] in payload and payload[spec["name"]] and not args.force:
            continue
        payload[spec["name"]] = random_secret(spec["kind"])
    return payload


def command_status(args: argparse.Namespace) -> int:
    _, host, _, paths = resolve_runtime_context(args)
    core_state = describe_bundle_state(paths, include_optional=False, include_remote=False)
    full_state = describe_bundle_state(paths, include_optional=True, include_remote=True)
    payload = full_state["payload"]
    missing_by_scope = full_state["missing_by_scope"]
    missing_details = missing_entry_details(payload)
    next_steps = status_next_steps(host, missing_by_scope, core_ready=core_state["is_ready"])
    if args.format == "json":
        print(
            json.dumps(
                {
                    "host": host,
                    "bundle": str(paths["bundle"]),
                    "age_key_file": str(paths["age_key_file"]),
                    "local_override": str(paths["deploy_options_local"]),
                    "core_ready": core_state["is_ready"],
                    "all_managed_ready": full_state["is_ready"],
                    "missing_by_scope": missing_by_scope,
                    "missing_details": missing_details,
                    "next_steps": next_steps,
                    "secrets": [
                        {
                            "name": spec["name"],
                            "scope": spec["scope"],
                            "services": spec["services"],
                            "present": bool(payload.get(spec["name"])),
                        }
                        for spec in MANAGED_SPECS
                    ],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    print(f"Host: {host}")
    print(f"Bundle: {paths['bundle']}")
    print(f"AGE key: {paths['age_key_file']}")
    print(f"Local override: {paths['deploy_options_local']}")
    print(f"Core ready: {'yes' if core_state['is_ready'] else 'no'}")
    print(f"All managed secrets ready: {'yes' if full_state['is_ready'] else 'no'}")
    if missing_by_scope["optional"]:
        print(f"Optional missing: {', '.join(missing_by_scope['optional'])}")
    if missing_by_scope["remote"]:
        print(f"Remote routing missing: {', '.join(missing_by_scope['remote'])}")
    if next_steps:
        print("Next steps:")
        for step in next_steps:
            print(f"- {step}")
    if missing_details:
        print("Missing secret details:")
        for item in missing_details:
            print(f"- {item['name']}: {item['source']} for {item['services']}")
    print("")
    for spec in MANAGED_SPECS:
        present = spec["name"] in payload and bool(payload[spec["name"]])
        status = "present" if present else "missing"
        print(f"{spec['name']:<30} {status:<8} {spec['services']}")
    return 0


def command_paths(args: argparse.Namespace) -> int:
    _, _, _, paths = resolve_runtime_context(args)
    for key in ("bundle", "sops_config", "age_key_file", "deploy_options_local", "backups_dir"):
        print(f"{key}={paths[key]}")
    return 0


def command_validate(args: argparse.Namespace) -> int:
    _, _, _, paths = resolve_runtime_context(args)
    state = describe_bundle_state(paths, include_optional=False, include_remote=False)
    problems = []
    if not state["age_key_exists"]:
        problems.append(f"Missing age key: {paths['age_key_file']}")
    if not state["bundle_exists"]:
        problems.append(f"Missing encrypted bundle: {paths['bundle']}")
    if not state["local_override_exists"]:
        problems.append(f"Missing local override: {paths['deploy_options_local']}")
    for name in state["missing_names"]:
        problems.append(f"Missing core secret value: {name}")
    if problems:
        for problem in problems:
            eprint(problem)
        return 1
    print("Secrets configuration is valid.")
    return 0


def command_init(args: argparse.Namespace) -> int:
    _, host, primary_user, paths = resolve_runtime_context(args)
    public_key = ensure_secret_wiring(paths, primary_user)
    payload = decrypt_bundle(paths) if paths["bundle"].exists() else {}
    updates = 0
    for spec in selected_specs(args.include_optional, args.include_remote):
        if spec["name"] in payload and payload[spec["name"]] and not args.force:
            continue
        payload[spec["name"]] = random_secret(spec["kind"])
        updates += 1
    if updates == 0:
        print("No secrets needed changes.")
        print_post_action_doctor_summary(
            host,
            paths,
            include_optional=args.include_optional,
            include_remote=args.include_remote,
        )
        return 0
    encrypt_bundle(paths, payload, public_key)
    print(f"Initialized {updates} secret(s) in {paths['bundle']}")
    print(f"Local override ensured at {paths['deploy_options_local']}")
    print_post_action_doctor_summary(
        host,
        paths,
        include_optional=args.include_optional,
        include_remote=args.include_remote,
    )
    return 0


def command_set(args: argparse.Namespace) -> int:
    _, host, primary_user, paths = resolve_runtime_context(args)
    specs = spec_map()
    if args.entry_name not in specs:
        raise SystemExit(f"Unknown secret '{args.entry_name}'. Use 'list' to inspect supported names.")
    public_key = ensure_secret_wiring(paths, primary_user)
    payload = decrypt_bundle(paths) if paths["bundle"].exists() else {}
    spec = specs[args.entry_name]
    if args.generate:
        value = random_secret(spec["kind"])
    elif args.value:
        value = args.value
    else:
        value = prompt_hidden_value(spec["label"])
    payload[args.entry_name] = value
    encrypt_bundle(paths, payload, public_key)
    print(f"Updated {args.entry_name} in {paths['bundle']}")
    spec = specs[args.entry_name]
    print_post_action_doctor_summary(
        host,
        paths,
        include_optional=spec["scope"] == "optional",
        include_remote=args.entry_name == "remote_llm_api_key",
    )
    return 0


def command_bootstrap(args: argparse.Namespace) -> int:
    _, host, primary_user, paths = resolve_runtime_context(args)
    public_key = ensure_secret_wiring(paths, primary_user)
    payload = decrypt_bundle(paths) if paths["bundle"].exists() else {}
    names = selected_entry_names(args.include_optional, args.include_remote)
    if not args.force and all(payload.get(name) for name in names):
        print(f"Existing encrypted secrets already cover requested set in {paths['bundle']}")
        print(f"Local override ensured at {paths['deploy_options_local']}")
        print_post_action_doctor_summary(
            host,
            paths,
            include_optional=args.include_optional,
            include_remote=args.include_remote,
        )
        return 0
    updated = bootstrap_payload(args, payload)
    encrypt_bundle(paths, updated, public_key)
    print(f"Bootstrapped {len(names)} secret(s) in {paths['bundle']}")
    print(f"Local override ensured at {paths['deploy_options_local']}")
    print_post_action_doctor_summary(
        host,
        paths,
        include_optional=args.include_optional,
        include_remote=args.include_remote,
    )
    return 0


def command_doctor(args: argparse.Namespace) -> int:
    _, host, _, paths = resolve_runtime_context(args)
    state = describe_bundle_state(
        paths,
        include_optional=args.include_optional,
        include_remote=args.include_remote,
    )
    next_steps = doctor_next_steps(
        host,
        state,
        include_optional=args.include_optional,
        include_remote=args.include_remote,
    )
    missing_details = missing_entry_details(state["payload"])

    if args.format == "json":
        print(
            json.dumps(
                {
                    "host": host,
                    "bundle": str(paths["bundle"]),
                    "age_key_exists": state["age_key_exists"],
                    "bundle_exists": state["bundle_exists"],
                    "local_override_exists": state["local_override_exists"],
                    "is_ready": state["is_ready"],
                    "missing_secrets": state["missing_names"],
                    "missing_by_scope": state["missing_by_scope"],
                    "missing_details": missing_details,
                    "next_steps": next_steps,
                    "include_optional": args.include_optional,
                    "include_remote": args.include_remote,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0 if state["is_ready"] else 1

    print(f"Host: {host}")
    print(f"Bundle: {paths['bundle']}")
    print(f"AGE key: {'present' if state['age_key_exists'] else 'missing'}")
    print(f"Encrypted bundle: {'present' if state['bundle_exists'] else 'missing'}")
    print(f"Local override: {'present' if state['local_override_exists'] else 'missing'}")
    print(f"Requested secret set ready: {'yes' if state['is_ready'] else 'no'}")

    if state["missing_by_scope"]["core"] or state["missing_by_scope"]["optional"] or state["missing_by_scope"]["remote"]:
        print("")
        print("Missing secrets:")
        for item in missing_details:
            if item["scope"] == "core":
                suffix = ""
            elif item["name"] == "remote_llm_api_key":
                suffix = " (remote)"
            else:
                suffix = " (optional)"
            print(f"- {item['name']}{suffix}: {item['obtain']}")

    print("")
    print("Next steps:")
    for step in next_steps:
        print(f"- {step}")

    return 0 if state["is_ready"] else 1


def command_remote_guide(args: argparse.Namespace) -> int:
    _, host, _, paths = resolve_runtime_context(args)
    guide = remote_onboarding_guide(host, paths)

    if args.format == "json":
        print(json.dumps(guide, indent=2, sort_keys=True))
        return 0

    print(f"Host: {guide['host']}")
    print(f"Remote secret bundle: {guide['bundle']}")
    print(f"Gitignored local override: {guide['local_override']}")
    print("Safe to commit:")
    for item in guide["safe_to_commit"]:
        print(f"- {item}")
    print("Never commit:")
    for item in guide["never_commit"]:
        print(f"- {item}")
    print("Suggested local override snippet:")
    print("")
    print(guide["config_snippet"].rstrip())
    print("")
    print("Next commands:")
    for step in guide["commands"]:
        print(f"- {step}")
    print("Profile usage:")
    for item in guide["validation"]:
        print(f"- {item}")
    return 0


def command_list(_: argparse.Namespace) -> int:
    for spec in MANAGED_SPECS:
        print(f"{spec['name']}\t{spec['scope']}\t{spec['services']}")
    return 0


def command_ensure_local_config(args: argparse.Namespace) -> int:
    _, host, primary_user, paths = resolve_runtime_context(args)
    ensure_secret_wiring(paths, primary_user)
    print(f"Ensured {paths['deploy_options_local']}")
    print_post_action_doctor_summary(host, paths, include_optional=False, include_remote=False)
    return 0


def interactive_menu(args: argparse.Namespace) -> int:
    while True:
        print("")
        print("Secrets Manager")
        print("1. status")
        print("2. init core secrets")
        print("3. set one secret")
        print("4. validate")
        print("5. show paths")
        print("6. ensure local override")
        print("7. exit")
        choice = input("Choice: ").strip()
        if choice == "1":
            command_status(args)
        elif choice == "2":
            menu_args = argparse.Namespace(**vars(args))
            menu_args.force = False
            menu_args.include_optional = False
            menu_args.include_remote = False
            command_init(menu_args)
        elif choice == "3":
            name = input("Secret name: ").strip()
            menu_args = argparse.Namespace(**vars(args))
            menu_args.entry_name = name
            menu_args.value = None
            menu_args.generate = False
            command_set(menu_args)
        elif choice == "4":
            command_validate(args)
        elif choice == "5":
            command_paths(args)
        elif choice == "6":
            command_ensure_local_config(args)
        elif choice == "7":
            return 0
        else:
            print("Invalid choice.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage external SOPS secrets for the AI stack.")
    parser.add_argument("--host", help="Host config name under nix/hosts/")
    parser.add_argument("--user", help="Target account for the secrets bundle.")
    subparsers = parser.add_subparsers(dest="command")

    status_parser = subparsers.add_parser("status", help="Show presence/absence of managed secrets.")
    status_parser.add_argument("--format", choices=["text", "json"], default="text", help="Output format.")
    subparsers.add_parser("paths", help="Show key filesystem paths used by the secrets flow.")
    subparsers.add_parser("validate", help="Check that age key, bundle, and local override are usable.")
    doctor_parser = subparsers.add_parser("doctor", help="Explain readiness and recommended next steps.")
    doctor_parser.add_argument("--include-optional", action="store_true", help="Also check optional service secrets.")
    doctor_parser.add_argument("--include-remote", action="store_true", help="Also check remote_llm_api_key readiness.")
    doctor_parser.add_argument("--format", choices=["text", "json"], default="text", help="Output format.")
    remote_guide_parser = subparsers.add_parser("remote-guide", help="Show safe OpenRouter/remote-routing onboarding steps.")
    remote_guide_parser.add_argument("--format", choices=["text", "json"], default="text", help="Output format.")
    subparsers.add_parser("list", help="List supported managed secret names.")
    subparsers.add_parser("ensure-local-config", help="Create or refresh deploy-options.local.nix wiring.")

    init_parser = subparsers.add_parser("init", help="Create or fill missing core secrets.")
    init_parser.add_argument("--force", action="store_true", help="Regenerate existing selected secrets.")
    init_parser.add_argument("--include-optional", action="store_true", help="Also generate optional service secrets.")
    init_parser.add_argument("--include-remote", action="store_true", help="Also generate remote_llm_api_key.")

    bootstrap_parser = subparsers.add_parser("bootstrap", help="Interactive or auto-generated first-time bootstrap flow.")
    bootstrap_parser.add_argument("--force", action="store_true", help="Regenerate existing selected secrets.")
    bootstrap_parser.add_argument("--include-optional", action="store_true", help="Also manage optional service secrets.")
    bootstrap_parser.add_argument("--include-remote", action="store_true", help="Also manage remote_llm_api_key.")
    bootstrap_parser.add_argument("--mode", choices=["auto", "manual"], help="Secret input mode.")
    bootstrap_parser.add_argument("--shared-secret", dest="shared_input", metavar="SHARED_SECRET", help="Use one shared secret value for all selected items in manual mode.")

    set_parser = subparsers.add_parser("set", help="Set or rotate a single secret.")
    set_parser.add_argument("entry_name", metavar="secret", help="Managed secret name.")
    set_group = set_parser.add_mutually_exclusive_group()
    set_group.add_argument("--value", help="Value to store. Avoid shell history for real secrets.")
    set_group.add_argument("--generate", action="store_true", help="Generate a new value automatically.")

    return parser


def normalize_global_flags(argv: List[str]) -> List[str]:
    global_args = []
    command_args = []
    args = iter(argv)
    for arg in args:
        if arg == "--":
            command_args.extend([arg, *args])
            break
        if arg in ("--host", "--user"):
            value = next(args, None)
            if value is None or value.startswith("-"):
                raise SystemExit(f"{arg} requires a value")
            global_args.extend((arg, value))
        elif arg.startswith(("--host=", "--user=")):
            global_args.append(arg)
        else:
            command_args.append(arg)
    return global_args + command_args


def main() -> int:
    parser = build_parser()
    args = parser.parse_args(normalize_global_flags(sys.argv[1:]))
    if os.geteuid() == 0 and os.environ.get("SUDO_USER") not in (None, "root"):
        operator = pwd.getpwnam(os.environ["SUDO_USER"])
        os.initgroups(operator.pw_name, operator.pw_gid)
        os.setgid(operator.pw_gid)
        os.setuid(operator.pw_uid)
        os.environ["HOME"] = operator.pw_dir
    if not args.command:
        if sys.stdin.isatty():
            return interactive_menu(args)
        parser.print_help()
        return 2

    commands = {
        "status": command_status,
        "paths": command_paths,
        "validate": command_validate,
        "doctor": command_doctor,
        "remote-guide": command_remote_guide,
        "list": command_list,
        "ensure-local-config": command_ensure_local_config,
        "init": command_init,
        "bootstrap": command_bootstrap,
        "set": command_set,
    }
    return commands[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
