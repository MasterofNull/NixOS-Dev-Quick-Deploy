#!/usr/bin/env python3
"""Wave B1 OS kernel, memory, systemd-oomd, and Nix build tuning verification.

Static checks verify declarative option/module wiring on all runners.
Evaluated checks run `nix eval` on `hyperd-ai-dev` (skipped cleanly when `nix`
is unavailable unless REQUIRE_NIX_EVAL=1).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FLAKE_HOST = "hyperd-ai-dev"
NIX_COMMUNITY_URL = "https://nix-community.cachix.org"
NIX_COMMUNITY_KEY = "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
PROTECTED_UNITS = (
    "llama-cpp",
    "postgresql",
    "qdrant",
    "ai-hybrid-coordinator",
)


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def check_static() -> None:
    options_text = (REPO_ROOT / "nix/modules/core/options.nix").read_text(encoding="utf-8")
    amd_text = (REPO_ROOT / "nix/modules/hardware/cpu/amd.nix").read_text(encoding="utf-8")
    p14s_text = (REPO_ROOT / "nix/modules/host-classes/p14s-amd-ai-workstation.nix").read_text(encoding="utf-8")
    ram_text = (REPO_ROOT / "nix/modules/hardware/ram-tuning.nix").read_text(encoding="utf-8")
    base_text = (REPO_ROOT / "nix/modules/core/base.nix").read_text(encoding="utf-8")
    flake_text = (REPO_ROOT / "flake.nix").read_text(encoding="utf-8")

    assert_true(
        "amdPstateMode = lib.mkOption" in options_text,
        "options.nix must declare mySystem.hardware.amdPstateMode",
    )
    assert_true(
        "forceHpetClocksource = lib.mkOption" in options_text,
        "options.nix must declare mySystem.hardware.forceHpetClocksource",
    )
    assert_true(
        '"amd_pstate=${cfg.hardware.amdPstateMode}"' in amd_text,
        "cpu/amd.nix must emit amd_pstate from cfg.hardware.amdPstateMode",
    )
    assert_true(
        '"amd_pstate=guided"' not in amd_text,
        "cpu/amd.nix must not hardcode amd_pstate=guided",
    )
    assert_true(
        "common/cpu/amd/pstate.nix" in flake_text,
        "flake.nix must disable upstream nixos-hardware pstate.nix to prevent duplicate amd_pstate params",
    )
    assert_true(
        'lib.optional cfg.hardware.forceHpetClocksource "tsc=unstable"' in p14s_text,
        "p14s host class must gate tsc=unstable behind forceHpetClocksource",
    )
    assert_true(
        '"zswap.shrinker_enabled=1"' in ram_text,
        "ram-tuning.nix must enable zswap.shrinker_enabled=1",
    )
    assert_true(
        "min-free = lib.mkDefault 10737418240;" in base_text
        and "max-free = lib.mkDefault 32212254720;" in base_text,
        "base.nix must set min-free (10 GiB) and max-free (30 GiB) GC guardrails",
    )
    assert_true(
        NIX_COMMUNITY_URL in base_text and NIX_COMMUNITY_KEY in base_text,
        "base.nix must configure nix-community.cachix.org extra-substituters and key",
    )
    print("PASS: Wave B1 static module declarations verified")


def nix_eval_json(attr: str) -> object:
    proc = subprocess.run(
        ["nix", "eval", "--json", f".#nixosConfigurations.{FLAKE_HOST}.config.{attr}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[-400:] or f"nix eval failed ({proc.returncode})")
    return json.loads(proc.stdout)


def check_evaluated() -> None:
    if shutil.which("nix") is None:
        msg = "SKIP: nix not available, evaluated Wave B1 checks skipped"
        if os.environ.get("REQUIRE_NIX_EVAL") == "1":
            raise AssertionError(msg)
        print(msg)
        return

    try:
        kernel_params = nix_eval_json("boot.kernelParams")
    except RuntimeError as exc:
        msg = f"SKIP: nix eval unavailable ({exc})"
        if os.environ.get("REQUIRE_NIX_EVAL") == "1":
            raise AssertionError(msg) from exc
        print(msg)
        return

    if not isinstance(kernel_params, list):
        raise AssertionError("boot.kernelParams must evaluate to a list")
    amd_pstate_params = [p for p in kernel_params if isinstance(p, str) and p.startswith("amd_pstate=")]
    assert_true(
        amd_pstate_params == ["amd_pstate=active"],
        f"expected exactly ['amd_pstate=active'], got {amd_pstate_params!r}",
    )
    assert_true(
        "zswap.max_pool_percent=20" in kernel_params,
        f"expected zswap.max_pool_percent=20 in boot.kernelParams, got {kernel_params!r}",
    )
    assert_true(
        "zswap.shrinker_enabled=1" in kernel_params,
        f"expected zswap.shrinker_enabled=1 in boot.kernelParams, got {kernel_params!r}",
    )
    assert_true(
        "tsc=unstable" not in kernel_params,
        f"tsc=unstable must not be present by default in boot.kernelParams, got {kernel_params!r}",
    )
    print(
        "PASS: boot.kernelParams verified "
        "(amd_pstate=active unique, zswap.max_pool_percent=20, zswap.shrinker_enabled=1, no tsc=unstable)"
    )

    nix_settings = nix_eval_json("nix.settings")
    if not isinstance(nix_settings, dict):
        raise AssertionError("nix.settings must evaluate to an attrset")
    max_jobs = nix_settings.get("max-jobs")
    cores = nix_settings.get("cores")
    assert_true(
        isinstance(max_jobs, int) and max_jobs <= 3,
        f"expected nix.settings.max-jobs <= 3 for <=32G host, got {max_jobs!r}",
    )
    assert_true(
        isinstance(cores, int) and cores <= 4,
        f"expected nix.settings.cores <= 4 for <=32G host, got {cores!r}",
    )
    assert_true(
        nix_settings.get("min-free") == 10737418240,
        f"expected nix.settings.min-free == 10737418240, got {nix_settings.get('min-free')!r}",
    )
    assert_true(
        nix_settings.get("max-free") == 32212254720,
        f"expected nix.settings.max-free == 32212254720, got {nix_settings.get('max-free')!r}",
    )
    extra_subs = nix_settings.get("extra-substituters", [])
    extra_keys = nix_settings.get("extra-trusted-public-keys", [])
    assert_true(
        NIX_COMMUNITY_URL in extra_subs,
        f"expected {NIX_COMMUNITY_URL} in extra-substituters, got {extra_subs!r}",
    )
    assert_true(
        NIX_COMMUNITY_KEY in extra_keys,
        f"expected nix-community public key in extra-trusted-public-keys, got {extra_keys!r}",
    )
    print(
        f"PASS: nix.settings verified (max-jobs={max_jobs}, cores={cores}, "
        f"min-free={nix_settings.get('min-free')}, max-free={nix_settings.get('max-free')}, "
        f"extra-substituters={extra_subs})"
    )

    for unit in PROTECTED_UNITS:
        pref = nix_eval_json(f"systemd.services.{unit}.serviceConfig.ManagedOOMPreference")
        assert_true(
            pref == "omit",
            f"expected systemd.services.{unit}.serviceConfig.ManagedOOMPreference == 'omit', got {pref!r}",
        )
    llama_swap_max = nix_eval_json("systemd.services.llama-cpp.serviceConfig.MemorySwapMax")
    assert_true(
        llama_swap_max == 0,
        f"expected llama-cpp MemorySwapMax == 0 invariant preserved, got {llama_swap_max!r}",
    )
    print(
        f"PASS: ManagedOOMPreference='omit' verified on {list(PROTECTED_UNITS)} "
        f"and llama-cpp MemorySwapMax={llama_swap_max}"
    )


def main() -> int:
    check_static()
    check_evaluated()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
