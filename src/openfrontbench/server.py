"""Smoke + lifecycle tools over a real FastMCP stdio server.

Plain metadata functions stay importable; a FastMCP server on top registers
them under the same names. The lifecycle tools (start_smoke_game /
start_solo_game / get_overview / end_decision / orders / close_game) talk to
the real pinned engine through a per-lifespan ``GameSession``: one engine
worker per server lifespan, with all requests serialized there. Tools never
accept paths.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from mcp.server.fastmcp import Context, FastMCP, Image
from pydantic import StrictInt

from openfrontbench import pins as _pins
from openfrontbench.observation import compact
from openfrontbench.session import (
    MAX_TOOL_NATIONS,
    MAX_TOOL_TRIBES,
    GameSession,
    SessionError,
)


def _coerce_int(value: object, label: str) -> int | None:
    """Accept an int or an integer string; reject bools/floats/garbage.

    Small models sometimes type ``"69"`` where the schema wants an integer.
    StrictInt alone burns a tool call on that; numeric strings are safe to
    coerce (bools and fractional floats stay rejected).
    """
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = int(value)
        except ValueError:
            raise SessionError(f"{label} must be an integer, got {value!r}") from None
    if isinstance(value, bool) or not isinstance(value, int):
        raise SessionError(f"{label} must be an integer, got {value!r}")
    return value


log = logging.getLogger(__name__)

PIN = f"{_pins.VENDOR_TAG} ({_pins.VENDOR_PIN})"
CORE_SCOPE = "src/core only; client/server untouched"


def get_pin() -> str:
    return f"upstream-openfrontio {PIN}; scope: {CORE_SCOPE}"


TOOLS = {
    "get_pin": get_pin,
}


@asynccontextmanager
async def _lifespan(app: FastMCP[Any]) -> AsyncIterator[GameSession]:
    games = GameSession()
    try:
        yield games
    finally:
        await asyncio.to_thread(games.shutdown)


mcp = FastMCP("openfront-mcp", lifespan=_lifespan)
for _name, _fn in TOOLS.items():
    mcp.add_tool(_fn, name=_name)


def _session_of(ctx: Context) -> GameSession:
    request = ctx.request_context
    if request is None:
        raise SessionError("tool invoked outside a request context")
    return request.lifespan_context


@mcp.tool()
async def start_smoke_game(ctx: Context) -> str:
    """Start the pinned single-human smoke scenario (plains map, no opponents, no victory claims)."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).start))


@mcp.tool()
async def start_1v1_game(
    ctx: Context,
    nations: StrictInt | str = 1,
    difficulty: str = "easy",
    map: str = "britannia",
) -> str:
    """Start a solo match: one human vs nation opponents (1-4 nations, easy/medium/hard/impossible) on britannia (production Compact board) or plains (fast fixture). map is a map name, never a size like "full"."""
    count = _coerce_int(nations, "nations")
    if count is None or not 1 <= count <= MAX_TOOL_NATIONS:
        raise SessionError(
            f"nations must be an integer in [1, {MAX_TOOL_NATIONS}] for a match"
        )
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).start, count, difficulty, map)
    )


@mcp.tool()
async def start_solo_game(
    ctx: Context,
    tribes: StrictInt | str = 400,
    nations: StrictInt | str = 52,
    difficulty: str = "easy",
    map: str = "europe",
    spawn: str = "",
    game_id: str = "",
) -> str:
    """Start the default solo format: one human, 400 neutral tribes, 52 nations on Europe FFA (easy/medium/hard/impossible). map is a map name (europe, world, britannia, plains), never a size like "full" — map size is fixed per map. spawn is an optional "x,y" land tile; game_id is an optional 1-32 char [A-Za-z0-9_-] world seed (same id + spawn replays the same world)."""
    tribe_count = _coerce_int(tribes, "tribes")
    if tribe_count is None or not 0 <= tribe_count <= MAX_TOOL_TRIBES:
        raise SessionError(
            f"tribes must be an integer in [0, {MAX_TOOL_TRIBES}] for a solo game"
        )
    nation_count = _coerce_int(nations, "nations")
    if nation_count is None or not 0 <= nation_count <= MAX_TOOL_NATIONS:
        raise SessionError(
            f"nations must be an integer in [0, {MAX_TOOL_NATIONS}] for a solo game"
        )
    spawn_xy: tuple[int, int] | None = None
    if spawn.strip():
        try:
            x_text, y_text = spawn.split(",")
            spawn_xy = (int(x_text), int(y_text))
        except ValueError as error:
            raise SessionError(
                f'spawn must be "x,y" integer tiles, got {spawn!r}'
            ) from error
    return json.dumps(
        await asyncio.to_thread(
            _session_of(ctx).start,
            nation_count,
            difficulty,
            map,
            tribe_count,
            spawn_xy,
            game_id or None,
        )
    )


