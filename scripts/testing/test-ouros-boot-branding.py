#!/usr/bin/env python3
"""Unit tests for Ouros verbose boot/shutdown branding and 16-frame pixel-art Ouroboros spinner."""

from __future__ import annotations

import runpy
import struct
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Branding(unittest.TestCase):
    def test_boot(self):
        theme = (ROOT / "nix/modules/core/ouros-branding.nix").read_text()
        mobile = (ROOT / "nix/modules/hardware/mobile.nix").read_text()
        self.assertIn("default = false;", theme.split("plymouth = lib.mkOption")[1].split("};")[0])
        for flag in ('"splash"', '"quiet"', '"systemd.show_status=false"', '"rd.systemd.show_status=false"'):
            self.assertNotIn(flag, theme + mobile)
        for flag in ('"systemd.show_status=true"', '"rd.systemd.show_status=true"'):
            self.assertIn(flag, theme)
        script = theme.split("<<'SCRIPT'")[1].split("\n      SCRIPT")[0]
        for token in ("Plymouth.SetUpdateStatusFunction(log_line)",
                      "Plymouth.SetMessageFunction(log_line)", "Plymouth.GetMode()",
                      "Window.GetWidth() - 124", "spinner.SetPosition(x,16,2)",
                      "Plymouth.SetRefreshFunction(refresh_callback)", "spinner.SetImage(frames["):
            self.assertIn(token, script)

    def test_pixel_loader(self):
        spinner = runpy.run_path(str(ROOT / "scripts/system/ouros-spinner"))
        frames = spinner["pixel_frames"](ROOT / "assets/branding/ouros/spinner")
        self.assertEqual(len(frames), 16)
        for frame in frames:
            self.assertEqual(frame.count("▀"), 128)

    def test_pixel_title_clamps_to_single_line(self):
        import os
        import subprocess
        import sys

        long_title = "X" * 200
        env = {**os.environ, "COLUMNS": "60", "LINES": "24"}
        out = subprocess.check_output(
            [sys.executable, str(ROOT / "scripts/system/ouros-spinner"), "--pixel", "--title", long_title, "--demo", "0.05"],
            env=env,
            text=True,
        )
        self.assertIn("\033[K", out)
        self.assertIn("X" * 41 + "\033[0m\033[K", out)
        self.assertNotIn("X" * 55, out)

    def test_frames(self):
        frames = set()
        for i in range(16):
            path = ROOT / f"assets/branding/ouros/spinner/frame-{i:02}.png"
            data = path.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            chunks = {}
            pos = 8
            while pos < len(data):
                size, tag = struct.unpack_from(">I4s", data, pos)
                end = pos + 8 + size
                self.assertEqual(zlib.crc32(data[pos+4:end]), struct.unpack_from(">I", data, end)[0])
                chunks[tag] = data[pos+8:end]
                pos = end+4
            self.assertEqual(list(chunks), [b"IHDR", b"IDAT", b"IEND"])
            self.assertEqual(chunks[b"IHDR"], struct.pack(">IIBBBBB",96,96,8,6,0,0,0))
            raw = zlib.decompress(chunks[b"IDAT"])
            self.assertEqual(len(raw),96*385)
            self.assertEqual(raw[::385],bytes(96))
            pixels = {raw[j:j+4] for start in range(0,len(raw),385)
                      for j in range(start+1,start+385,4)}
            for color in ("0d1012ff","f6c967ff","34d399ff","10b981ff","00000000"):
                self.assertIn(bytes.fromhex(color), pixels)
            frames.add(raw)
        self.assertEqual(len(frames),16)


if __name__ == "__main__":
    unittest.main()
