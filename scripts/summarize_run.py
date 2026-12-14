"""Post-game summary: what went well, what did not, and learnings.

Reads a finished run's meta (scenario, model, harness commit, documented
hypothesis), its result, and its rule report, then writes
``runs/<name>/SUMMARY.md`` with:
- the hypothesis the game was meant to test,
- the outcome and key numbers,
- per-rule adherence with evidence,
- concrete next actions derived from the failed rules.

    uv run python scripts/summarize_run.py --run runs/pool-muse-3-1797211946
    uv run python scripts/summarize_run.py --recent 10
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_rules import load_run, report  # noqa: E402

RUNS = Path("runs")

# What to try next when a rule fails.
NEXT_ACTION = {
    "R1": "cap the slider at safe_attack_percent or switch to absolute-troop sizing",
    "R2": "size landings from boat_targets and keep them under 5% of troops",
    "R3": "treat alliances as permanent; only break one when far ahead",
    "R4": "queue one nation front and finish it before the next",
    "R5": "request an alliance with every bordering nation before any nation attack",
    "R6": "build city+port in the first decisions from build_sites",
    "R7": "act on stall_hint: change target, build, or re-plan",
    "R8": "note state+plan every 10 decisions so compaction cannot lose it",
    "R9": "calculate_attack before every player attack and pin the loss floor",
    "R10": "spend gold as soon as next_costs shows an affordable structure",
    "R11": "check strongest_neighbour_troops before committing; ally instead",
}


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def summarize(run_dir: Path) -> str:
    meta = _read(run_dir / "meta.json")
    result = _read(run_dir / "live_result.json")
    summary = result.get("summary") or {}
    final = summary.get("final_human") or {}
    winner = summary.get("winner")
    decisions = len(summary.get("decisions") or [])
    model = meta.get("model") or result.get("model") or "unknown"
    scenario = result.get("scenario") or {
        key: meta.get(key) for key in ("map", "nations", "tribes", "difficulty")
    }
    hypothesis = meta.get("hypothesis") or "(none recorded)"
    harness = meta.get("harness_commit") or "-"

    run = load_run(run_dir)
    rule_report = report(run) if run is not None else None
    rules = rule_report["rules"] if rule_report else []
    passed = [r for r in rules if r["status"] == "PASS"]
    failed = [r for r in rules if r["status"] == "FAIL"]

    peak = (
        max((c.tiles for c in run.checkpoints), default=final.get("tiles", 0))
        if run
        else final.get("tiles", 0)
    )
    outcome = (
        f"WIN ({winner})"
        if winner == "Agent"
        else f"winner: {winner}"
        if winner
        else "no winner"
    )
    lines = [
        f"# {run_dir.name}",
        "",
        f"- **Hypothesis**: {hypothesis}",
        f"- **Model**: {model} · harness `{harness}`",
        f"- **Scenario**: {json.dumps(scenario, sort_keys=True)}",
        f"- **Outcome**: {outcome} · decisions {decisions} · "
        f"final tiles {final.get('tiles', 0)} · peak tiles {peak} · "
        f"final troops {final.get('troops', 0)}",
        "",
        "## What went well",
    ]
    if winner == "Agent":
        lines.append("- Won the game.")
    if peak:
        lines.append(f"- Peak territory {peak} tiles.")
    for row in passed:
        lines.append(f"- {row['rule']} passed: {row['evidence']}")
    if not passed and winner != "Agent":
        lines.append("- Nothing measurable went well.")
    lines += ["", "## What did not go well"]
    if winner and winner != "Agent":
        lines.append(f"- Lost to {winner}.")
    if not winner and final.get("tiles", 0) == 0:
        lines.append("- Eliminated with no territory.")
    for row in failed:
        lines.append(f"- {row['rule']} failed: {row['evidence']}")
    if not failed:
        lines.append("- No rule failures measured.")
    lines += ["", "## Learnings / next actions"]
    seen = set()
    for row in failed:
        action = NEXT_ACTION.get(row["rule"])
        if action and action not in seen:
            seen.add(action)
            lines.append(f"- {row['rule']}: {action}")
    if not failed:
        lines.append("- Keep the current harness; vary the scenario instead.")
    lines.append(
        f"- Probe next: same scenario/spawn with the changed harness, "
        f"hypothesis: {hypothesis}"
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="append", default=[])
    parser.add_argument("--recent", type=int, default=0)
    args = parser.parse_args(argv)
    dirs = [Path(path) for path in args.run]
    if args.recent:
        finished = [
            run
            for run in RUNS.iterdir()
            if run.is_dir() and (run / "live_result.json").is_file()
        ]
        finished.sort(key=lambda p: (p / "live_result.json").stat().st_mtime)
        dirs.extend(finished[-args.recent :])
    for run_dir in dirs:
        text = summarize(run_dir)
        (run_dir / "SUMMARY.md").write_text(text, encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