@mcp.tool()
async def get_overview(ctx: Context) -> str:
    """Current controlled human state; a pure query that never advances the simulation. Returns the raw projection: every nation with troops/gold/tiles/alive/immune/borders/incoming/relation/betrayals, every tribe, your units, boats, warships, boat targets, attacks, incoming attacks, alliances and requests, plus human troops/max_troops/alive/gold/tiles/neutral_border/build_sites/next_costs."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).overview))


@mcp.tool()
async def get_grid(ctx: Context, step: StrictInt | str = 12) -> str:
    """Read-only ownership grid downsampled by step (>= 4): RLE cells with a legend, so you can see where you, nations, tribes, neutral land and water are. No game mutation."""
    size = _coerce_int(step, "step")
    if size is None:
        raise SessionError("step must be an integer >= 4")
    return json.dumps(await asyncio.to_thread(_session_of(ctx).grid, size))


@mcp.tool()
async def get_map_image(ctx: Context, step: StrictInt | str = 4) -> Image:
    """Render the ownership map as a PNG image: water dark, neutral land grey, you bright green, tribes red, each nation a distinct colour. Use it to see the shape of the world at a glance (step >= 4, smaller step = more detail)."""
    size = _coerce_int(step, "step")
    if size is None or size < 4:
        raise SessionError("step must be an integer >= 4")
    data = await asyncio.to_thread(_session_of(ctx).map_image, size)
    return Image(data=data, format="png")


@mcp.tool()
async def add_note(ctx: Context, text: str) -> str:
    """Append a short note to the session scratchpad. Notes survive context compaction and are read back with get_notes - keep your plan, key numbers and open questions there in long games."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).add_note, text))


@mcp.tool()
async def get_notes(ctx: Context) -> str:
    """Read the scratchpad notes written with add_note (oldest first)."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).notes))


@mcp.tool()
async def end_decision(ctx: Context, decision: StrictInt | str | None = None) -> str:
    """Advance exactly 50 sim ticks for one decision and return a compact human snapshot (troops, gold, tiles, spawn phase, winner). Pass the next expected decision integer when you know it (stale values are rejected); omit it to just advance."""
    expected = _coerce_int(decision, "decision")
    session = _session_of(ctx)
    reply = await asyncio.to_thread(session.end_decision, expected)
    await asyncio.to_thread(_capture_run_artifacts, session, reply)
    return json.dumps(reply)


def _capture_run_artifacts(session: GameSession, reply: dict[str, Any]) -> None:
    """Write live checkpoints/grids for the dashboard when configured.

    ``OPENFRONT_RUN_DIR`` is set by the CLI launcher. Failures are swallowed:
    observing the run must never break the game.
    """
    value = os.environ.get("OPENFRONT_RUN_DIR", "")
    if not value:
        return
    try:
        run_dir = Path(value)
        run_dir.mkdir(parents=True, exist_ok=True)
        human = reply.get("human") or {}
        row = {
            "decision": reply.get("decision"),
            "tick": reply.get("tick"),
            "tiles": human.get("tiles"),
            "troops": human.get("troops"),
            "max": human.get("max_troops"),
            "gold": human.get("gold"),
            "incoming": None,
            "outgoing": None,
            "nations_alive": None,
            "tribes_alive": None,
            "alliances": None,
            "winner": reply.get("winner"),
        }
        with (run_dir / "checkpoints.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
        (run_dir / "status.json").write_text(
            json.dumps(compact(session), indent=1), encoding="utf-8"
        )
        every = int(os.environ.get("OPENFRONT_GRID_EVERY", "20"))
        decision = int(reply.get("decision") or 0)
        if every > 0 and decision % every == 0:
            grid = session.grid(step=int(os.environ.get("OPENFRONT_GRID_STEP", "8")))
            grids = run_dir / "grids"
            grids.mkdir(exist_ok=True)
            (grids / f"grid-{decision:05d}.json").write_text(
                json.dumps(grid), encoding="utf-8"
            )
            keep = sorted(grids.glob("grid-*.json"))[-40:]
            for stale in grids.glob("grid-*.json"):
                if stale not in keep:
                    stale.unlink()
    except Exception as exc:  # observation is best-effort, never fatal
        log.debug("run artifact capture skipped: %s", exc)


@mcp.tool()
async def set_guide_mode(ctx: Context, enabled: bool) -> str:
    """Toggle guide mode. When on, every mutating order first returns a confirmation with its consequences (troops left, defender strength, ally warning, gold cost, nuke target ownership); call confirm_order to execute it or discard_order to drop it."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).set_guide_mode, enabled))


