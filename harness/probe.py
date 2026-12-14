"""Matched-seed harness probe: run prompt variants and compare adherence.

Implements the "Probe" step of the Harness^2 loop for this repo: every variant
plays the same scenario with the same model and explicit spawn, differing only
in the harness files (prompt/memory) it is given. After the games finish each
run is scored with ``scripts/check_rules.py`` and the variants are compared.

    uv run python harness/probe.py --replicates 3 \
        --spawn 1280,975 --map world --nations 50 --tribes 100 --difficulty hard

Variants are defined in VARIANTS below; add a new memory file and an entry to
propose a new harness.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from check_rules import Run, load_run, report  # noqa: E402

VARIANTS: dict[str, dict] = {
    "baseline": {"memory": ["memory/rules.md", "memory/mechanics.md"]},
    "checklist": {
        "memory": [
            "memory/rules.md",
            "memory/mechanics.md",
            "memory/probe-checklist.md",
        ]
    },
    "tool-first": {
        "memory": [
            "memory/rules.md",
            "memory/mechanics.md",
            "memory/probe-tool-first.md",
        ]
    },
    "guardrail": {
        "memory": ["memory/rules.md", "memory/mechanics.md"],
        "flags": ["--attack-guard"],
    },
    "require-calc": {
        "memory": ["memory/rules.md", "memory/mechanics.md"],
        "flags": ["--require-calc"],
    },
}


def launch(name: str, variant: dict, args: argparse.Namespace) -> subprocess.Popen:
    argv = [
        sys.executable,
        str(ROOT / "scripts" / "launch_player.py"),
        "--name",
        name,
        "--map",
        args.map,
        "--nations",
        str(args.nations),
        "--tribes",
        str(args.tribes),
        "--difficulty",
        args.difficulty,
        "--spawn",
        args.spawn,
        "--max-decisions",
        str(args.max_decisions),
        "--timeout",
        str(args.timeout),
        "--game-id",
        (name.replace("-", "")[:32]),
        "--model",
        args.model,
        "--standalone",
    ]
    for path in variant.get("memory", []):
        argv.extend(["--memory", path])
    argv.extend(variant.get("flags", []))
    log_path = ROOT / "runs" / f"{name}.log"
    handle = log_path.open("wb")
    return subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        argv,
        cwd=str(ROOT),
        stdout=handle,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def _rate(rep: dict) -> float:
    passed = rep["summary"].get("PASS", 0)
    failed = rep["summary"].get("FAIL", 0)
    judged = passed + failed
    return passed / judged if judged else 0.0


def score(prefix: str, replicates: int, window: int) -> dict:
    """Aggregate a variant. The windowed rate controls for game length: a run
    that dies early must not look more adherent just because it skipped the
    late decisions where adherence collapses."""
    adherence = []
    windowed = []
    decisions = []
    best_tiles = 0
    wins = 0
    for index in range(1, replicates + 1):
        run = load_run(ROOT / "runs" / f"{prefix}{index}")
        if run is None:
            continue
        adherence.append(_rate(report(run)))
        if window > 0:
            cut = Run(
                run.name,
                [o for o in run.orders if o.decision <= window],
                [c for c in run.checkpoints if c.decision <= window],
                run.meta,
                run.winner,
                run.source,
            )
            windowed.append(_rate(report(cut)))
        else:
            windowed.append(adherence[-1])
        decisions.append(len(run.checkpoints))
        tiles = run.checkpoints[-1].tiles if run.checkpoints else 0
        best_tiles = max(best_tiles, tiles)
        if run.winner == "Agent":
            wins += 1
    return {
        "runs": len(adherence),
        "wins": wins,
        "adherence": sum(adherence) / len(adherence) if adherence else 0.0,
        "windowed": sum(windowed) / len(windowed) if windowed else 0.0,
        "decisions": sum(decisions) / len(decisions) if decisions else 0.0,
        "best_tiles": best_tiles,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--variants", nargs="*", default=None)
    parser.add_argument("--replicates", type=int, default=3)
    parser.add_argument("--map", default="world")
    parser.add_argument("--nations", type=int, default=50)
    parser.add_argument("--tribes", type=int, default=100)
    parser.add_argument("--difficulty", default="hard")
    parser.add_argument("--spawn", default="1280,975")
    parser.add_argument("--model", default="meta/muse-ember-1.1")
    parser.add_argument("--max-decisions", type=int, default=120)
    parser.add_argument("--timeout", type=float, default=2400)
    parser.add_argument(
        "--window",
        type=int,
        default=50,
        help="decisions used for the length-controlled adherence rate",
    )
    args = parser.parse_args(argv)

    stamp = time.strftime("%H%M%S")
    names = args.variants or list(VARIANTS)
    procs = []
    for variant in names:
        if variant not in VARIANTS:
            raise SystemExit(f"unknown variant {variant!r}; have {sorted(VARIANTS)}")
        for index in range(1, args.replicates + 1):
            name = f"probe-{variant}-{stamp}-{index}"
            procs.append((variant, name, launch(name, VARIANTS[variant], args)))
    print(f"launched {len(procs)} probes ({', '.join(names)}); waiting...")
    for _, _, proc in procs:
        proc.wait()
    print("\nvariant        runs  wins  adherence  first-N  mean_decisions  best_tiles")
    for variant in names:
        result = score(f"probe-{variant}-{stamp}-", args.replicates, args.window)
        print(
            f"{variant:<14} {result['runs']:>4} {result['wins']:>5} "
            f"{result['adherence']:>9.0%} {result['windowed']:>8.0%} "
            f"{result['decisions']:>15.1f} {result['best_tiles']:>10}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
