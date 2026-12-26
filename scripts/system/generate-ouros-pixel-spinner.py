#!/usr/bin/env python3
"""Generate 16 deterministic 96x96 pixel-art Ouroboros spinner PNG frames for Ouros boot/shutdown HUD."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "assets/branding/ouros/spinner"
_hex_palette = dict(
    zip(
        "bgmdosealw",
        (
            "0d1012",
            "f6c967",
            "d4a243",
            "9a6d20",
            "422b09",
            "034c3a",
            "34d399",
            "10b981",
            "059669",
            "fff5cb",
        ),
        strict=True,
    )
)
colors: dict[str, bytes] = {k: bytes.fromhex(v + "ff") for k, v in _hex_palette.items()}
colors["."] = bytes(4)

head = [
    "   o    o",
    "   go  ogo",
    "   gmo gmdo",
    "  oggmggmmdo",
    " ogmggggggmdo",
    "ogmmgoeogmmmdoggo",
    "omdmoeeomgggggmgmo",
    "odmdmooommmmdmommo",
    " odmddddddooooowoo",
    "  oddddoo     w",
    "   odmoo",
    "    odmo    ommo",
    "     odmmmmmmdo",
    "      oooooooo",
]


def pixel(x, y, frame):
    radius = math.hypot(x,y)
    if radius > 23.7:
        return "."
    angle = (math.atan2(x, -y) - frame * math.pi / 8) % (2 * math.pi)
    u = round(radius*math.sin(angle))
    v = round(17-radius*math.cos(angle))
    bite = int(frame%8 in (3,4,5))
    if -5 <= u <= 12:
        row = v+8
        if row >= 10:
            row += bite
        if 0 <= row < len(head) and u+5 < len(head[row]):
            mark = head[row][u+5]
            if mark != " ":
                return "g" if mark=="e" and frame%4==0 and row==5 else mark
    if 3 <= u < 10 and abs(v-1) <= (u-3)//3:
        return "m" if v==1 else "o"
    if 10 <= u <= 17 and v>=0:
        thickness = min(4, (u-10)//2)
        if abs(v-1) <= thickness:
            return "o" if abs(v-1)==thickness else "g"
    if 12 <= radius < 21.5 and not (0 <= u < 14 and v<7):
        band = int(radius)-12
        if band in (0,9):
            return "o"
        phase = (int(angle*17)+2*(band//2))%5
        if band==8 and phase<2:
            return "e" if frame%4==0 else "a"
        return "d" if phase==0 or band<3 else "g" if phase==1 else "m"
    if 10 <= radius < 12:
        return "a" if radius>11 else "l"
    return "s" if 9<=radius<10 else "b"


def chunk(tag,data):
    return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))


def generate(frame):
    raw = bytearray()
    for y in range(48):
        row = b"".join(colors[pixel(x-23.5,y-23.5,frame)]*2 for x in range(48))
        raw.extend((b"\0"+row)*2)
    header = struct.pack(">IIBBBBB",96,96,8,6,0,0,0)
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",header)+chunk(b"IDAT",zlib.compress(raw,9))+chunk(b"IEND",b"")


if __name__ == "__main__":
    OUT.mkdir(parents=True,exist_ok=True)
    for frame in range(16):
        (OUT/f"frame-{frame:02}.png").write_bytes(generate(frame))
