#!/usr/bin/env python3
"""Check the Wave-6b halt and lease model and loopback NATS module."""

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "specs/tla/AQHaltAndLease"


class Wave6bTests(unittest.TestCase):
    def test_model_invariants(self):
        spec = MODEL.with_suffix(".tla").read_text(encoding="utf-8")
        for definition in (
            "Init", "MintLease", "RevokeEpoch", "TriggerHalt", "ClearHalt",
            "Next", "TypeInvariant",
        ):
            self.assertRegex(spec, rf"(?m)^{definition}\s*==")
        for expression in (
            r"halted \in BOOLEAN",
            r"epoch \in 0..MaxEpoch",
            r"leases \subseteq LeaseIds",
            "HaltSafetyInvariant == halted => leases = {}",
        ):
            self.assertIn(expression, spec)

    def test_model_configuration(self):
        cfg = MODEL.with_suffix(".cfg").read_text(encoding="utf-8")
        for directive in (
            "INIT Init",
            "NEXT Next",
            "INVARIANT TypeInvariant",
            "INVARIANT HaltSafetyInvariant",
            "CONSTANT MaxEpoch = 3",
            "CONSTANT LeaseIds = {l1, l2}",
        ):
            self.assertIn(directive, cfg.splitlines())

    def test_nats_module(self):
        module = ROOT / "nix/modules/services/nats.nix"
        parser = shutil.which("nix-instantiate")
        if parser:
            subprocess.run(
                [parser, "--parse", str(module)],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        source = module.read_text(encoding="utf-8")
        for setting in (
            'default = "127.0.0.1";',
            "DynamicUser = true;",
            "NoNewPrivileges = true;",
            'ProtectSystem = "strict";',
            'ProtectHome = "read-only";',
            "PrivateTmp = true;",
            'IPAddressDeny = "any";',
            'IPAddressAllow = "localhost";',
            'StateDirectory = "ai-nats";',
        ):
            self.assertIn(setting, source)


if __name__ == "__main__":
    unittest.main()
