"""Небольшой WMF-файл (подпись: синяя ломаная) для проверки вставки подписи из метафайла.

Запуск: .venv\\Scripts\\python.exe tests\\make_wmf.py <выход.wmf>
"""
from __future__ import annotations

import struct
import sys


def rec(func: int, *params: int) -> bytes:
    """Запись WMF: размер в словах, номер функции, параметры (16-битные)."""
    return struct.pack("<IH", 3 + len(params), func) + b"".join(struct.pack("<h", p) for p in params)


def make_wmf(path: str, w: int = 400, h: int = 150):
    body = b"".join([
        rec(0x020B, 0, 0),                     # SETWINDOWORG (y, x)
        rec(0x020C, h, w),                     # SETWINDOWEXT (y, x)
        rec(0x02FA, 0, 8, 0, 0x8000 >> 8 | 0, 0x0080),   # CREATEPENINDIRECT: style, width(x,y), colorref (00 80 00 00 → тёмно-синий)
        rec(0x012D, 0),                        # SELECTOBJECT 0
        rec(0x0214, 120, 20),                  # MOVETO (y, x)
        rec(0x0213, 30, 120),                  # LINETO
        rec(0x0213, 110, 220),
        rec(0x0213, 40, 380),
        rec(0x0000),                           # EOF
    ])
    words = (18 + len(body)) // 2
    max_rec = max(len(body) // 2, 8)
    header = struct.pack("<HHHIHIH", 1, 9, 0x0300, words, 1, max_rec, 0)
    bbox = (0, 0, w, h)
    inch = 96
    placeable = struct.pack("<IHhhhhHI", 0x9AC6CDD7, 0, *bbox, inch, 0)
    chk = 0
    for (v,) in struct.iter_unpack("<H", placeable[:20]):
        chk ^= v
    placeable += struct.pack("<H", chk)
    open(path, "wb").write(placeable + header + body)


if __name__ == "__main__":
    make_wmf(sys.argv[1] if len(sys.argv) > 1 else "sig.wmf")
