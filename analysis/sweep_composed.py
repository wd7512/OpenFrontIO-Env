"""The composed agent benchmark: nested arenas on the nation slot.

The agent (`agent.py`) runs as an external nation
(``nation_behaviors=["external"]``) so the benchmark is **paired**: production
Hard is also a nation spawning from the same shared RNG stream, so agent and
benchmark worlds are identical per seed. (The human slot is not comparable:
with ``nations=0`` the tribe stream splits — verified: the first tribes spawn
10000 vs 10082 troops on the same seed — and the human's spawn is fixed while
nations place themselves.)

- **C0 — tribeless race** (seeds ``BOX-C0-A..F``, tribes=0, nations=1): the
  expand mode's race body never loses to the default external body (``ih``)
  per seed and strictly wins on mean, and never loses to production Hard. ``p1max`` was derived on the human slot
  (fixed center spawn); the nation slot spawns from the stream, so C0 is a
  transferred optimum with its own paired confirmation.
- **C1 — tribe field** (seeds ``BOX-TRIBE-A..E`` x N=20/100/400, no rival):
  the composed agent must equal the committed phase-2 optimum farm-p4
  running standalone on the same engine — bit-identical ticks and orders on
  every (seed, N) — and never lose to production Hard per seed while
  strictly winning every N on mean (ties acceptable: farm-p4 itself ties
  production on unlucky N=400 seeds; that is the committed gate's
  semantics). N=400 adds the committed ``BOX-TR2`` holdout seeds, where the
  committed farm-p4 rows double as an engine-restoration check (the
  restore must reproduce them exactly).

Gate checks are in-process; a failed gate exits non-zero.

Usage:
  uv run python analysis/sweep_composed.py --jobs 6
  uv run python analysis/sweep_composed.py --c1 100 --jobs 6
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sweep_tribes
from agent import BODY_IH, ComposedAgent
from analytical_model import FARM_CADENCE
from openfrontbench.engine import EngineWorker
from sweep_single_entity import MAP_DIR, SPAWN
from sweep_tribes import MAX_TICKS as MAX_TICKS_FARM

logger = logging.getLogger(__name__)

MAX_TICKS_RACE = 300000
# C0 race checkpoints on the observation grid (52-tick cadence), covering
# the p1max opening boundary (260) and its aftermath (520).
RACE_CHECKPOINTS = (260, 520)
C0_SEEDS = [f"BOX-C0-{c}" for c in "ABCDEF"]
C1_TRIBES = (20, 100, 400)
# The committed farm-p4 N=400 holdout seeds (farm 7023/7127 vs production
# 7335/7439) join the C1 grid at their size only: their committed rows are
# the engine-restoration gate.
C1_SPECS = [(f"BOX-TRIBE-{c}", n) for c in "ABCDE" for n in C1_TRIBES] + [
    ("BOX-TR2-A", 400),
    ("BOX-TR2-B", 400),
]


def run_episode(seed: str, policy: str, tribes: int) -> dict[str, Any]:
    """Play one episode to completion (or the tick cap). Never raises:
    errors are reported in the result so one bad episode cannot kill the
    run."""
    arena = "C0" if tribes == 0 else "C1"
    max_ticks = MAX_TICKS_RACE if tribes == 0 else MAX_TICKS_FARM
    try:
        with EngineWorker(map_dir=str(MAP_DIR)) as engine:
            behaviors = ["external" if policy == "composed" else policy]
            engine.start(
                nations=1,
                difficulty="hard",
                map_size="full",
                spawn=list(SPAWN),
                tribes=tribes,
                game_id=seed,
                nation_behaviors=behaviors,
            )
            obs = engine.nation_observe(0)
            me_name = str(obs["me"]["name"])
            agent = ComposedAgent()
            body = BODY_IH
            orders = 0
            switches = 0
            winner = obs["winner"]
            tick = int(obs["tick"])
            tiles_at: dict[int, int] = {}
            while winner is None and tick < max_ticks:
                if policy == "composed" and bool(obs["me"]["alive"]):
                    desired, decisions = agent.decide(obs, body)
                    for order in decisions:
                        engine.nation_order(0, order.target, order.troops)
                        orders += 1
                    if desired != body:
                        engine.nation_body(0, desired)
                        body = desired
                        switches += 1
                state = engine.advance(FARM_CADENCE)
                tick = int(state["tick"])
                if arena == "C0" and tick in RACE_CHECKPOINTS:
                    tiles_at[tick] = int(obs["me"]["tiles"])
                winner = state.get("winner")
                obs = engine.nation_observe(0)
                if not bool(obs["me"]["alive"]):
                    break  # a dead nation cannot win; record the loss
            final = engine.nation_observe(0)
            return {
                "arena": arena,
                "seed": seed,
                "tribes": tribes,
                "policy": policy,
                "winner": winner,
                "agent_won": winner == me_name,
                "ticks": tick,
                "tiles_at": {str(k): v for k, v in tiles_at.items()},
                "final_tiles": int(final["me"]["tiles"]),
                "orders": orders,
                "body_switches": switches,
                "mode_ticks": dict(Counter(entry.mode for entry in agent.log)),
            }
    except Exception as exc:  # noqa: BLE001 — one bad episode must not kill the run
        logger.exception("episode failed: %s/%s/%s", arena, seed, policy)
        return {
            "arena": arena,
            "seed": seed,
            "tribes": tribes,
            "policy": policy,
            "error": str(exc),
        }


def _task(spec: tuple[str, int, str]) -> dict[str, Any]:
    seed, tribes, policy = spec
    if policy == "composed":
        return run_episode(seed, policy, tribes)
    if policy == "farmp4":
        result = sweep_tribes.run_episode(seed, tribes, "farm-p4")
        result["policy"] = "farmp4"
        return result
    return run_episode(seed, policy, tribes)


def _summarize(results: list[dict[str, Any]]) -> list[str]:
    """Return human-readable gate failures (empty = all gates pass)."""
    failures: list[str] = []
    by_key: dict[tuple[str, int, str], dict[str, Any]] = {
        (r["seed"], r["tribes"], r["policy"]): r for r in results if "error" not in r
    }

    # C0: composed never loses to the ih body and production, and wins
    # on mean (ties pass; the race edge is small — the model pins the
    # phase-1 margin at 27 ticks with IH's 0.38 gate).
    c0_seeds = sorted(
        {r["seed"] for r in results if r.get("arena") == "C0" and "error" not in r}
    )
    for seed in c0_seeds:
        composed = by_key.get((seed, 0, "composed"))
        if composed is None:
            failures.append(f"C0 {seed}: missing episode")
            continue
        if not composed["agent_won"]:
            failures.append(f"C0 {seed}: composed did not win")
        for name in ("external", "production"):
            ref = by_key.get((seed, 0, name))
            if ref is None:
                failures.append(f"C0 {seed}/{name}: missing episode")
            elif composed["ticks"] > ref["ticks"]:
                failures.append(
                    f"C0 {seed}: composed {composed['ticks']} > {name} {ref['ticks']}"
                )
    for name in ("external", "production"):
        rows = [
            (
                int(by_key[(s, 0, "composed")]["ticks"]),
                int(by_key[(s, 0, name)]["ticks"]),
            )
            for s in c0_seeds
            if (s, 0, "composed") in by_key and (s, 0, name) in by_key
        ]
        if rows:
            composed_mean = sum(c for c, _ in rows) / len(rows)
            ref_mean = sum(p for _, p in rows) / len(rows)
            print(
                f"C0: composed mean {composed_mean:.0f} vs {name} mean "
                f"{ref_mean:.0f} ({len(rows)} seeds)"
            )
            if composed_mean >= ref_mean:
                failures.append(
                    f"C0 mean: composed {composed_mean:.0f} >= {name} {ref_mean:.0f}"
                )

    # C1: composed equals farm-p4 bit-for-bit and never loses to
    # production, strictly winning each N on mean (ties pass, same as the
    # committed farm-p4 gate).
    pairs = sorted(
        {
            (r["seed"], r["tribes"])
            for r in results
            if r.get("arena") == "C1" and "error" not in r
        }
    )
    for seed, tribes in pairs:
        composed = by_key.get((seed, tribes, "composed"))
        production = by_key.get((seed, tribes, "production"))
        farm = by_key.get((seed, tribes, "farmp4"))
        if composed is None or production is None or farm is None:
            failures.append(f"C1 {seed}/N={tribes}: missing episode")
            continue
        if not composed["agent_won"]:
            failures.append(f"C1 {seed}/N={tribes}: composed did not win")
        if composed["ticks"] > production["ticks"]:
            failures.append(
                f"C1 {seed}/N={tribes}: composed {composed['ticks']} "
                f"> production {production['ticks']}"
            )
        if composed["ticks"] != farm["ticks"]:
            failures.append(
                f"C1 {seed}/N={tribes}: ticks {composed['ticks']} "
                f"!= farm-p4 {farm['ticks']}"
            )
        if composed["orders"] != farm["orders"]:
            failures.append(
                f"C1 {seed}/N={tribes}: orders {composed['orders']} "
                f"!= farm-p4 {farm['orders']}"
            )

    # Means, for the record and the C1 mean gate.
    by_tribes: dict[int, list] = {}
    for seed, tribes in pairs:
        by_tribes.setdefault(tribes, []).append(
            (
                int(by_key[(seed, tribes, "composed")]["ticks"]),
                int(by_key[(seed, tribes, "production")]["ticks"]),
            )
        )
    for tribes, rows in sorted(by_tribes.items()):
        composed_mean = sum(c for c, _ in rows) / len(rows)
        production_mean = sum(p for _, p in rows) / len(rows)
        print(
            f"C1 N={tribes}: composed mean {composed_mean:.0f} vs "
            f"production mean {production_mean:.0f} ({len(rows)} seeds)"
        )
        if composed_mean >= production_mean:
            failures.append(
                f"C1 N={tribes} mean: composed {composed_mean:.0f} "
                f">= production {production_mean:.0f}"
            )
    return failures


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--c0-seeds", default=",".join(C0_SEEDS))
    parser.add_argument(
        "--c1",
        default=",".join(str(n) for n in C1_TRIBES),
        help="comma-separated tribe counts for arena C1 (empty = C0 only)",
    )
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument(
        "--regate",
        action="store_true",
        help="re-check gates on the episodes already in --out (no rerun)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent / "results" / "composed.json",
    )
    args = parser.parse_args(argv)

    c0_seeds = [s for s in args.c0_seeds.split(",") if s]
    c1_tribes = {int(n) for n in args.c1.split(",") if n}

    if args.regate:
        results = json.loads(args.out.read_text())["episodes"]
    else:
        specs: list[tuple[str, int, str]] = []
        for seed in c0_seeds:
            for policy in ("composed", "external", "production"):
                specs.append((seed, 0, policy))
        for seed, tribes in C1_SPECS:
            if tribes not in c1_tribes:
                continue
            for policy in ("composed", "production", "farmp4"):
                specs.append((seed, tribes, policy))

        results: list[dict[str, Any]] = []
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for result in pool.map(_task, specs):
                results.append(result)
                logger.info(result)

        payload = {
            "created": datetime.now(timezone.utc).isoformat(),
            "episodes": results,
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, indent=1))
        print(f"wrote {len(results)} episodes to {args.out}")

    failures = _summarize(results)
    if failures:
        for failure in failures:
            print(f"GATE FAIL: {failure}")
        return 1
    print("all gates pass")
    return 0


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent.parent)
    sys.exit(main())
