"""Identical solo format through real MCP tools: World + 400 tribes.

Drives the packaged server over stdio with the real pinned-engine worker.
Pins the online solo defaults: full World board, 400 neutral tribes,
0 nations, and the scenario label.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent


def _server_params() -> StdioServerParameters:
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep) if p)
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "openfrontbench"],
        env=env,
    )


@asynccontextmanager
async def _client():
    async with stdio_client(_server_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await asyncio.wait_for(session.initialize(), 15)
            yield session


async def _call(session: ClientSession, name: str, args: dict) -> tuple[bool, str]:
    result = await asyncio.wait_for(session.call_tool(name, args), 120)
    text = "\n".join(c.text for c in result.content if isinstance(c, TextContent))
    return bool(result.isError), text


def test_solo_default_matches_online_format() -> None:
    async def scenario() -> None:
        async with _client() as session:
            is_err, text = await _call(
                session,
                "start_solo_game",
                {"map": "world", "tribes": 400, "nations": 0},
            )
            assert is_err is False, text
            started = json.loads(text)
            assert started["scenario"] == "world-solo-tribes"
            assert started["tribes"] == 400
            assert started["nations"] == []
            assert started["human"]["tiles"] > 0
            home_tiles = started["human"]["tiles"]

            is_err, text = await _call(
                session, "order_attack", {"target": "expand", "percent": 20}
            )
            assert is_err is False, text
            is_err, text = await _call(session, "end_decision", {"decision": 1})
            assert is_err is False, text
            is_err, text = await _call(session, "get_overview", {})
            assert is_err is False, text
            overview = json.loads(text)
            assert overview["tribes"] == 400
            assert overview["human"]["tiles"] > home_tiles

            is_err, _ = await _call(session, "close_game", {})
            assert is_err is False

    asyncio.run(scenario())


def test_solo_rejects_bad_tribes_and_survives() -> None:
    async def scenario() -> None:
        async with _client() as session:
            for bad in (
                {"tribes": -1},
                {"tribes": 501},
                {"tribes": "many"},
                {"nations": 101},
            ):
                is_err, _ = await _call(session, "start_solo_game", bad)
                assert is_err is True, bad
            is_err, text = await _call(session, "start_solo_game", {"tribes": 10})
            assert is_err is False, text
            assert json.loads(text)["tribes"] == 10

    asyncio.run(scenario())


def test_europe_ffa_is_the_default_solo() -> None:
    async def scenario() -> None:
        async with _client() as session:
            is_err, text = await _call(session, "start_solo_game", {})
            assert is_err is False, text
            started = json.loads(text)
            assert started["scenario"] == "europe-solo-tribes"
            assert started["tribes"] == 400
            assert len(started["nations"]) == 52
            assert started["human"]["tiles"] > 0
            home_tiles = started["human"]["tiles"]

            is_err, text = await _call(
                session, "order_attack", {"target": "expand", "percent": 20}
            )
            assert is_err is False, text
            is_err, text = await _call(session, "end_decision", {"decision": 1})
            assert is_err is False, text
            is_err, text = await _call(session, "get_overview", {})
            assert is_err is False, text
            overview = json.loads(text)
            assert overview["human"]["tiles"] > home_tiles

            is_err, _ = await _call(session, "close_game", {})
            assert is_err is False

    asyncio.run(scenario())


def test_grid_tool_is_a_read_only_projection() -> None:
    """get_grid returns the downsampled ownership map without ticking."""

    async def scenario() -> None:
        async with _client() as session:
            is_err, _ = await _call(session, "start_smoke_game", {})
            assert is_err is False
            is_err, text = await _call(session, "get_grid", {"step": 12})
            assert is_err is False
            grid = json.loads(text)
            assert grid["cols"] > 0 and grid["rows"] > 0
            assert grid["step"] == 12
            assert "human" in grid["legend"].values()

    asyncio.run(scenario())


def test_scratchpad_notes_roundtrip() -> None:
    """add_note/get_notes keep the player's plan server-side."""

    async def scenario() -> None:
        async with _client() as session:
            is_err, _ = await _call(session, "start_smoke_game", {})
            assert is_err is False
            is_err, text = await _call(
                session, "add_note", {"text": "plan: expand north, ally nation-2"}
            )
            assert is_err is False
            assert json.loads(text)["notes"] == 1
            is_err, text = await _call(session, "get_notes", {})
            assert is_err is False
            notes = json.loads(text)["notes"]
            assert notes[0]["text"] == "plan: expand north, ally nation-2"
            assert notes[0]["tick"] >= 0

    asyncio.run(scenario())


