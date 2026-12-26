#!/usr/bin/env python3
"""Check the Ouros licensing documents against the approved AGPL text."""

from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LICENSE_HASH = "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"


def main() -> None:
    if sha256((ROOT / "LICENSE").read_bytes()).hexdigest() != LICENSE_HASH:
        raise SystemExit("LICENSE differs from the original AGPL-3.0 text")

    required = {
        "NOTICE": (
            "AGPL-3.0-or-later",
            "LICENSE-MIT-historical",
            "AGPLv3 Section 7(b) Additional Terms — Attribution",
            "Powered by Ouros — https://github.com/MasterofNull/ouros",
            "Text & Data Mining (TDM) and Proprietary AI Training Reservation",
            "Article 4(3)",
            "docs/development/COMMERCIAL-LICENSE.md",
            "docs/development/TRADEMARKS.md",
            "docs/development/CLA.md",
        ),
        "COMMERCIAL-LICENSE": (
            "Ouros",
            "docs/development/COMMERCIAL-LICENSE.md",
            "attribution removal",
            "white-labeling",
            "commercial AI training",
            "solely at the copyright holder's discretion",
            "GitHub Discussions",
        ),
        "docs/development/COMMERCIAL-LICENSE.md": (
            "Commercial buyout",
            "paid Commercial License",
            "solely at the copyright holder's discretion",
            "right to refuse a Commercial",
            "Anthropic (Claude)",
        ),
        "docs/development/TRADEMARKS.md": (
            "Ouroboros",
            "Powered by Ouros",
            "Commercial white-labeling requires written permission",
        ),
        "docs/development/CLA.md": (
            "retain copyright ownership",
            "sublicense your contributions",
            "paid commercial licenses",
            "sublicensable patent license",
        ),
        "ai.txt": ("ClaudeBot", "GPTBot", "CCBot", "Google-Extended", "Disallow: /"),
    }
    for name, phrases in required.items():
        content = (ROOT / name).read_text(encoding="utf-8")
        for phrase in phrases:
            if phrase not in content:
                raise SystemExit(f"{name} missing {phrase!r}")
    print("PASS: AGPL-3.0 checksum and Ouros licensing documents")


if __name__ == "__main__":
    main()
