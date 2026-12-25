#!/usr/bin/env python3
"""Contract tests for nix/modules/hardware/cachyos-perf.nix (CachyOS Performance Stack Slice 1)."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "nix/modules/hardware/cachyos-perf.nix"
HARDWARE_DEFAULT_PATH = REPO_ROOT / "nix/modules/hardware/default.nix"
OPTIONS_PATH = REPO_ROOT / "nix/modules/core/options.nix"
HYPERD_FACTS_PATH = REPO_ROOT / "nix/hosts/hyperd/facts.nix"
NETWORK_PATH = REPO_ROOT / "nix/modules/hardware/network.nix"
ZRAM_PATH = REPO_ROOT / "nix/modules/hardware/zram.nix"


def _strip_nix_comments(text: str) -> str:
    return "\n".join(line.split("#", 1)[0] for line in text.splitlines())


class TestCachyosPerfModule(unittest.TestCase):
    def setUp(self) -> None:
        self.module_text = MODULE_PATH.read_text(encoding="utf-8")
        self.module_code = _strip_nix_comments(self.module_text)

    def test_module_wired_and_gated(self) -> None:
        hw_default = HARDWARE_DEFAULT_PATH.read_text(encoding="utf-8")
        self.assertIn("./cachyos-perf.nix", hw_default)

        options_text = OPTIONS_PATH.read_text(encoding="utf-8")
        self.assertRegex(
            options_text,
            r"cachyosPerf\s*=\s*\{\s*enable\s*=\s*lib\.mkEnableOption\b",
        )

        facts_text = HYPERD_FACTS_PATH.read_text(encoding="utf-8")
        self.assertIn("cachyosPerf.enable = true;", facts_text)
        self.assertIn("config = lib.mkIf cfg.enable", self.module_code)

    def test_scx_loader_uses_scx_lavd(self) -> None:
        self.assertIn("services.scx-loader", self.module_code)
        self.assertNotRegex(self.module_code, r"\bservices\.scx\s*=")
        self.assertIn("pkgs.scx.rustscheds", self.module_code)
        self.assertRegex(self.module_code, r'default_sched\s*=\s*"scx_lavd";')

    def test_ananicy_cpp_and_cachyos_rules_with_llama_server_protection(self) -> None:
        self.assertIn("services.ananicy", self.module_code)
        self.assertIn("package = pkgs.ananicy-cpp;", self.module_code)
        self.assertIn("rulesProvider = pkgs.ananicy-rules-cachyos;", self.module_code)
        self.assertIn("extraRules =", self.module_code)
        self.assertIn('name = "llama-server";', self.module_code)

    def test_bbr_cake_sysctls_use_mkdefault_and_network_allows_override(self) -> None:
        self.assertIn('"tcp_bbr"', self.module_code)
        self.assertIn('"net.core.default_qdisc" = lib.mkDefault "cake";', self.module_code)
        self.assertIn(
            '"net.ipv4.tcp_congestion_control" = lib.mkDefault "bbr";',
            self.module_code,
        )

        network_code = _strip_nix_comments(NETWORK_PATH.read_text(encoding="utf-8"))
        self.assertIn(
            '"net.core.default_qdisc" = lib.mkOptionDefault "fq";',
            network_code,
        )
        self.assertIn(
            '"net.ipv4.tcp_congestion_control" = lib.mkOptionDefault "bbr";',
            network_code,
        )

    def test_hard_invariant_no_zram_swappiness_or_llama_cgroup_override(self) -> None:
        for forbidden in (
            "zramSwap",
            "vm.swappiness",
            "MemoryLow",
            "MemorySwapMax",
            "llama-cpp",
        ):
            self.assertNotIn(
                forbidden,
                self.module_code,
                f"cachyos-perf.nix must not override {forbidden}",
            )

        zram_code = _strip_nix_comments(ZRAM_PATH.read_text(encoding="utf-8"))
        self.assertIn("memoryPercent = 10;", zram_code)
        self.assertIn('algorithm = "lz4";', zram_code)
        self.assertIsNone(re.search(r"zramSwap\s*=", self.module_code))


if __name__ == "__main__":
    unittest.main()
