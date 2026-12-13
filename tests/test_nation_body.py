"""Autopilot-body switch tests: external nations can change their expansion
body at runtime through the taped order stream (nation_body), and the
switch is fail-closed and replay-faithful. Fast fixture (Britannia compact)
plus one behavioral A/B pin (p1max expands faster than ih at the same
game tick).
"""

from __future__ import annotations

import pytest

from openfrontbench.engine import (
    BRITANNIA_MAP_DIR,
    EngineError,
    EngineWorker,
)

SWITCH_TICKS = 52 * 4  # well past every body's first decision


def _start_duel(game_id: str, behaviors: list[str]) -> EngineWorker:
    engine = EngineWorker(map_dir=BRITANNIA_MAP_DIR)
    engine.__enter__()
    try:
        engine.start(
            nations=2,
            difficulty="hard",
            map_size="compact",
            spawn=None,
            tribes=0,
            game_id=game_id,
            nation_behaviors=behaviors,
        )
    except BaseException:
        engine.close()
        raise
    return engine


def test_body_switch_validation_fail_closed() -> None:
    """Unknown bodies, production nations, and out-of-range indexes reject
    before anything is queued or taped."""
    engine = _start_duel("body-valid", ["external", "production"])
    try:
        with pytest.raises(EngineError):
            engine.nation_body(0, "aggressive")  # unknown body
        with pytest.raises(EngineError):
            engine.nation_body(1, "p1max")  # production nation
        with pytest.raises(EngineError):
            engine.nation_body(9, "p1max")  # out of range
        record = engine.save_record()
    finally:
        engine.close()
    assert record.get("externalOrders", []) == []


def test_body_switch_is_taped() -> None:
    """The switch rides the externalOrders tape as a reserved 0-troop
    order, so replays reproduce it through the ordinary drain rule."""
    engine = _start_duel("body-tape", ["external", "production"])
    try:
        engine.nation_body(0, "p1max")
        engine.nation_body(0, "ih")
        record = engine.save_record()
    finally:
        engine.close()
    orders = record.get("externalOrders", [])
    assert [(o["targetName"], o["troops"]) for o in orders] == [
        ("body:p1max", 0),
        ("body:ih", 0),
    ]
    for order in orders:
        assert order["nation"] == 0
        # Reserved 8-char alphanumeric sentinels fit the production ID
        # schema and resolve to no player, so replays honor them in the
        # drain rule instead of executing an attack.
        assert order["targetID"] in {"SWITCHP1", "SWITCHIH"}


def test_p1max_body_expands_faster_than_ih() -> None:
    """A/B: same seed, same ticks — the switched body must actually change
    the world. p1max (21-tick opening cadence) must own more tiles than
    the default ih body (52-tick cadence) by the same tick."""
    tiles: dict[str, int] = {}
    for body, game_id in (("p1max", "body-fast"), ("none", "body-slow")):
        engine = _start_duel(game_id, ["external", "production"])
        try:
            if body == "p1max":
                engine.nation_body(0, "p1max")
            engine.advance(SWITCH_TICKS)
            obs = engine.nation_observe(0)
            tiles[body] = int(obs["me"]["tiles"])
        finally:
            engine.close()
    assert tiles["p1max"] > tiles["none"]
