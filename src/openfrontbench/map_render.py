"""Render the ownership grid as a PNG the vision-capable player can see.

The grid comes from ``EngineWorker.grid``: RLE cells plus a legend mapping
each character to a class (``water``/``land``/``human``/``tribe``) or a
player id. Colors are deterministic, so the same nation keeps its color
across images in a run.
"""

from __future__ import annotations

import zlib

from openfrontbench.png import encode_png


def decode_rle(cells: str) -> list[str]:
    """Expand ``<char><count?>`` runs into one character per cell."""
    out: list[str] = []
    index = 0
    while index < len(cells):
        char = cells[index]
        index += 1
        start = index
        while index < len(cells) and cells[index].isdigit():
            index += 1
        count = int(cells[start:index]) if index > start else 1
        out.extend([char] * count)
    return out


def _hsl_to_rgb(
    hue: float, sat: float = 0.70, light: float = 0.55
) -> tuple[int, int, int]:
    def channel(t: float) -> float:
        t = t % 1.0
        q = light * (1 + sat) if light < 0.5 else light + sat - light * sat
        p = 2 * light - q
        if t < 1 / 6:
            value = p + (q - p) * 6 * t
        elif t < 1 / 2:
            value = q
        elif t < 2 / 3:
            value = p + (q - p) * (2 / 3 - t) * 6
        else:
            value = p
        return value * 255

    return (
        int(channel(hue + 1 / 3)),
        int(channel(hue)),
        int(channel(hue - 1 / 3)),
    )


def color_for(entry: str) -> tuple[int, int, int]:
    if entry == "water":
        return (10, 16, 30)
    if entry == "land":
        return (45, 55, 72)
    if entry == "human":
        return (34, 197, 94)
    if entry == "tribe":
        return (185, 28, 28)
    hue = (zlib.crc32(entry.encode()) % 360) / 360.0
    return _hsl_to_rgb(hue)


def render_grid_png(grid: dict, scale: int = 2) -> bytes:
    """Render a grid reply as an RGB PNG, ``scale`` pixels per grid cell."""
    cols = int(grid["cols"])
    rows = int(grid["rows"])
    legend = grid.get("legend") or {}
    cells = decode_rle(str(grid["cells"]))
    width = cols * scale
    height = rows * scale
    buffer = bytearray(width * height * 3)
    for row in range(rows):
        for col in range(cols):
            index = row * cols + col
            entry = legend.get(cells[index], "land") if index < len(cells) else "land"
            red, green, blue = color_for(entry)
            for dy in range(scale):
                start = ((row * scale + dy) * width + col * scale) * 3
                for dx in range(scale):
                    offset = start + dx * 3
                    buffer[offset : offset + 3] = bytes((red, green, blue))
    return encode_png(width, height, bytes(buffer))