def test_map_image_tool_returns_png() -> None:
    """get_map_image returns real image content a vision model can see."""

    async def scenario() -> None:
        async with _client() as session:
            is_err, _ = await _call(session, "start_smoke_game", {})
            assert is_err is False
            result = await asyncio.wait_for(
                session.call_tool("get_map_image", {"step": 12}), 120
            )
            assert not result.isError
            image = result.content[0]
            assert image.type == "image"
            assert image.mimeType == "image/png"

    asyncio.run(scenario())


def test_tick_cap_stops_advancing(monkeypatch) -> None:
    """OPENFRONT_MAX_TICKS ends the game from the tool's point of view."""
    monkeypatch.setenv("OPENFRONT_MAX_TICKS", "60")

    async def scenario() -> None:
        async with _client() as session:
            is_err, _ = await _call(session, "start_smoke_game", {})
            assert is_err is False
            is_err, _ = await _call(session, "end_decision", {})
            assert is_err is False
            is_err, text = await _call(session, "end_decision", {})
            assert is_err is False
            assert json.loads(text)["tick_cap_reached"] is True
            is_err, text = await _call(session, "end_decision", {})
            assert is_err is True
            assert "tick cap" in text

    asyncio.run(scenario())


def test_idle_decision_cap(monkeypatch) -> None:
    """OPENFRONT_MAX_IDLE_DECISIONS stops a player that only advances."""
    monkeypatch.setenv("OPENFRONT_MAX_IDLE_DECISIONS", "2")

    async def scenario() -> None:
        async with _client() as session:
            is_err, _ = await _call(session, "start_smoke_game", {})
            assert is_err is False
            for _ in range(2):
                is_err, _ = await _call(session, "end_decision", {})
                assert is_err is False
            is_err, text = await _call(session, "end_decision", {})
            assert is_err is True
            assert "no orders" in text

    asyncio.run(scenario())


def test_guide_mode_confirms_before_orders() -> None:
    """Guide mode returns consequences first; confirm/discard decide."""

    async def scenario() -> None:
        async with _client() as session:
            is_err, _ = await _call(session, "start_smoke_game", {})
            assert is_err is False
            is_err, text = await _call(session, "set_guide_mode", {"enabled": True})
            assert is_err is False
            assert json.loads(text)["guide_mode"] is True
            is_err, text = await _call(
                session, "order_attack", {"target": "expand", "percent": 20}
            )
            assert is_err is False
            gate = json.loads(text)
            assert gate["status"] == "confirmation-required"
            assert gate["consequences"]
            is_err, text = await _call(session, "get_pending_order", {})
            assert json.loads(text)["pending"]["method"] == "order_attack"
            is_err, _ = await _call(session, "confirm_order", {"reason": ""})
            assert is_err is True  # a reason is required
            is_err, text = await _call(
                session,
                "confirm_order",
                {"reason": "reserve is acceptable for this target"},
            )
            assert is_err is False
            reply = json.loads(text)
            if reply.get("status") == "re-confirm":
                is_err, text = await _call(
                    session,
                    "confirm_order",
                    {"reason": "yes, the reserve is acceptable"},
                )
                assert is_err is False
                reply = json.loads(text)
            assert reply["confirmed"] is True
            is_err, _ = await _call(
                session, "order_attack", {"target": "expand", "percent": 20}
            )
            is_err, text = await _call(session, "discard_order", {})
            assert json.loads(text)["discarded"] is True

    asyncio.run(scenario())
