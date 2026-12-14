"""Keep a fixed pool of player games running (default 5 Muse + 5 Hy4 Flash).

A supervisor, not a player: it launches ``scripts/launch_player.py`` in
fresh slots when they are free and leaves every decision to the LLM inside
each game. Slot state lives in ``runs/pool/state.json`` so a supervisor
restart does not duplicate games, and a slot that failed fast (rate limit,
provider error) backs off instead of churning.

    uv run python scripts/run_pool.py --muse 5 --hy4 5
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

LOG = logging.getLogger("run_pool")
ROOT = Path(__file__).resolve().parent.parent
POOL = ROOT / "runs" / "pool"
MEMORY = ["memory/rules.md", "memory/mechanics.md"]

SCENARIOS: list[dict[str, object]] = [
    {
        "map": "plains",
        "nations": 1,
        "tribes": 25,
        "difficulty": "hard",
        "max_decisions": 80,
        "timeout": 1800,
    },
    {
        "map": "world",
        "nations": 10,
        "tribes": 120,
        "difficulty": "easy",
        "max_decisions": 400,
        "timeout": 9000,
    },
    {
        "map": "world",
        "nations": 10,
        "tribes": 120,
        "difficulty": "medium",
        "max_decisions": 400,
        "timeout": 9000,
    },
    {
        "map": "world",
        "nations": 20,
        "tribes": 250,
        "difficulty": "medium",
        "max_decisions": 400,
        "timeout": 9000,
    },
    {
        "map": "world",
        "nations": 50,
        "tribes": 100,
        "difficulty": "hard",
        "max_decisions": 400,
        "timeout": 10800,
    },
]


ACTIVE_SCENARIOS = SCENARIOS
SPAWNS: list[str] = [""]
COMPACT_BUFFER: int | None = None
SIMPLE_SLOTS = 0
SIMPLE_VARIANTS: list[dict] = []


def alive(pid: int | None) -> bool:
    """True only for a live (non-zombie) process we can still own."""
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        reaped, _ = os.waitpid(pid, os.WNOHANG)
        if reaped == pid:
            return False  # it was a zombie: reap and free the slot
    except ChildProcessError:
        pass  # not our child (supervisor restarted): trust the signal check
    return True


def run_name_of(pid: int | None) -> str | None:
    """The --name of a live launcher process, if pid is one."""
    if not pid:
        return None
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if "launch_player.py" not in out:
        return None
    marker = "--name "
    if marker not in out:
        return None
    return out.split(marker, 1)[1].split()[0]


def live_run_names() -> set[str]:
    """Distinct run names with a live launcher process right now."""
    try:
        out = subprocess.run(
            ["ps", "-Ao", "command"], capture_output=True, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    names = set()
    for line in out.splitlines():
        if "launch_player.py" in line and "--name " in line:
            names.add(line.split("--name ", 1)[1].split()[0])
    return names


def owns(pid: int | None, name: str | None) -> bool:
    """Whether pid really is the launcher for this slot (guards pid reuse)."""
    if not pid or not name:
        return False
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "launch_player.py" in out and name in out


def load_state() -> dict:
    try:
        return json.loads((POOL / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"slots": {}, "seed": 0}


def save_state(state: dict) -> None:
    POOL.mkdir(parents=True, exist_ok=True)
    (POOL / "state.json").write_text(json.dumps(state, indent=1), encoding="utf-8")


def launch(slot: str, model: str, state: dict) -> tuple[int, str]:
    state["seed"] = int(state.get("seed", 0)) + 1
    seed = f"POOL{zlib.crc32(model.encode()) % 1000:03d}{state['seed']:04d}"
    slot_index = int(slot.rsplit("-", 1)[-1])
    memory = list(MEMORY)
    extra_flags: list[str] = []
    variant_name = None
    hypothesis = None
    if SIMPLE_SLOTS and slot_index <= SIMPLE_SLOTS:
        # Adherence probes: simple environments, same model as the long games.
        scenario = SCENARIOS[(state["seed"] + slot_index) % 3]
        if SIMPLE_VARIANTS:
            variant = SIMPLE_VARIANTS[
                (state["seed"] + slot_index) % len(SIMPLE_VARIANTS)
            ]
            variant_name = variant.get("name")
            hypothesis = variant.get("hypothesis")
            memory = list(variant.get("memory") or MEMORY)
            extra_flags = list(variant.get("flags") or [])
    else:
        scenario = ACTIVE_SCENARIOS[(state["seed"] + len(slot)) % len(ACTIVE_SCENARIOS)]
    spawn = SPAWNS[(state["seed"] + len(slot)) % len(SPAWNS)]
    if hypothesis is None:
        hypothesis = (
            f"Target attempt {scenario['map']}/{scenario['nations']} nations/"
            f"{scenario['tribes']} tribes/{scenario['difficulty']} "
            f"(spawn {spawn or 'random'}): measure survival and peak tiles "
            "under the current harness."
        )
    name = f"pool-{slot}-{int(time.time())}"
    argv = [
        sys.executable,
        str(ROOT / "scripts" / "launch_player.py"),
        "--name",
        name,
        "--map",
        str(scenario["map"]),
        "--nations",
        str(scenario["nations"]),
        "--tribes",
        str(scenario["tribes"]),
        "--difficulty",
        str(scenario["difficulty"]),
        "--max-decisions",
        str(scenario["max_decisions"]),
        "--timeout",
        str(scenario["timeout"]),
        "--game-id",
        seed,
        "--model",
        model,
        "--standalone",
    ]
    for path in memory:
        argv.extend(["--memory", path])
    if hypothesis:
        argv.extend(["--hypothesis", hypothesis])
    argv.extend(extra_flags)
    if spawn:
        argv.extend(["--spawn", spawn])
    if COMPACT_BUFFER:
        argv.extend(["--compact-buffer", str(COMPACT_BUFFER)])
    POOL.mkdir(parents=True, exist_ok=True)
    log_file = POOL / f"{name}.log"
    handle = log_file.open("ab")
    process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        argv,
        cwd=str(ROOT),
        stdout=handle,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    LOG.info(
        "launched %s model=%s scenario=%s/%s/%s variant=%s pid=%s",
        name,
        model,
        scenario["map"],
        scenario["nations"],
        scenario["difficulty"],
        variant_name or "default",
        process.pid,
    )
    return process.pid, name


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--muse", type=int, default=5)
    parser.add_argument("--hy4", type=int, default=5)
    parser.add_argument(
        "--muse-model",
        action="append",
        default=None,
        help="repeatable; muse slots cycle through these models",
    )
    parser.add_argument("--hy4-model", default="opencode-go/hy4-flash")
    parser.add_argument("--interval", type=float, default=30.0)
    parser.add_argument(
        "--cap",
        type=int,
        default=10,
        help="total games (this pool + external launchers like local models)",
    )
    parser.add_argument(
        "--until",
        default="2026-12-14T01:00:00Z",
        help="UTC ISO deadline (the pool stops itself then)",
    )
    parser.add_argument(
        "--spawn",
        action="append",
        default=None,
        help="repeatable spawn x,y for target games (rotates across launches)",
    )
    parser.add_argument(
        "--compact-buffer",
        type=int,
        default=None,
        help="pass an early-compaction buffer to every launched game",
    )
    parser.add_argument(
        "--simple-variants",
        default=None,
        help="JSON list of {name,memory,flags} cycled across the simple slots",
    )
    parser.add_argument(
        "--simple-slots",
        type=int,
        default=0,
        help="first N slots run simple adherence scenarios instead of the target",
    )
    parser.add_argument(
        "--target-tribes",
        type=int,
        default=None,
        help="override the tribe count of the target scenario",
    )
    parser.add_argument(
        "--pin-target",
        action="store_true",
        help="run only the World/Hard/50-nation/400-tribe scenario",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    POOL.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(POOL / "supervisor.log"),
            logging.StreamHandler(),
        ],
    )
    global ACTIVE_SCENARIOS, SPAWNS, COMPACT_BUFFER, SIMPLE_SLOTS, SIMPLE_VARIANTS
    COMPACT_BUFFER = args.compact_buffer
    SIMPLE_SLOTS = args.simple_slots
    if args.simple_variants:
        SIMPLE_VARIANTS = json.loads(
            Path(args.simple_variants).read_text(encoding="utf-8")
        )
    if args.spawn:
        SPAWNS = args.spawn
    if args.target_tribes is not None:
        target = dict(SCENARIOS[-1])
        target["tribes"] = args.target_tribes
        SCENARIOS[-1] = target
    if args.pin_target:
        ACTIVE_SCENARIOS = [SCENARIOS[-1]]
    deadline = (
        datetime.strptime(args.until, "%Y-%m-%dT%H:%M:%SZ")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )
    wanted: dict[str, str] = {}
    muse_models = args.muse_model or ["opencode-go/muse-ember-1.1-free"]
    for index in range(args.muse):
        wanted[f"muse-{index + 1}"] = muse_models[index % len(muse_models)]
    for index in range(args.hy4):
        wanted[f"hy4-{index + 1}"] = args.hy4_model
    if args.dry_run:
        print(json.dumps(wanted, indent=1))
        return 0
    state = load_state()
    slots: dict[str, dict] = state.setdefault("slots", {})
    # A restarted supervisor must not mistake a recycled pid for its game,
    # but it should adopt a still-running launcher instead of duplicating it.
    for slot, entry in slots.items():
        pid = entry.get("pid")
        if not pid or owns(pid, entry.get("name")):
            continue
        name = run_name_of(pid)
        if name:
            entry["name"] = name
            LOG.info("adopted %s for slot %s", name, slot)
        else:
            entry["pid"] = None
    stopping = False

    def stop(_signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    LOG.info("pool up: %s slots, deadline %s", len(wanted), args.until)
    while not stopping and time.time() < deadline:
        names = live_run_names()
        # Reap finished slots: a fast failure backs off, a long game relaunches.
        for slot, entry in slots.items():
            if entry.get("pid") and not alive(entry["pid"]):
                elapsed = time.time() - float(entry.get("launched") or 0)
                entry["pid"] = None
                entry["next"] = time.time() + (600 if elapsed < 180 else 0)
                LOG.info(
                    "slot %s finished after %.0fs; next at %s",
                    slot,
                    elapsed,
                    time.strftime("%H:%M:%S", time.localtime(entry["next"])),
                )
                save_state(state)
        for slot, model in wanted.items():
            entry = slots.setdefault(slot, {"pid": None, "launched": 0, "next": 0})
            if alive(entry.get("pid")):
                continue
            if time.time() < float(entry.get("next") or 0):
                continue
            if args.cap and len(names) >= args.cap:
                break  # total games (including external ones) at the cap
            pid, name = launch(slot, model, state)
            names.add(name)
            entry.update(
                {
                    "pid": pid,
                    "name": name,
                    "model": model,
                    "launched": time.time(),
                }
            )
            save_state(state)
        time.sleep(args.interval)
    LOG.info("pool stopping (deadline or signal)")
    save_state(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
