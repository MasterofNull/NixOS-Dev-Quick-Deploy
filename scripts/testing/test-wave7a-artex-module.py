#!/usr/bin/env python3
"""Check ARTEX module syntax and defensive service settings."""

from pathlib import Path
import re
import shutil
import subprocess
import unittest


MODULE = Path(__file__).resolve().parents[2] / "nix/modules/services/artex.nix"


class ArtexModuleTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("nix-instantiate"), "nix-instantiate unavailable")
    def test_module_parses(self):
        subprocess.run(
            ["nix-instantiate", "--parse", str(MODULE)],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    def test_defensive_settings(self):
        source = MODULE.read_text(encoding="utf-8")
        for setting in (
            'default = "127.0.0.1";',
            'assertion = !cfg.allowLiveNetworkTargets;',
            'ARTEX_MODE = "defensive_only";',
            'ARTEX_RECIPROCITY = "propose_not_push";',
            'User = "artex";',
            'Group = "artex";',
            'NoNewPrivileges = true;',
            'PrivateTmp = true;',
            'ProtectSystem = "strict";',
            'ProtectHome = "read-only";',
            'IPAddressDeny = "any";',
            'IPAddressAllow = "localhost";',
            'StateDirectory = "ai-artex";',
        ):
            with self.subTest(setting=setting):
                self.assertIn(setting, source)
        self.assertRegex(
            source,
            re.compile(r"allowLiveNetworkTargets = lib\.mkOption \{[^}]*default = false;"),
        )
        self.assertIn("lib.mkIf (cfg.enable && cfg.package != null)", source)


if __name__ == "__main__":
    unittest.main()