@mcp.tool()
async def get_pending_order(ctx: Context) -> str:
    """The order waiting for confirmation in guide mode, if any."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).pending_order))


@mcp.tool()
async def confirm_order(ctx: Context, reason: str) -> str:
    """Answer yes to the pending guide-mode confirmation, stating a one-line reason for accepting the consequences; executes exactly the proposed order."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).confirm_order, reason))


@mcp.tool()
async def discard_order(ctx: Context) -> str:
    """Answer no to the pending guide-mode confirmation: drop it."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).discard_order))


@mcp.tool()
async def get_tile_info(ctx: Context, x: int, y: int) -> str:
    """Read-only lookup for one tile: terrain (water/land/impassable) and owner label (human, nation-N, tribe-N, terra-nullius). Useful before aiming nukes or posts."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).tile_info, x, y))


@mcp.tool()
async def calculate_attack(
    ctx: Context, target: str, percent: StrictInt | str = 40
) -> str:
    """Deterministic attack estimate for a target (no game mutation): target troops/tiles/density, the troops the slider sends, whether A >= 1.667*D pins the cheapest loss regime, loss per tile and erasure cost. target is "expand", "nation-N" or "tribe-N"."""
    share = _coerce_int(percent, "percent")
    if share is None:
        raise SessionError("percent must be an integer in [1, 100]")
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).calculate_attack, target, share)
    )


@mcp.tool()
async def calculate_defense(ctx: Context) -> str:
    """Deterministic defence numbers for the current incoming attacks (no game mutation): incoming total per attacker, the largest attacker (troops, whether it borders you), the counter slider percent that cancels the incoming and pushes it (incoming + 1.667*attacker), whether that is affordable with a 25% reserve, and the reserve left."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).calculate_defense))


@mcp.tool()
async def order_attack(
    ctx: Context,
    target: str,
    percent: StrictInt | str = 20,
    acknowledge_risk: bool = False,
) -> str:
    """Order the human to expand or attack with a percent of current troops — the same attack slider a human uses (1-100, default 20). Target "expand" (adjacent neutral land), "nation-N" or "tribe-N". Size the percent from get_overview (target troops/tiles, your troops): production combat math is what decides the exchange. Production rules (immunity, shared border) decide whether the order lands; the next snapshot shows the result. When the attack guard is on, a percent above safe_attack_percent is refused unless acknowledge_risk=true."""
    share = _coerce_int(percent, "percent")
    return json.dumps(
        await asyncio.to_thread(
            _session_of(ctx).order_attack, target, share, acknowledge_risk
        )
    )


@mcp.tool()
async def order_attack_troops(
    ctx: Context,
    target: str,
    troops: float,
    acknowledge_risk: bool = False,
) -> str:
    """Attack with an absolute troop count (converted to the production slider internally). Use it when you reason in troops - e.g. "send 1.8x the defender's troops but keep 30% of max" - instead of guessing a percent."""
    return json.dumps(
        await asyncio.to_thread(
            _session_of(ctx).order_attack_troops, target, troops, acknowledge_risk
        )
    )


@mcp.tool()
async def order_cancel_attack(ctx: Context, attack_id: str = "") -> str:
    """Retreat a live outgoing attack by its id (from get_overview attacks). Unknown ids are rejected."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_cancel_attack, attack_id)
    )


@mcp.tool()
async def order_boat_attack(
    ctx: Context,
    x: StrictInt | str,
    y: StrictInt | str,
    percent: StrictInt | str = 20,
) -> str:
    """Launch a boat attack at a landing tile (x, y) from get_overview boat_targets, with a percent of current troops — the same attack slider a human uses (1-100, default 20). Bounds are checked; the engine validates the tile (needs shore and water, same as a human order)."""
    tile_x = _coerce_int(x, "x")
    tile_y = _coerce_int(y, "y")
    share = _coerce_int(percent, "percent")
    return json.dumps(
        await asyncio.to_thread(
            _session_of(ctx).order_boat_attack, tile_x, tile_y, share
        )
    )


@mcp.tool()
async def order_cancel_boat(ctx: Context, unit_id: str = "") -> str:
    """Recall a transport ship by its id (from get_overview boats). Unknown ids are rejected."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_cancel_boat, unit_id)
    )


@mcp.tool()
async def order_build(
    ctx: Context,
    unit: str = "city",
    x: StrictInt | str = 0,
    y: StrictInt | str = 0,
    rocket_direction_up: bool | None = None,
    amount: StrictInt | str | None = None,
) -> str:
    """Order a build-menu unit (city, defense-post, sam-launcher, missile-silo, port, factory, atom-bomb, hydrogen-bomb, mirv, warship) at tile (x, y). rocket_direction_up is the client's rocket toggle (atom-bomb/hydrogen-bomb); amount is the stack amount (1-50) for stackable nukes. The engine validates gold, costs and tiles — acceptance, not landing, is the contract."""
    tile_x = _coerce_int(x, "x")
    tile_y = _coerce_int(y, "y")
    stack = _coerce_int(amount, "amount")
    return json.dumps(
        await asyncio.to_thread(
            _session_of(ctx).order_build,
            unit,
            tile_x,
            tile_y,
            rocket_direction_up,
            stack,
        )
    )


