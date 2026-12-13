"""The composed agent: one mode-dispatched policy over the solved phases.

A phase is ``<Benchmarks, Optima, Trigger>`` (``framework.md``). This module
is the high-level model those phases were built for: every observation a
trigger predicate selects which optima to run, and each optimum is imported
or ported from the derived sweep modules — nothing is re-derived here.

The agent runs on the **external nation slot**
(``engine.start(nation_behaviors=["external"])``). That is what makes the
benchmark fair: production Hard is also a nation spawning from the same
shared RNG stream, so agent and benchmark worlds are paired per seed (a
human-slot agent faces a different tribe stream — verified: the first
tribes spawn 10000 vs 10082 troops on the same seed).

The engine owns the expansion body (``ExternalExecution``: one cadence,
gate and rhythm). The agent owns the **mode** and pushes it to the engine
via :meth:`openfrontbench.engine.EngineWorker.nation_body` — the switch is
taped like any other injected order, so replays reproduce every phase
transition bit-for-bit.

Modes (one decision = one observation, every ``FARM_CADENCE`` ticks):

- **expand** — trigger: no bordering alive tribe or rival. Body ``p1max``
  (the committed phase-1 optimum: opening ``0.20/0.15/21`` through
  ``OPENING_UNTIL``, then the 1-tick race ``0.36/0.005/1``) only when no
  alive tribe exists anywhere (the pure phase-1 world); see the body note
  in ``decide`` for why any tribal world runs the farm body instead.
- **farm** — trigger: a bordering alive tribe. Body ``ih`` (the rhythm
  farm-p4 was derived on — farming needs the headroom the 0.38 gate leaves)
  plus the farm-p4 overlay (ported from ``sweep_tribes._farm_tick``):
  enclosed tribes get a token ``2%`` poke first (cluster deletion + flip),
  then density-ascending tranches ``min(4x, budget)`` with budget
  ``troops - 0.35*cap - retain``, skipping fronts below ``2x``.
- **fight** — trigger: a bordering alive rival nation. Body ``ih`` plus the
  phase-3 *candidate* (``sweep_duel.py`` raid, empirical 12/12 1v1, not yet
  derived): ``0.15`` of troops at each bordering rival on the farm cadence.
  Generalizing the one-rival probe and co-issuing raids with farm tranches
  in the same tick are phase-3b questions, unverified.

Priority: fight > farm > expand. The body-yield rule is measured, not
assumed: the race body pins the pool at ``0.36*cap``, leaving the farm
budget ``~0.01*cap`` — below the ``2x`` floor, so tranches never fire (the
first composition interaction the framework's Trigger step exists to catch).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from analytical_model import (
    FARM_FORCE_MULT,
    FARM_PARALLEL,
    FARM_RESERVE,
    FARM_RETAIN,
    FARM_SKIP_MULT,
)

logger = logging.getLogger(__name__)

ANNEX_SHARE = 0.02  # token poke on enclosed tribes (cluster deletion + flip)
FIGHT_SHARE = 0.15  # phase-3 candidate raid share (retargeted phase-1 rhythm)

# Body names understood by the engine (externalBehavior.ts nations).
BODY_IH = "ih"
BODY_P1MAX = "p1max"
# The body each mode's optima were derived on.
MODE_BODIES = {"expand": BODY_P1MAX, "farm": BODY_IH, "fight": BODY_IH}

EXPAND = "expand"
FARM = "farm"
FIGHT = "fight"


@dataclass(frozen=True)
class Order:
    """One nation order: target roster label (`tribe-N` / `nation-N`)."""

    target: str
    troops: float


@dataclass
class AgentTick:
    """One decision's mode attribution, desired body and orders."""

    tick: int
    mode: str
    orders: list[Order]
    body: str


def _density(tribe: dict) -> float:
    """Production's bot sort key: troops per tile (attackBots)."""
    return float(tribe["troops"]) / max(1.0, float(tribe["tiles"]))


