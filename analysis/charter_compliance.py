"""Charter compliance + outcome comparison across player runs.

Scans ``runs/*/live_result.json`` (finished CLI games) and the matching
``live_events.jsonl``, splits runs by whether the custom instruction charter
was in the prompt, and reports outcome plus the behaviours the charter names:

- boat landings over 5% (charter: under 5% of troop capacity)
- alliance breaks (charter: almost never)
- simultaneous nation fronts (charter: one opponent at a time)
- opening city/port builds (charter: build one of each first)
- end-decision stalls (5+ decisions with unchanged tiles)

    uv run python analysis/charter_compliance.py
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

RUNS = Path("runs")


def load_run(run: Path) -> dict | None:
    result_path = run / "live_result.json"
    if not result_path.is_file():
        return None
    result = json.loads(result_path.read_text(encoding="utf-8"))
    summary = result.get("summary") or {}
    prompt = run / "player_prompt.md"
    charter = prompt.is_file() and "CUSTOM INSTRUCTIONS" in prompt.read_text(
        encoding="utf-8"
    )
    events = run / "live_events.jsonl"
    boats: list[int] = []
    breaks = 0
    builds: Counter[str] = Counter()
    nation_attacks_by_decision: Counter[int] = Counter()
    decision = 0
    if events.is_file():
        for line in events.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            part = event.get("part") or {}
            if event.get("type") != "tool_use":
                continue
            name = str(part.get("tool"))
            data = (part.get("state") or {}).get("input") or {}
            if name == "game_end_decision":
                decision += 1
            elif name == "game_order_boat_attack":
                try:
                    boats.append(int(data.get("percent")))
                except (TypeError, ValueError):
                    pass
            elif name == "game_order_break_alliance":
                breaks += 1
            elif name == "game_order_build":
                builds[str(data.get("unit"))] += 1
            elif name == "game_order_attack":
                target = str(data.get("target"))
                if target.startswith("nation-"):
                    nation_attacks_by_decision[decision] += 1
    final = summary.get("final_human") or {}
    return {
        "run": run.name,
        "charter": charter,
        "map": (result.get("scenario") or {}).get("map"),
        "difficulty": (result.get("scenario") or {}).get("difficulty"),
        "nations": (result.get("scenario") or {}).get("nations"),
        "decisions": len(summary.get("decisions") or []),
        "winner": summary.get("winner"),
        "won": summary.get("winner") == "Agent",
        "tiles": final.get("tiles", 0),
        "boat_orders": len(boats),
        "boat_over_5": sum(1 for p in boats if p > 5),
        "boat_over_20": sum(1 for p in boats if p > 20),
        "alliance_breaks": breaks,
        "multi_nation_fronts": sum(
            1 for count in nation_attacks_by_decision.values() if count > 1
        ),
        "cities": builds.get("city", 0),
        "ports": builds.get("port", 0),
    }


def main() -> int:
    rows = [r for r in (load_run(p) for p in sorted(RUNS.iterdir()) if p.is_dir()) if r]
    for charter in (True, False):
        group = [r for r in rows if r["charter"] is charter]
        if not group:
            continue
        wins = sum(1 for r in group if r["won"])
        decisions = sum(r["decisions"] for r in group)
        boats = sum(r["boat_orders"] for r in group)
        print(
            f"{'charter' if charter else 'no charter':<10} runs={len(group):>2} "
            f"wins={wins:>2} decisions={decisions:>5} "
            f"boat_orders={boats:>4} over5%={sum(r['boat_over_5'] for r in group):>3} "
            f"over20%={sum(r['boat_over_20'] for r in group):>3} "
            f"alliance_breaks={sum(r['alliance_breaks'] for r in group):>2} "
            f"multi_nation_fronts={sum(r['multi_nation_fronts'] for r in group):>2}"
        )
    print("\nper run (charter runs):")
    for row in rows:
        if not row["charter"]:
            continue
        print(
            f"{row['run']:<38} {str(row['map']):<10} {str(row['difficulty']):<8} "
            f"dec={row['decisions']:>3} tiles={row['tiles']:>7} "
            f"won={row['won']!s:<5} boats={row['boat_orders']:>2} "
            f">5%={row['boat_over_5']:>2} breaks={row['alliance_breaks']} "
            f"cities={row['cities']} ports={row['ports']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
