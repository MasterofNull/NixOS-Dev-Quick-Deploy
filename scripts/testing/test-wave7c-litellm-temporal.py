#!/usr/bin/env python3
"""Check the Wave-7c LiteLLM shadow config and Temporal service defaults."""

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_litellm_shadow_config():
    config_path = ROOT / "config/litellm/shadow-config.yaml"
    # JSON is a YAML subset and keeps this test runnable with stdlib-only CI.
    config = json.loads(config_path.read_text(encoding="utf-8"))
    ports = {"local-chat": 8080, "local-embed": 8081, "local-small": 8082}
    assert config.keys() == {"model_list", "general_settings"}
    assert config["general_settings"].keys() == {"store_model_in_db"}
    assert config["general_settings"]["store_model_in_db"] is False
    models = config["model_list"]
    assert isinstance(models, list) and len(models) == len(ports)
    assert {entry["model_name"] for entry in models} == ports.keys()
    for entry in models:
        name = entry["model_name"]
        assert entry == {
            "model_name": name,
            "litellm_params": {
                "model": f"openai/{name}",
                "api_base": f"http://127.0.0.1:{ports[name]}/v1",
                "api_key": "os.environ/LITELLM_LOCAL_KEY",
            },
        }


def test_temporal_service():
    path = ROOT / "nix/modules/services/temporal.nix"
    nix_instantiate = shutil.which("nix-instantiate")
    if nix_instantiate:
        subprocess.run(
            [nix_instantiate, "--parse", str(path)],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    source = path.read_text(encoding="utf-8")
    for setting in (
        'enable = lib.mkEnableOption "Local loopback Temporal durable workflow server";',
        'default = "127.0.0.1";',
        "default = 7233;",
        "default = 8233;",
        "config = lib.mkIf cfg.enable {",
        "systemd.services.ai-temporal = {",
        "DynamicUser = true;",
        "NoNewPrivileges = true;",
        'ProtectSystem = "strict";',
        'ProtectHome = "read-only";',
        "PrivateTmp = true;",
        'IPAddressDeny = "any";',
        'IPAddressAllow = "localhost";',
        'StateDirectory = "ai-temporal";',
        "--db-filename /var/lib/ai-temporal/temporal.db",
    ):
        assert setting in source, f"Missing Temporal setting: {setting}"


if __name__ == "__main__":
    test_litellm_shadow_config()
    test_temporal_service()
    print("Wave-7c configuration checks passed")