@dataclass
class ComposedAgent:
    """Mode dispatcher over the solved phases (see module docstring)."""

    annex_pokes: int = 0
    log: list[AgentTick] = field(default_factory=list)

    def decide(self, obs: dict, body: str) -> tuple[str, list[Order]]:
        """Decide one observation: return the desired body and the orders
        this tick should inject.

        ``obs`` is a ``nation_observe`` payload; ``body`` is the body
        currently pushed to the engine (``BODY_IH`` right after start,
        the last value returned otherwise).
        """
        mode = EXPAND
        orders: list[Order] = []
        me = obs["me"]
        if bool(me["alive"]):
            # Nation labels are 1-based over the worker's nation roster; the
            # composed agent owns nation index 0 ("nation-1"), so other
            # index i ("others[i]") is roster index i+1 = "nation-{i+2}".
            # Attacking "nation-1" here would be a self-attack.
            rivals = [
                (f"nation-{i + 2}", other)
                for i, other in enumerate(obs["others"])
                if bool(other["alive"]) and bool(other["bordersMe"])
            ]
            if rivals:
                mode = FIGHT
                # Duel probe: 0.15 of troops at the strongest bordering
                # rival (12/12 1v1). Multi-rival splits are phase-3b.
                troops = float(me["troops"])
                label, rival = max(rivals, key=lambda item: float(item[1]["troops"]))
                if troops * FIGHT_SHARE >= 1:
                    orders.append(Order(label, troops * FIGHT_SHARE))
            else:
                tribes = [
                    t
                    for t in obs["tribes"]
                    if bool(t["alive"]) and bool(t["bordersMe"])
                ]
                if tribes:
                    mode = FARM
                    orders = self._farm(me, obs["others"], tribes, orders)
            desired_body = MODE_BODIES[mode]
            if any(bool(t["alive"]) for t in obs["tribes"]):
                # Composition edge (measured, seed A/N=400): any tribal
                # world runs the farm body from the start. The race body
                # parks the pool below regen (its own trajectory shows cap
                # outrunning the pool by mid-opening), so every late
                # switch — at the opening boundary (tick 260), post-contact
                # — leaves the pool under the 0.38 gate for hundreds of
                # ticks while running attacks peter out (~150-tick stall,
                # no sends at all). The farm rhythm races at ~1.3% off the
                # phase-1 crossing in the tribeless world, so racing in a
                # tribal world is dominated.
                desired_body = BODY_IH
        else:
            desired_body = body  # dead agents leave the engine untouched
        self.log.append(AgentTick(int(obs["tick"]), mode, orders, desired_body))
        return desired_body, orders

    def _farm(
        self, me: dict, others: list, tribes: list[dict], orders: list[Order]
    ) -> list[Order]:
        """Enclosed-first token pokes, then density-ascending tranches.

        Ported from ``sweep_tribes._farm_tick`` exactly, but returning
        ``nation`` orders instead of injecting them, so the caller controls
        the engine. The overlay budgets from start-of-tick troops, exactly
        as the phase-2 harness did; the engine clamps same-tick
        over-commit (the farm order drains before the autopilot send)."""
        troops = float(me["troops"])
        cap = float(me["maxTroops"])
        if troops <= 0:
            return orders
        # Retain floor (troopSendCap): keep 75% of the strongest observed
        # other nation; bot neighbors are exempt, approximated by nations.
        retain = max(
            (
                FARM_RETAIN * float(other["troops"])
                for other in others
                if bool(other["alive"])
            ),
            default=0.0,
        )
        budget = min(troops - FARM_RESERVE * cap, troops - retain)
        fired = 0
        # Edge 2: enclosed tribes first — a token poke triggers cluster
        # deletion plus the <100-tile flip at near-zero cost.
        for tribe in tribes:
            if fired >= FARM_PARALLEL:
                break
            if not bool(tribe["enclosed"]):
                continue
            orders.append(Order(str(tribe["id"]), troops * ANNEX_SHARE))
            self.annex_pokes += 1
            budget -= troops * ANNEX_SHARE
            fired += 1
        # Parity floor: production's attackBots sort (density), then
        # min(4x target, budget), skipping fronts below 2x target.
        for tribe in sorted(tribes, key=_density):
            if fired >= FARM_PARALLEL:
                break
            if bool(tribe["enclosed"]):
                continue  # already poked above
            target_troops = float(tribe["troops"])
            send = min(FARM_FORCE_MULT * target_troops, budget)
            if send < FARM_SKIP_MULT * target_troops or send < 1:
                continue
            orders.append(Order(str(tribe["id"]), send))
            budget -= send
            fired += 1
        return orders
