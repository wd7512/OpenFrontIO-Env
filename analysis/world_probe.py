"""Probe a full World/Hard/50-nation/400-tribe game: cost, survival, sizes.

Read-only measurement harness (no policy, no MCP): boots the production engine
through EngineWorker, advances in 50-tick decisions, and prints per-decision
timing plus the human snapshot. Used to size the LLM play loop before building
it. Run from the repo root:

    uv run python analysis/world_probe.py --ticks 500 --game-id WORLDP1
"""

from __future__ import annotations

import argparse
import json
import statistics
import time

from openfrontbench.engine import MAPS, EngineWorker


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--nations", type=int, default=50)
    parser.add_argument("--tribes", type=int, default=400)
    parser.add_argument("--difficulty", default="hard")
    parser.add_argument("--ticks", type=int, default=500)
    parser.add_argument("--game-id", default=None)
    parser.add_argument("--spawn-x", type=int, default=None)
    parser.add_argument("--spawn-y", type=int, default=None)
    args = parser.parse_args()

    spawn = (
        (args.spawn_x, args.spawn_y)
        if args.spawn_x is not None and args.spawn_y is not None
        else None
    )
    t0 = time.monotonic()
    with EngineWorker(map_dir=MAPS["world"]) as engine:
        snap = engine.start(
            nations=args.nations,
            difficulty=args.difficulty,
            map_size="full",
            spawn=spawn,
            tribes=args.tribes,
            game_id=args.game_id,
        )
        boot_s = time.monotonic() - t0
        print(
            json.dumps(
                {
                    "boot_s": round(boot_s, 3),
                    "tick": snap["tick"],
                    "winner": snap.get("winner"),
                    "human": snap["human"],
                    "n_nations": len(snap.get("nations", [])),
                    "n_tribes": len(snap.get("tribe_list", [])),
                    "spawn": snap["human"].get("spawnTile"),
                    "snapshot_bytes": len(json.dumps(snap)),
                }
            )
        )
        times: list[float] = []
        for decision in range(1, args.ticks // 50 + 1):
            t = time.monotonic()
            snap = engine.advance(50)
            dt = time.monotonic() - t
            times.append(dt)
            human = snap["human"]
            print(
                json.dumps(
                    {
                        "decision": decision,
                        "tick": snap["tick"],
                        "s": round(dt, 3),
                        "winner": snap.get("winner"),
                        "tiles": human.get("tiles"),
                        "troops": round(human.get("troops", 0)),
                        "gold": human.get("gold"),
                        "incoming": sum(
                            a.get("troops", 0)
                            for a in snap.get("incoming_attacks", [])
                            if not a.get("retreating")
                        ),
                    }
                )
            )
            if snap.get("winner") or human.get("tiles", 0) == 0:
                print("STOP: game over")
                break
        if times:
            print(
                json.dumps(
                    {
                        "decisions": len(times),
                        "mean_s": round(statistics.mean(times), 4),
                        "max_s": round(max(times), 4),
                        "total_s": round(sum(times), 2),
                    }
                )
            )


if __name__ == "__main__":
    main()
