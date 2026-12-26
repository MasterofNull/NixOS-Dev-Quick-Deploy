#!/usr/bin/env python3
"""Check the public community contribution contract."""

import re
import shutil
import subprocess
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
HEADINGS = {
    ".github/CONTRIBUTING.md": ("Starter", "Tinkerer", "Systems", "Local validation"),
    "docs/development/CREDITS.md": ("Upstream Gratitude & Sponsor Ledger", "Upstream Reciprocity pledge"),
    "docs/development/COMMUNITY-CHARTER.md": (
        "Sovereign local-first computing",
        "Zero silent telemetry",
        "Glass-box transparency",
        "Collaborative stewardship",
        "Zero-slop evidence standard",
    ),
    "nix/hosts/community/README.md": ("Community hardware profiles", "Submission checklist"),
    ".github/PULL_REQUEST_TEMPLATE/upstream-reciprocity.md": (
        "Issue or CVE link",
        "Minimal reproduction",
        "Upstream PR URL",
        "Local shim retirement trigger",
    ),
}
TEMPLATE = ROOT / "nix/hosts/community/template.nix"


def headings(path):
    return re.findall(r"^#{1,6} (.+)$", path.read_text(), re.MULTILINE)


class CommunityTests(unittest.TestCase):
    def test_files_and_sections(self):
        self.assertTrue(TEMPLATE.is_file())
        for name, required in HEADINGS.items():
            with self.subTest(file=name):
                path = ROOT / name
                self.assertTrue(path.is_file())
                self.assertLessEqual(set(required), set(headings(path)))

    def test_relative_links(self):
        for name in (".github/CONTRIBUTING.md", "docs/development/CREDITS.md", "docs/development/COMMUNITY-CHARTER.md"):
            source = ROOT / name
            for link in re.findall(r"\]\(([^)]+)\)", source.read_text()):
                url = urlsplit(link)
                if url.scheme or url.netloc:
                    continue
                with self.subTest(file=name, link=link):
                    target = source.parent / unquote(url.path) if url.path else source
                    self.assertTrue(target.exists())
                    if url.fragment:
                        anchors = [heading.lower().replace(" ", "-") for heading in headings(target)]
                        self.assertIn(url.fragment, anchors)

    def test_template_parses(self):
        text = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("mySystem", text)
        nix_inst = shutil.which("nix-instantiate")
        if nix_inst:
            subprocess.run(
                [nix_inst, "--parse", str(TEMPLATE)],
                stdout=subprocess.DEVNULL,
                check=True,
            )


if __name__ == "__main__":
    unittest.main()
