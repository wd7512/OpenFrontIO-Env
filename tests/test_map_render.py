"""Pure rendering of the ownership grid to a PNG."""

import zlib

from openfrontbench.map_render import color_for, decode_rle, render_grid_png
from openfrontbench.png import encode_png


def test_decode_rle_expands_counts() -> None:
    assert decode_rle("H2T.3") == ["H", "H", "T", ".", ".", "."]
    assert decode_rle("a12b") == ["a"] * 12 + ["b"]


def test_png_has_signature_and_ihdr_dimensions() -> None:
    png = encode_png(2, 1, bytes((255, 0, 0, 0, 255, 0)))
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    width = int.from_bytes(png[16:20], "big")
    height = int.from_bytes(png[20:24], "big")
    assert (width, height) == (2, 1)
    assert b"IEND" in png
    # IDAT decompresses to filter byte + pixels per row.
    start = png.index(b"IDAT")
    length = int.from_bytes(png[start - 4 : start], "big")
    raw = zlib.decompress(png[start + 4 : start + 4 + length])
    assert raw == b"\x00\xff\x00\x00\x00\xff\x00"


def test_render_grid_scales_cells() -> None:
    grid = {
        "cols": 2,
        "rows": 2,
        "cells": "HT2H",  # H, T, T, H
        "legend": {"H": "human", "T": "tribe"},
    }
    png = render_grid_png(grid, scale=3)
    width = int.from_bytes(png[16:20], "big")
    height = int.from_bytes(png[20:24], "big")
    assert (width, height) == (6, 6)


def test_colors_are_deterministic_and_distinct() -> None:
    assert color_for("water") == (10, 16, 30)
    assert color_for("human") == (34, 197, 94)
    assert color_for("nation-x") == color_for("nation-x")
    assert color_for("nation-x") != color_for("nation-y")
