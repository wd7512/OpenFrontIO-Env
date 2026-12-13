"""Composed-agent dispatcher unit tests: mode selection, body choice and
order rules — pure python, no engine boot. The heavy paired gates live in
analysis/sweep_composed.py (analyzer-level, engine-per-episode).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "analysis"))

from agent import ComposedAgent, Order  # noqa: E402

TRIBE_ID = "tribe-3"


def _obs(
    tick: int = 1000,
    tribes: list[dict] | None = None,
    others: list[dict] | None = None,
    troops: float = 50000.0,
    cap: float = 100000.0,
) -> dict:
    return {
        "tick": tick,
        "me": {"alive": True, "troops": troops, "maxTroops": cap},
        "tribes": tribes if tribes is not None else [],
        "others": others if others is not None else [],
    }


def _tribe(
    troops: float = 1000.0,
    borders: bool = True,
    enclosed: bool = False,
) -> dict:
    return {
        "id": TRIBE_ID,
        "troops": troops,
        "tiles": 500.0,
        "alive": True,
        "bordersMe": borders,
        "enclosed": enclosed,
        "incomingTroops": 0,
    }


def test_tribeless_world_races_with_p1max() -> None:
    """No tribes, no rival: expand mode, race body, zero orders."""
    agent = ComposedAgent()
    body, orders = agent.decide(_obs(), "ih")
    assert body == "p1max"
    assert orders == []
    assert agent.log[-1].mode == "expand"


def test_tribal_world_never_races() -> None:
    """Any alive tribe (even uncontacted) holds the farm body from the
    start: racing parks the pool under its own cap and every late switch
    stalls — measured seed A/N=400 (~150-tick no-send window)."""
    agent = ComposedAgent()
    body, orders = agent.decide(_obs(tribes=[_tribe(borders=False)]), "ih")
    assert body == "ih"
    assert orders == []
    assert agent.log[-1].mode == "expand"


def test_farm_orders_follow_phase2_rules() -> None:
    """Bordering tribes: 4x tranche clamped to budget, 2x floor intact, and
    an enclosed tribe gets the token poke first."""
    agent = ComposedAgent()
    _body, orders = agent.decide(
        _obs(
            troops=25000.0,
            cap=50000.0,
            tribes=[
                _tribe(troops=100.0, enclosed=True),  # poke: 2% of 25000
                _tribe(troops=3000.0),  # tranche: min(4x=12000, budget)
            ],
        ),
        "ih",
    )
    # budget = 25000 - 0.35*50000 = 7500; poke eats 500 -> 7000 left, and
    # min(4x=12000, 7000) = 7000 still clears the 2x floor (6000).
    assert orders == [Order(TRIBE_ID, 500.0), Order(TRIBE_ID, 7000.0)]
    assert agent.annex_pokes == 1


def test_farm_budget_floor_skips_fronts() -> None:
    """Below the 2x floor a front is skipped, not half-attacked."""
    agent = ComposedAgent()
    _body, orders = agent.decide(
        _obs(troops=100.0, cap=1_000_000.0, tribes=[_tribe(troops=9000.0)]), "ih"
    )
    # budget = min(100 - 0.35*1e6, 100) -> negative; send clamped below 2x.
    assert orders == []


def test_fight_raid_targets_strongest_rival() -> None:
    """A bordering rival: phase-3 candidate raid (15% of troops), farm
    body, farm trigger suppressed."""
    agent = ComposedAgent()
    _body, orders = agent.decide(
        _obs(
            others=[
                {"alive": True, "troops": 2000.0, "bordersMe": True},
                {"alive": True, "troops": 9000.0, "bordersMe": True},
            ]
        ),
        "ih",
    )
    assert orders == [Order("nation-3", 50_000.0 * 0.15)]
    assert agent.log[-1].mode == "fight"


def test_dead_agent_leaves_body_untouched() -> None:
    """A dead nation cannot decide: the body request is a no-op."""
    agent = ComposedAgent()
    obs = _obs()
    obs["me"] = {**obs["me"], "alive": False}
    body, orders = agent.decide(obs, "p1max")
    assert body == "p1max"
    assert orders == []