@mcp.tool()
async def order_upgrade_unit(
    ctx: Context, unit_id: str = "", amount: StrictInt | str | None = None
) -> str:
    """Upgrade a human unit by its id (from get_overview units); amount (1-50) upgrades several levels at once, as the client's multi-level button does. Unknown ids are rejected; only some structures are upgradable in production."""
    stack = _coerce_int(amount, "amount")
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_upgrade_unit, unit_id, stack)
    )


@mcp.tool()
async def order_delete_unit(ctx: Context, unit_id: str = "") -> str:
    """Delete a human unit by its id (from get_overview units). Unknown ids are rejected; removal follows a production grace period."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_delete_unit, unit_id)
    )


@mcp.tool()
async def order_alliance_request(ctx: Context, target: str = "") -> str:
    """Request an alliance with a nation or tribe (nation-N / tribe-N). The recipient's AI answers on its own schedule, same as for a human."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_alliance_request, target)
    )


@mcp.tool()
async def order_alliance_reject(ctx: Context, requestor: str = "") -> str:
    """Reject a pending incoming alliance request from a nation or tribe. Only listed incoming requestors are answerable."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_alliance_reject, requestor)
    )


@mcp.tool()
async def order_alliance_extend(ctx: Context, target: str = "") -> str:
    """Extend the alliance with a nation or tribe (nation-N / tribe-N)."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_alliance_extend, target)
    )


@mcp.tool()
async def order_break_alliance(ctx: Context, target: str = "") -> str:
    """Break the alliance with a nation or tribe (nation-N / tribe-N)."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_break_alliance, target)
    )


@mcp.tool()
async def order_embargo(ctx: Context, target: str = "", action: str = "start") -> str:
    """Start or stop an embargo on a nation or tribe (nation-N / tribe-N, action start|stop)."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_embargo, target, action)
    )


@mcp.tool()
async def order_donate_gold(
    ctx: Context, target: str = "", amount: float = 1000
) -> str:
    """Donate gold to a nation or tribe (fractional amounts allowed, as the client's send-resource modal computes them). Only friendly (allied) recipients can receive — strangers are refused, same as for a human."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_donate_gold, target, amount)
    )


@mcp.tool()
async def order_donate_troops(
    ctx: Context, target: str = "", amount: float = 1000
) -> str:
    """Donate troops to a nation or tribe (fractional amounts allowed, as the client's send-resource modal computes them). Only friendly (allied) recipients can receive."""
    return json.dumps(
        await asyncio.to_thread(_session_of(ctx).order_donate_troops, target, amount)
    )


@mcp.tool()
async def order_move_warship(
    ctx: Context,
    unit_ids: list[str] | None = None,
    x: StrictInt | str = 0,
    y: StrictInt | str = 0,
) -> str:
    """Retarget a fleet of warships to patrol tile (x, y); unit_ids is a non-empty list of live human warship ids (the client moves every selected ship in one order). The engine validates the water component, same as a human patrol order."""
    tile_x = _coerce_int(x, "x")
    tile_y = _coerce_int(y, "y")
    return json.dumps(
        await asyncio.to_thread(
            _session_of(ctx).order_move_warship, unit_ids, tile_x, tile_y
        )
    )


@mcp.tool()
async def close_game(ctx: Context) -> str:
    """Close the current game and reap its engine worker."""
    return json.dumps(await asyncio.to_thread(_session_of(ctx).close))


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    log.info(
        "openfront-mcp serving tools: %s",
        sorted(
            list(TOOLS)
            + [
                "start_smoke_game",
                "start_1v1_game",
                "start_solo_game",
                "get_overview",
                "end_decision",
                "order_attack",
                "order_cancel_attack",
                "order_boat_attack",
                "order_cancel_boat",
                "order_build",
                "order_upgrade_unit",
                "order_delete_unit",
                "order_alliance_request",
                "order_alliance_reject",
                "order_alliance_extend",
                "order_break_alliance",
                "order_embargo",
                "order_donate_gold",
                "order_donate_troops",
                "order_move_warship",
                "close_game",
            ]
        ),
    )
    mcp.run(transport="stdio")
