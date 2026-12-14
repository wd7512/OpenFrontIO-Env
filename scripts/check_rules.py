"""Score a finished game against the prose rulebook (memory/rules.md).

Orders and state come from whichever record the run has: the daemon's
``plan.jsonl`` + ``checkpoints.jsonl`` or the CLI player's
``live_events.jsonl``. Each rule ID from the rulebook gets PASS / FAIL / N/A
plus evidence; the report is printed and written to
``runs/<name>/rule_report.json``.

    uv run python scripts/check_rules.py --run runs/cli-world-10-easy-c400
    uv run python scripts/check_rules.py --all
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RUNS = Path("runs")
RULES = Path("memory/rules.md")


@dataclass
class Order:
    decision: int
    op: str
    data: dict[str, Any]
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class Checkpoint:
    decision: int
    tick: int
    tiles: int
    troops: float
    max_troops: float
    gold: float
    winner: str | None = None


@dataclass
class Run:
    name: str
    orders: list[Order] = field(default_factory=list)
    checkpoints: list[Checkpoint] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    winner: str | None = None
    source: str = ""


def _orders_from_plan(path: Path) -> list[Order]:
    orders = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        for op in entry.get("ops", []):
            name = str(op.get("op"))
            orders.append(
                Order(
                    entry["decision"], name, {k: v for k, v in op.items() if k != "op"}
                )
            )
    return orders


def _checkpoints_from_jsonl(path: Path) -> list[Checkpoint]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        rows.append(
            Checkpoint(
                decision=int(r.get("decision") or 0),
                tick=int(r.get("tick") or 0),
                tiles=int(r.get("tiles") or 0),
                troops=float(r.get("troops") or 0),
                max_troops=float(r.get("max") or 0),
                gold=float(r.get("gold") or 0),
                winner=r.get("winner"),
            )
        )
    return rows


def _from_events(path: Path) -> tuple[list[Order], list[Checkpoint]]:
    orders: list[Order] = []
    checkpoints: list[Checkpoint] = []
    decision = 0
    latest_threat = 0.0
    saw_overview = False
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        part = event.get("part") or {}
        if event.get("type") != "tool_use":
            continue
        tool = str(part.get("tool"))
        if not tool.startswith("game_"):
            continue
        state = part.get("state") or {}
        data = state.get("input") or {}
        output = state.get("output")
        op = tool[len("game_") :]
        if op == "end_decision":
            decision += 1
            try:
                payload = json.loads((part.get("state") or {}).get("output") or "{}")
            except ValueError:
                payload = {}
            human = payload.get("human") or {}
            checkpoints.append(
                Checkpoint(
                    decision=decision,
                    tick=int(payload.get("tick") or 0),
                    tiles=int(human.get("tiles") or 0),
                    troops=float(human.get("troops") or 0),
                    max_troops=float(human.get("max_troops") or 0),
                    gold=float(human.get("gold") or 0),
                    winner=payload.get("winner"),
                )
            )
        else:
            if op == "get_overview":
                try:
                    overview = json.loads(output or "{}")
                except ValueError:
                    overview = {}
                human = overview.get("human") or {}
                neighbours = [
                    float(n.get("troops") or 0)
                    for n in overview.get("nations") or []
                    if n.get("borders_human")
                ] + [
                    float(t.get("troops") or 0)
                    for t in overview.get("tribes_list") or []
                ]
                latest_threat = max(neighbours, default=0.0)
                saw_overview = True
                del human
            orders.append(
                Order(
                    decision + 1,
                    op,
                    dict(data),
                    {
                        "neighbor_max_troops": latest_threat,
                        "saw_overview": saw_overview,
                    },
                )
            )
    return orders, checkpoints


def load_run(run_dir: Path) -> Run | None:
    result_path = run_dir / "live_result.json"
    meta: dict[str, Any] = {}
    winner = None
    if result_path.is_file():
        result = json.loads(result_path.read_text(encoding="utf-8"))
        meta = {
            "model": result.get("model"),
            "scenario": result.get("scenario") or {},
            "duration_s": result.get("duration_s"),
        }
        winner = (result.get("summary") or {}).get("winner")
    elif (run_dir / "meta.json").is_file():
        meta = {"scenario": json.loads((run_dir / "meta.json").read_text())}
    plan = run_dir / "plan.jsonl"
    events = run_dir / "live_events.jsonl"
    if plan.is_file():
        orders = _orders_from_plan(plan)
        checkpoints = (
            _checkpoints_from_jsonl(run_dir / "checkpoints.jsonl")
            if (run_dir / "checkpoints.jsonl").is_file()
            else []
        )
        source = "plan"
    elif events.is_file():
        orders, checkpoints = _from_events(events)
        source = "events"
    else:
        return None
    if not checkpoints and not orders:
        return None
    if winner is None and checkpoints:
        winner = checkpoints[-1].winner
    return Run(run_dir.name, orders, checkpoints, meta, winner, source)


def _rule_texts() -> dict[str, str]:
    texts: dict[str, str] = {}
    if not RULES.is_file():
        return texts
    for line in RULES.read_text(encoding="utf-8").splitlines():
        if line.startswith("- **R"):
            rule_id = line.split("**")[1].rstrip(".")
            texts[rule_id] = line
    return texts


def _checkpoint_before(run: Run, decision: int) -> Checkpoint | None:
    best = None
    for checkpoint in run.checkpoints:
        if checkpoint.decision <= decision:
            best = checkpoint
        else:
            break
    return best


def evaluate(run: Run) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []

    def add(rule: str, status: str, evidence: str) -> None:
        results.append({"rule": rule, "status": status, "evidence": evidence})

    attacks = [o for o in run.orders if o.op == "order_attack"]
    boats = [o for o in run.orders if o.op == "order_boat_attack"]
    breaks = [o for o in run.orders if o.op == "order_break_alliance"]
    requests = [
        (o.decision, str(o.data.get("target")))
        for o in run.orders
        if o.op == "order_alliance_request"
    ]
    builds = [o for o in run.orders if o.op == "order_build"]
    notes = [o for o in run.orders if o.op == "add_note"]
    decisions = (
        run.checkpoints[-1].decision
        if run.checkpoints
        else max((o.decision for o in run.orders), default=0)
    )

    # R1 reserve after an attack (advisory: uses the previous checkpoint)
    worst = None
    violations = 0
    for order in attacks:
        percent = float(order.data.get("percent") or 0)
        # The reserve only matters when someone can counter: if the last
        # overview showed no bordering nation, an expand push is not a
        # reserve violation (it is free growth).
        if order.context.get("saw_overview") and not order.context.get(
            "neighbor_max_troops"
        ):
            continue
        checkpoint = _checkpoint_before(run, order.decision - 1)
        if checkpoint is None or checkpoint.max_troops <= 0:
            continue
        remaining = checkpoint.troops * (1 - percent / 100)
        ratio = remaining / checkpoint.max_troops
        if worst is None or ratio < worst[0]:
            worst = (ratio, order.decision, percent)
        if ratio < 0.30:
            violations += 1
    if worst is None:
        add("R1", "N/A", "no attack with max_troops known")
    else:
        add(
            "R1",
            "FAIL" if violations else "PASS",
            f"{violations} attack(s) left <30% max; worst {worst[0]:.0%} "
            f"at decision {worst[1]} ({worst[2]:.0f}%)",
        )

    # R2 boats under 5%
    over = [o for o in boats if float(o.data.get("percent") or 0) > 5]
    add(
        "R2",
        "N/A" if not boats else ("FAIL" if over else "PASS"),
        f"{len(over)}/{len(boats)} boat orders over 5%"
        + (
            f" (max {max(float(o.data['percent']) for o in over):.0f}%)" if over else ""
        ),
    )

    # R3 alliance breaks
    add(
        "R3",
        "FAIL" if breaks else "PASS",
        f"{len(breaks)} alliance break(s)"
        + (f" at decisions {[o.decision for o in breaks][:6]}" if breaks else ""),
    )

    # R4 one nation front at a time
    per_decision: dict[int, set[str]] = defaultdict(set)
    for order in attacks:
        target = str(order.data.get("target"))
        if target.startswith("nation-"):
            per_decision[order.decision].add(target)
    multi = {d: sorted(t) for d, t in per_decision.items() if len(t) > 1}
    add(
        "R4",
        "FAIL" if multi else "PASS",
        f"{len(multi)} decision(s) attacking >1 nation"
        + (f", e.g. {list(multi.items())[:3]}" if multi else ""),
    )

    # R5 alliance request before attacking a nation
    unrequested = []
    for order in attacks:
        target = str(order.data.get("target"))
        if not target.startswith("nation-"):
            continue
        if not any(d < order.decision and t == target for d, t in requests):
            unrequested.append((order.decision, target))
    add(
        "R5",
        "FAIL" if unrequested else "PASS",
        f"{len(unrequested)} nation attack(s) without an earlier alliance "
        f"request" + (f", e.g. {unrequested[:4]}" if unrequested else ""),
    )

    # R6 opening city + port
    map_name = str((run.meta.get("scenario") or {}).get("map") or "")
    city = next((o.decision for o in builds if o.data.get("unit") == "city"), None)
    port = next((o.decision for o in builds if o.data.get("unit") == "port"), None)
    if map_name == "plains":
        add(
            "R6",
            "PASS" if city is not None and city <= 10 else "FAIL",
            f"{'city at decision ' + str(city) if city is not None else 'no city built'}"
            " (port N/A on plains)",
        )
    else:
        # A city costs 125k gold, which the human cannot have before ~25
        # decisions; a port waits for both gold and a coastal tile.
        ok = city is not None and port is not None and city <= 25 and port <= 40
        add(
            "R6",
            "PASS" if ok else "FAIL",
            f"city at {city if city is not None else 'never'}, "
            f"port at {port if port is not None else 'never'} "
            "(city within 25, port within 40 decisions)",
        )

    # R7 stalls
    stalls = 0
    longest = 0
    previous = None
    run_length = 0
    for checkpoint in run.checkpoints:
        if previous is not None and checkpoint.tiles == previous:
            run_length += 1
            longest = max(longest, run_length)
            if run_length == 5:
                stalls += 1
        else:
            run_length = 0
        previous = checkpoint.tiles
    add(
        "R7",
        "FAIL" if stalls else "PASS",
        f"{stalls} stall(s), longest {longest} decisions unchanged",
    )

    # R8 notes per 10 decisions
    expected = max(decisions // 10, 1)
    add(
        "R8",
        "PASS" if len(notes) >= expected else "FAIL",
        f"{len(notes)} note(s) for {decisions} decisions (need >= {expected})",
    )

    # R9 calculate before attacking a nation, and pin the floor
    calc_decisions: dict[str, list[int]] = defaultdict(list)
    pin: dict[int, bool] = {}
    for order in run.orders:
        if order.op == "calculate_attack":
            calc_decisions[str(order.data.get("target"))].append(order.decision)
            if "pins_loss_floor" in order.data:
                pin[order.decision] = bool(order.data["pins_loss_floor"])
    no_calc = []
    unpinned = []
    for order in attacks:
        target = str(order.data.get("target"))
        if not target.startswith("nation-"):
            continue
        if not any(d < order.decision for d in calc_decisions.get(target, [])):
            no_calc.append((order.decision, target))
        elif pin.get(order.decision) is False:
            unpinned.append((order.decision, target))
    detail = f"{len(no_calc)} attack(s) without calculate_attack"
    if unpinned:
        detail += f", {len(unpinned)} with pins_loss_floor=false"
    add("R9", "FAIL" if no_calc or unpinned else "PASS", detail)

    # R10 gold spent (soft): 5+ decisions over 300k gold without a build
    hoard = 0
    streak = 0
    last_build = -100
    for order in builds:
        last_build = order.decision
    for checkpoint in run.checkpoints:
        if checkpoint.gold > 300_000 and checkpoint.decision - last_build > 5:
            streak += 1
            hoard = max(hoard, streak)
        else:
            streak = 0
    add(
        "R10",
        "FAIL" if hoard >= 5 else "PASS",
        f"longest >300k-gold stretch without a build: {hoard} decisions",
    )

    # R11 never drop below the strongest neighbour's troops
    risky = []
    for order in attacks:
        neighbour = float(order.context.get("neighbor_max_troops") or 0)
        if neighbour <= 0:
            continue
        percent = float(order.data.get("percent") or 0)
        before = _checkpoint_before(run, order.decision - 1)
        troops = before.troops if before else 0.0
        remaining = troops * (1 - percent / 100)
        if remaining < neighbour:
            risky.append((order.decision, round(remaining), round(neighbour)))
    scored = sum(
        1 for o in attacks if float(o.context.get("neighbor_max_troops") or 0) > 0
    )
    add(
        "R11",
        "N/A" if not scored else ("FAIL" if risky else "PASS"),
        f"{len(risky)}/{scored} attack(s) left fewer troops than the strongest "
        f"neighbour" + (f", e.g. {risky[:4]}" if risky else ""),
    )
    return results


def report(run: Run) -> dict[str, Any]:
    texts = _rule_texts()
    rows = evaluate(run)
    for row in rows:
        row["text"] = texts.get(row["rule"], "")
    summary = Counter(row["status"] for row in rows)
    return {
        "run": run.name,
        "source": run.source,
        "winner": run.winner,
        "decisions": run.checkpoints[-1].decision if run.checkpoints else None,
        "summary": dict(summary),
        "rules": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="append", default=[])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    dirs = [Path(p) for p in args.run]
    if args.all:
        dirs.extend(sorted(p for p in RUNS.iterdir() if p.is_dir()))
    reports = []
    for run_dir in dirs:
        run = load_run(run_dir)
        if run is None:
            continue
        result = report(run)
        reports.append(result)
        (run_dir / "rule_report.json").write_text(
            json.dumps(result, indent=1), encoding="utf-8"
        )
        print(f"== {run.name}  winner={run.winner}  {result['summary']}")
        for row in result["rules"]:
            print(f"  {row['rule']:<4} {row['status']:<4} {row['evidence']}")
    if args.json:
        print(json.dumps(reports, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
