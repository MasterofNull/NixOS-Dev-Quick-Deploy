#!/usr/bin/env python3
"""Wave A1 local inference MoE + MTP + versioned KV-cache configuration tests.

Verifies:
1. Declarative model-trait options in ``nix/modules/core/options.nix``,
   ``nix/modules/roles/ai-stack.nix``, ``nix/modules/profiles/ai-dev.nix``,
   ``nix/hosts/hyperd/facts.nix``, and PATH SSOT (no un-overlaid ``llama-cpp``
   in ``nix/home/base.nix``).
2. Live ``nix eval`` of ``nixosConfigurations.hyperd-ai-dev`` proving:
   - ``llama-cpp.service`` emits ``--n-gpu-layers 99``, ``--cpu-moe``,
     ``--spec-type draft-mtp``, ``--spec-draft-n-max 2``, ``--spec-draft-n-min 1``,
     versioned ``--slot-save-path /var/lib/llama-cpp/kv-cache/<llamaPkg-basename>``,
     and suppresses ``--cache-reuse`` on ``moe_hybrid_ssm``.
   - ``llama-cpp.service`` creates the versioned KV cache dir in ``ExecStartPre``
     with ``0750`` and keeps ``/var/lib/llama-cpp/kv-cache`` in ``ReadWritePaths``.
   - ``llama-cpp.service``, ``llama-cpp-embed.service``,
     ``llama-cpp-small-resident.service``, and ``environment.systemPackages``
     all resolve to the exact same ``llamaPkg`` derivation and wire
     ``restartTriggers = [ llamaPkg ]``.
   - ``llama-cpp-embed.service`` has ``MemorySwapMax=0``, ``MemoryLow=768M``,
     and ``--n-gpu-layers 0``.
   - ``llama-cpp-small-resident.service`` has ``MemorySwapMax=0``,
     ``MemoryLow=1500M``, ``--threads 4``, ``--flash-attn on``,
     ``--cache-type-k q8_0``, ``--cache-type-v q8_0``, and ``--n-gpu-layers 0``.
   - Future-proof ``extendModules`` matrix for ``moe_attn`` (``--n-cpu-moe N`` +
     ``--spec-draft-model`` + ``--cache-reuse``) and ``dense`` (no MoE flags,
     respects ``cacheReuse`` and ``null``).
3. Evaluated ``llama-server --help`` accepts every emitted CLI flag.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
OPTIONS_NIX = REPO_ROOT / "nix" / "modules" / "core" / "options.nix"
AI_STACK_NIX = REPO_ROOT / "nix" / "modules" / "roles" / "ai-stack.nix"
AI_DEV_NIX = REPO_ROOT / "nix" / "modules" / "profiles" / "ai-dev.nix"
HYPERD_FACTS_NIX = REPO_ROOT / "nix" / "hosts" / "hyperd" / "facts.nix"
HOME_BASE_NIX = REPO_ROOT / "nix" / "home" / "base.nix"


def _nix_eval_hyperd_summary() -> dict[str, Any]:
    expr = r"""
    cfg: let
      s = cfg.config.systemd.services;
      pkgs = cfg.pkgs;
      lib = pkgs.lib;
      llamaPkg = toString pkgs.llama-cpp;
      pkgBase = builtins.baseNameOf llamaPkg;
      sysPkgPaths = map toString cfg.config.environment.systemPackages;
      moeAttnCfg = cfg.extendModules {
        modules = [
          ({lib, ...}: {
            mySystem.aiStack.llamaCpp.modelArchitecture = lib.mkForce "moe_attn";
            mySystem.aiStack.llamaCpp.cpuMoeLayers = lib.mkForce 20;
            mySystem.aiStack.llamaCpp.specDraftModel = lib.mkForce "/var/lib/llama-cpp/models/qwen3.8-mtp-draft.gguf";
            mySystem.aiStack.llamaCpp.cacheReuse = lib.mkForce 256;
          })
        ];
      };
      denseCfg = cfg.extendModules {
        modules = [
          ({lib, ...}: {
            mySystem.aiStack.llamaCpp.modelArchitecture = lib.mkForce "dense";
            mySystem.aiStack.llamaCpp.cpuMoeLayers = lib.mkForce "all";
            mySystem.aiStack.llamaCpp.cacheReuse = lib.mkForce 256;
          })
        ];
      };
      denseNullReuseCfg = cfg.extendModules {
        modules = [
          ({lib, ...}: {
            mySystem.aiStack.llamaCpp.modelArchitecture = lib.mkForce "dense";
            mySystem.aiStack.llamaCpp.cacheReuse = lib.mkForce null;
          })
        ];
      };
    in {
      llamaPkg = llamaPkg;
      pkgBase = pkgBase;
      systemPackagesHasLlamaPkg = builtins.elem llamaPkg sysPkgPaths;
      llamaCpp = {
        execStart = s.llama-cpp.serviceConfig.ExecStart;
        execStartPre = s.llama-cpp.serviceConfig.ExecStartPre;
        readWritePaths = s.llama-cpp.serviceConfig.ReadWritePaths or [];
        restartTriggers = map toString (s.llama-cpp.restartTriggers or []);
        memorySwapMax = s.llama-cpp.serviceConfig.MemorySwapMax;
        memoryLow = s.llama-cpp.serviceConfig.MemoryLow;
      };
      embed = {
        execStart = s.llama-cpp-embed.serviceConfig.ExecStart;
        restartTriggers = map toString (s.llama-cpp-embed.restartTriggers or []);
        memorySwapMax = s.llama-cpp-embed.serviceConfig.MemorySwapMax;
        memoryLow = s.llama-cpp-embed.serviceConfig.MemoryLow;
      };
      smallResident = {
        execStart = s.llama-cpp-small-resident.serviceConfig.ExecStart;
        restartTriggers = map toString (s.llama-cpp-small-resident.restartTriggers or []);
        memorySwapMax = s.llama-cpp-small-resident.serviceConfig.MemorySwapMax;
        memoryLow = s.llama-cpp-small-resident.serviceConfig.MemoryLow;
      };
      variants = {
        moeAttnExecStart = moeAttnCfg.config.systemd.services.llama-cpp.serviceConfig.ExecStart;
        denseExecStart = denseCfg.config.systemd.services.llama-cpp.serviceConfig.ExecStart;
        denseNullReuseExecStart = denseNullReuseCfg.config.systemd.services.llama-cpp.serviceConfig.ExecStart;
      };
    }
    """
    proc = subprocess.run(
        [
            "nix",
            "eval",
            "--json",
            f"git+file://{REPO_ROOT}#nixosConfigurations.hyperd-ai-dev",
            "--apply",
            expr,
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"nix eval failed (rc={proc.returncode}):\n{proc.stderr}")
    return json.loads(proc.stdout)


def _flag_value(tokens: list[str], flag: str) -> str | None:
    for idx, tok in enumerate(tokens):
        if tok == flag and idx + 1 < len(tokens):
            return tokens[idx + 1]
    return None


class TestLlamaMoeMtpConfig(unittest.TestCase):
    def test_declarative_options_and_package_ssot_static(self) -> None:
        options_text = OPTIONS_NIX.read_text(encoding="utf-8")
        for needle in (
            'modelArchitecture = lib.mkOption',
            '["moe_hybrid_ssm" "moe_attn" "dense"]',
            "cpuMoeLayers = lib.mkOption",
            'lib.types.nullOr (lib.types.either (lib.types.enum ["all"]) lib.types.ints.unsigned)',
            "gpuLayers = lib.mkOption",
            "cacheReuse = lib.mkOption",
            "lib.types.nullOr lib.types.ints.unsigned",
            '"draft-mtp"',
            "specDraftNMin = lib.mkOption",
            "specDraftModel = lib.mkOption",
            "kvCacheType = lib.mkOption",
        ):
            self.assertIn(needle, options_text, f"Missing {needle!r} in {OPTIONS_NIX}")

        ai_stack_text = AI_STACK_NIX.read_text(encoding="utf-8")
        for needle in (
            "llamaPkg = pkgs.llama-cpp;",
            "restartTriggers = [llamaPkg];",
            "llamaKvCacheDir =",
            "--cpu-moe",
            "--n-cpu-moe",
            "--spec-draft-n-min",
            "--spec-draft-model",
            'llama.modelArchitecture != "moe_hybrid_ssm"',
            "/var/lib/llama-cpp/kv-cache/** rwk,",
            'MemoryLow = "768M";',
            'MemoryLow = "1500M";',
            "MemorySwapMax = 0;",
        ):
            self.assertIn(needle, ai_stack_text, f"Missing {needle!r} in {AI_STACK_NIX}")

        ai_dev_text = AI_DEV_NIX.read_text(encoding="utf-8")
        for needle in (
            'modelArchitecture = lib.mkDefault',
            '"moe_hybrid_ssm"',
            'cpuMoeLayers = lib.mkDefault "all";',
            "gpuLayers = lib.mkDefault 99;",
            '"draft-mtp"',
            "specDraftNMax = lib.mkDefault 2;",
            "specDraftNMin = lib.mkDefault 1;",
            "gpuLayers = lib.mkDefault 0;",
        ):
            self.assertIn(needle, ai_dev_text, f"Missing {needle!r} in {AI_DEV_NIX}")

        facts_text = HYPERD_FACTS_NIX.read_text(encoding="utf-8")
        self.assertIn('llamaCpp.modelArchitecture = "moe_hybrid_ssm";', facts_text)
        self.assertIn('llamaCpp.cpuMoeLayers = "all";', facts_text)
        self.assertIn("llamaCpp.gpuLayers = 99;", facts_text)
        self.assertIn('llamaCpp.specType = "draft-mtp";', facts_text)
        self.assertIn("llamaCpp.specDraftNMax = 2;", facts_text)
        self.assertIn("llamaCpp.specDraftNMin = 1;", facts_text)
        self.assertIn("gpuLayers = 0;", facts_text)
        self.assertNotIn('"--n-gpu-layers" "12"', facts_text)

        home_base_text = HOME_BASE_NIX.read_text(encoding="utf-8")
        bare_llama_pkg = re.search(r"^\s+llama-cpp\s*$", home_base_text, flags=re.MULTILINE)
        self.assertIsNone(
            bare_llama_pkg,
            "nix/home/base.nix must not install un-overlaid llama-cpp in home.packages (causes PATH drift)",
        )

    def test_nix_eval_hyperd_ai_dev_and_trait_matrix(self) -> None:
        if shutil.which("nix") is None:
            if os.environ.get("CI") == "true":
                self.skipTest("nix CLI unavailable in non-Nix CI job")
            self.fail("nix CLI is required on host to evaluate hyperd-ai-dev")

        data = _nix_eval_hyperd_summary()
        llama_pkg: str = data["llamaPkg"]
        pkg_base: str = data["pkgBase"]
        expected_bin = f"{llama_pkg}/bin/llama-server"
        expected_kv_dir = f"/var/lib/llama-cpp/kv-cache/{pkg_base}"

        # 1. Unified llamaPkg SSOT across daemons + system PATH + restartTriggers
        self.assertTrue(
            data["systemPackagesHasLlamaPkg"],
            f"environment.systemPackages must contain resolved llamaPkg {llama_pkg}",
        )
        for svc_key in ("llamaCpp", "embed", "smallResident"):
            svc = data[svc_key]
            tokens = shlex.split(svc["execStart"])
            self.assertEqual(
                tokens[0],
                expected_bin,
                f"{svc_key} ExecStart binary {tokens[0]!r} != unified {expected_bin!r}",
            )
            self.assertIn(
                llama_pkg,
                svc["restartTriggers"],
                f"{svc_key} restartTriggers missing {llama_pkg}",
            )

        # 2. Main llama-cpp.service flags (MoE + MTP + versioned KV cache, no --cache-reuse)
        main_tokens = shlex.split(data["llamaCpp"]["execStart"])
        self.assertEqual(_flag_value(main_tokens, "--n-gpu-layers"), "99")
        self.assertIn("--cpu-moe", main_tokens)
        self.assertNotIn("--n-cpu-moe", main_tokens)
        self.assertEqual(_flag_value(main_tokens, "--spec-type"), "draft-mtp")
        self.assertEqual(_flag_value(main_tokens, "--spec-draft-n-max"), "2")
        self.assertEqual(_flag_value(main_tokens, "--spec-draft-n-min"), "1")
        self.assertNotIn("--cache-reuse", main_tokens)
        self.assertEqual(_flag_value(main_tokens, "--slot-save-path"), expected_kv_dir)
        self.assertIn("install -d -m 0750", data["llamaCpp"]["execStartPre"])
        self.assertIn(expected_kv_dir, data["llamaCpp"]["execStartPre"])
        self.assertIn("/var/lib/llama-cpp/kv-cache", data["llamaCpp"]["readWritePaths"])
        self.assertEqual(data["llamaCpp"]["memorySwapMax"], 0)

        # 3. Hardened llama-cpp-embed.service
        embed = data["embed"]
        embed_tokens = shlex.split(embed["execStart"])
        self.assertEqual(embed["memorySwapMax"], 0)
        self.assertEqual(embed["memoryLow"], "768M")
        self.assertEqual(_flag_value(embed_tokens, "--n-gpu-layers"), "0")

        # 4. Hardened + upgraded llama-cpp-small-resident.service
        sr = data["smallResident"]
        sr_tokens = shlex.split(sr["execStart"])
        self.assertEqual(sr["memorySwapMax"], 0)
        self.assertEqual(sr["memoryLow"], "1500M")
        self.assertEqual(_flag_value(sr_tokens, "--threads"), "4")
        self.assertEqual(_flag_value(sr_tokens, "--flash-attn"), "on")
        self.assertEqual(_flag_value(sr_tokens, "--cache-type-k"), "q8_0")
        self.assertEqual(_flag_value(sr_tokens, "--cache-type-v"), "q8_0")
        self.assertEqual(_flag_value(sr_tokens, "--n-gpu-layers"), "0")

        # 5. Future-proof modelArchitecture / cpuMoeLayers / specDraftModel / cacheReuse matrix
        moe_attn_tokens = shlex.split(data["variants"]["moeAttnExecStart"])
        self.assertNotIn("--cpu-moe", moe_attn_tokens)
        self.assertEqual(_flag_value(moe_attn_tokens, "--n-cpu-moe"), "20")
        self.assertEqual(
            _flag_value(moe_attn_tokens, "--spec-draft-model"),
            "/var/lib/llama-cpp/models/qwen3.8-mtp-draft.gguf",
        )
        self.assertEqual(_flag_value(moe_attn_tokens, "--cache-reuse"), "256")

        dense_tokens = shlex.split(data["variants"]["denseExecStart"])
        self.assertNotIn("--cpu-moe", dense_tokens)
        self.assertNotIn("--n-cpu-moe", dense_tokens)
        self.assertEqual(_flag_value(dense_tokens, "--cache-reuse"), "256")

        dense_null_tokens = shlex.split(data["variants"]["denseNullReuseExecStart"])
        self.assertNotIn("--cache-reuse", dense_null_tokens)

        # 6. Verify every emitted CLI flag exists in the resolved llama-server --help
        if Path(expected_bin).is_file():
            help_proc = subprocess.run(
                [expected_bin, "--help"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
            help_text = help_proc.stdout + "\n" + help_proc.stderr
            for expected_flag in (
                "--n-gpu-layers",
                "--cpu-moe",
                "--n-cpu-moe",
                "--spec-type",
                "draft-mtp",
                "--spec-draft-n-max",
                "--spec-draft-n-min",
                "--spec-draft-model",
                "--slot-save-path",
                "--cache-reuse",
                "--flash-attn",
                "--cache-type-k",
                "--cache-type-v",
            ):
                self.assertIn(
                    expected_flag,
                    help_text,
                    f"Flag/value {expected_flag!r} missing from {expected_bin} --help",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
