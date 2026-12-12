"""Draw the ZIM illustration (sky, cloud, open book) as PNG with the standard library only."""

from __future__ import annotations

import struct
import zlib


def _png(width: int, height: int, rgba: bytearray) -> bytes:
    stride = width * 4
    raw = b"".join(b"\x00" + bytes(rgba[y * stride : (y + 1) * stride]) for y in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _in_round_rect(u: float, v: float, r: float) -> bool:
    cu = min(max(u, r), 1 - r)
    cv = min(max(v, r), 1 - r)
    return (u - cu) ** 2 + (v - cv) ** 2 <= r * r


def _in_quad(u: float, v: float, pts: list[tuple[float, float]]) -> bool:
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        (xi, yi), (xj, yj) = pts[i], pts[j]
        if (yi > v) != (yj > v) and u < (xj - xi) * (v - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


_LEFT = [(0.15, 0.47), (0.485, 0.53), (0.485, 0.86), (0.15, 0.80)]
_RIGHT = [(0.515, 0.53), (0.85, 0.47), (0.85, 0.80), (0.515, 0.86)]
_CLOUD = [(0.36, 0.30, 0.095), (0.50, 0.25, 0.12), (0.64, 0.31, 0.085)]


def _shade(u: float, v: float) -> tuple[float, float, float, float]:
    if not _in_round_rect(u, v, 0.2):
        return (0, 0, 0, 0)
    if _in_quad(u, v, _LEFT) or _in_quad(u, v, _RIGHT):
        return (255, 255, 255, 255)
    in_cloud = any((u - x) ** 2 + (v - y) ** 2 <= r * r for x, y, r in _CLOUD)
    in_cloud = in_cloud or (0.36 <= u <= 0.64 and 0.30 <= v <= 0.395)
    if in_cloud:
        return (250, 252, 255, 255)
    top, bottom = (40, 120, 210), (150, 205, 245)
    return (*(a + (b - a) * v for a, b in zip(top, bottom)), 255)


def illustration(size: int = 48, ss: int = 4) -> bytes:
    rgba = bytearray(size * size * 4)
    n = ss * ss
    for y in range(size):
        for x in range(size):
            acc = [0.0, 0.0, 0.0, 0.0]
            for sy in range(ss):
                for sx in range(ss):
                    r, g, b, a = _shade((x + (sx + 0.5) / ss) / size, (y + (sy + 0.5) / ss) / size)
                    acc[0] += r * a
                    acc[1] += g * a
                    acc[2] += b * a
                    acc[3] += a
            i = (y * size + x) * 4
            alpha = acc[3] / n
            if acc[3]:
                rgba[i : i + 3] = bytes(round(c / acc[3]) for c in acc[:3])
            rgba[i + 3] = round(alpha)
    return _png(size, size, rgba)
