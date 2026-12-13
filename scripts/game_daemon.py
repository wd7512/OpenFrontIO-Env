"""Persistent MCP-game daemon: one live game, many LLM decision calls.

The MCP server exposes ``GameSession`` through stdio tools; this daemon keeps
the same session object alive on a Unix socket so an LLM can issue one
explicitly chosen action batch per call without replaying the game from
scratch. Every decision is appended to a plan file, so the exact game can be
replayed deterministically (same scenario + same plan = same state).

The LLM makes every gameplay decision: this process only executes the
orders it is given and reports observations. It never selects targets,
spends troops or advances a strategy on its own.

Protocol: newline-delimited JSON on the socket.

    {"cmd": "observe"}                     -> compact observation
    {"cmd": "full"}                        -> full MCP projection
    {"cmd": "status"}                      -> one-line game status
    {"cmd": "ops", "ops": [...]}            -> apply orders now (no advance)
    {"cmd": "advance", "decisions": 1,
     "ops": [...]}                         -> apply ops, advance N decisions
    {"cmd": "advance", "batch": [{"ops": [...]}, {"ops": []}]}
                                           -> one entry per decision
    {"cmd": "calc", "kind": "attack",
     "target": "nation-3", "percent": 40}   -> deterministic numbers
    {"cmd": "grid", "step": 12}             -> ownership grid
    {"cmd": "plan"}                        -> plan summary
    {"cmd": "close"}                       -> close the game and exit

An op is ``{"op": "<name>", ...kwargs}`` dispatched to the matching
``GameSession.order_*`` method (attack, boat, build, alliance_request, ...).
"""

from __future__ import annotations

import argparse
import json
import logging
import socket
import sys
import threading
from pathlib import Path
from typing import Any

from openfrontbench.session import GameSession

log = logging.getLogger("game_daemon")

# op name -> (GameSession method, allowed kwargs)
OPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "attack": ("order_attack", ("target", "percent")),
    "cancel_attack": ("order_cancel_attack", ("attack_id",)),
    "boat": ("order_boat_attack", ("x", "y", "percent")),
    "cancel_boat": ("order_cancel_boat", ("unit_id",)),
    "build": ("order_build", ("unit", "x", "y", "rocket_direction_up", "amount")),
    "upgrade": ("order_upgrade_unit", ("unit_id", "amount")),
    "delete_unit": ("order_delete_unit", ("unit_id",)),
    "alliance_request": ("order_alliance_request", ("target",)),
    "alliance_reject": ("order_alliance_reject", ("requestor",)),
    "alliance_extend": ("order_alliance_extend", ("target",)),
    "break_alliance": ("order_break_alliance", ("target",)),
    "embargo": ("order_embargo", ("target", "action")),
    "donate_gold": ("order_donate_gold", ("target", "amount")),
    "donate_troops": ("order_donate_troops", ("target", "amount")),
    "move_warship": ("order_move_warship", ("unit_ids", "x", "y")),
}


def apply_op(game: GameSession, op: dict[str, Any]) -> dict[str, Any]:
    name = op.get("op")
    if name not in OPS:
        raise ValueError(f"unknown op {name!r}; known: {sorted(OPS)}")
    method_name, allowed = OPS[name]
    kwargs = {k: v for k, v in op.items() if k != "op"}
    unknown = sorted(set(kwargs) - set(allowed))
    if unknown:
        raise ValueError(f"op {name!r} got unknown fields {unknown}")
    method = getattr(game, method_name)
    result = method(**kwargs)
    return {"op": name, "status": result.get("status")}


def compact(game: GameSession) -> dict[str, Any]:
    """Small decision-grade observation (target: < 4 KB)."""
    full = game.overview()
    human = full["human"]
    nations = [n for n in full["nations"] if n.get("alive", True)]
    bordering = [n for n in nations if n.get("borders_human")]
    nations_sorted = sorted(nations, key=lambda n: n["tiles"], reverse=True)
    tribes = full["tribes_list"]
    tribes_sorted = sorted(tribes, key=lambda t: (t["troops"] / max(t["tiles"], 1)))
    attacks = full["attacks"]
    incoming: dict[str, float] = {}
    for attack in full["incoming_attacks"]:
        if attack.get("retreating"):
            continue
        who = str(attack.get("attacker"))
        incoming[who] = incoming.get(who, 0.0) + float(attack.get("troops") or 0)
    return {
        "tick": full["tick"],
        "decision": full["decision"],
        "spawn": full["in_spawn_phase"],
        "winner": full["winner"],
        "me": {
            "tiles": human["tiles"],
            "troops": round(human["troops"]),
            "max": round(human.get("max_troops") or 0),
            "alive": human.get("alive", True),
            "gold": human["gold"],
            "spawn": human["spawn"],
        },
        "incoming": [
            {"from": k, "troops": round(v)}
            for k, v in sorted(incoming.items(), key=lambda kv: -kv[1])
        ],
        "outgoing": [
            {
                "id": a["id"],
                "target": a["target"],
                "troops": round(a["troops"]),
                "retreating": a["retreating"],
            }
            for a in attacks
        ],
        "bordering_nations": [
            {
                "id": n["id"],
                "name": n["name"],
                "troops": round(n["troops"]),
                "tiles": n["tiles"],
                "incoming": round(n["incoming_troops"]),
                "immune": n["immune"],
            }
            for n in sorted(bordering, key=lambda n: -n["troops"])
        ],
        "nations_top": [
            {
                "id": n["id"],
                "tiles": n["tiles"],
                "troops": round(n["troops"]),
                "borders": n["borders_human"],
            }
            for n in nations_sorted[:8]
        ],
        "nations_alive": sum(1 for n in full["nations"] if n.get("alive", True)),
        "tribes_bordering": {
            "count": len(tribes),
            "total_troops": round(sum(t["troops"] for t in tribes)),
            "weakest": [
                {"id": t["id"], "troops": round(t["troops"]), "tiles": t["tiles"]}
                for t in tribes_sorted[:6]
            ],
        },
        "tribes_alive": full["tribes"],
        "alliances": [
            {
                "id": a["id"],
                "expires_in": a.get("expires_in"),
                "extension_requested": a.get("extension_requested"),
            }
            for a in full["alliances"]
        ],
        "alliance_requests": full["alliance_requests"],
        "boats": full["boats"],
        "warships": full.get("warships", []),
        "boat_targets": full["boat_targets"][:8],
        "units": [
            {
                "id": u["id"],
                "type": u["type"],
                "level": u["level"],
                "x": u["x"],
                "y": u["y"],
            }
            for u in full["units"]
        ],
    }


def calculate(game: GameSession, request: dict[str, Any]) -> dict[str, Any]:
    """Deterministic numbers the LLM can reason with (no decisions taken)."""
    full = game.overview()
    human = full["human"]
    troops = float(human["troops"])
    max_troops = float(human.get("max_troops") or 0)
    kind = request.get("kind")
    if kind == "percent":
        percent = int(request.get("percent", 20))
        return {"kind": kind, "percent": percent, "troops": troops * percent / 100}
    if kind == "max":
        regen = (10 + troops**0.73 / 4) * (1 - troops / max_troops) if max_troops else 0
        return {
            "kind": kind,
            "tiles": human["tiles"],
            "troops": troops,
            "max_troops": max_troops,
            "fill_ratio": troops / max_troops if max_troops else 0,
            "regen_per_tick": regen,
            "gold": human["gold"],
        }
    if kind == "attack":
        target_label = str(request.get("target"))
        target = next(
            (n for n in full["nations"] if n["id"] == target_label),
            None,
        ) or next((t for t in full["tribes_list"] if t["id"] == target_label), None)
        if target is None:
            return {"kind": kind, "error": f"no live target {target_label!r}"}
        defender = float(target["troops"])
        tiles = max(int(target["tiles"]), 1)
        percent = int(request.get("percent", 40))
        attack_troops = troops * percent / 100
        # Attacker loss per tile (Config.attackLogic, plains mag=80):
        # 0.288*mag + 0.0052*mag*(D/T), clamp(D/A, 0.6, 2) on the first term.
        ratio = min(2.0, max(0.6, defender / attack_troops)) if attack_troops else 2.0
        mag = 80.0
        per_tile = (0.36 * mag * ratio) + 0.0052 * mag * (defender / tiles)
        opener = 1.667 * defender
        erasure = 0.288 * mag * tiles + 0.0052 * mag * defender
        return {
            "kind": kind,
            "target": target_label,
            "target_troops": defender,
            "target_tiles": tiles,
            "density": defender / tiles,
            "percent": percent,
            "attack_troops": attack_troops,
            "pins_loss_floor": attack_troops >= opener,
            "min_opener": opener,
            "est_loss_per_tile": per_tile,
            "est_erasure_troops": erasure,
            "reserve_after": troops - attack_troops,
        }
    return {"kind": kind, "error": f"unknown calc kind {kind!r}"}


class Daemon:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.plan_path = Path(args.plan)
        self.run_dir = self.plan_path.parent
        self.checkpoint_path = self.run_dir / "checkpoints.jsonl"
        self.grids_dir = self.run_dir / "grids"
        self.game = GameSession()
        self.plan: list[dict[str, Any]] = []
        self.lock = threading.Lock()

    def _meta(self) -> dict[str, Any]:
        return {
            "map": self.args.map,
            "nations": self.args.nations,
            "tribes": self.args.tribes,
            "difficulty": self.args.difficulty,
            "game_id": self.args.game_id,
            "spawn": [self.args.spawn_x, self.args.spawn_y],
        }

    def _checkpoint(self, grid: bool = False) -> None:
        obs = compact(self.game)
        row = {
            "decision": obs["decision"],
            "tick": obs["tick"],
            "tiles": obs["me"]["tiles"],
            "troops": obs["me"]["troops"],
            "max": obs["me"]["max"],
            "gold": obs["me"]["gold"],
            "incoming": sum(i["troops"] for i in obs["incoming"]),
            "outgoing": len(obs["outgoing"]),
            "nations_alive": obs["nations_alive"],
            "tribes_alive": obs["tribes_alive"],
            "alliances": len(obs["alliances"]),
            "winner": obs["winner"],
        }
        with self.checkpoint_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
        (self.run_dir / "status.json").write_text(
            json.dumps(obs, indent=1), encoding="utf-8"
        )
        if grid:
            self._write_grid()

    def _write_grid(self) -> None:
        if self.args.grid_every <= 0:
            return
        self.grids_dir.mkdir(exist_ok=True)
        with self.game._lock:
            engine = self.game._engine
            assert engine is not None
            data = engine.grid(step=self.args.grid_step)
        decision = len(self.plan)
        (self.grids_dir / f"grid-{decision:05d}.json").write_text(
            json.dumps(data), encoding="utf-8"
        )
        keep = sorted(self.grids_dir.glob("grid-*.json"))[-self.args.grid_keep :]
        for stale in self.grids_dir.glob("grid-*.json"):
            if stale not in keep:
                stale.unlink()

    def boot(self) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "meta.json").write_text(
            json.dumps(self._meta(), indent=1), encoding="utf-8"
        )
        self.game.start(
            nations=self.args.nations,
            difficulty=self.args.difficulty,
            map=self.args.map,
            tribes=self.args.tribes,
            spawn=self._spawn(),
            game_id=self.args.game_id,
        )
        if self.plan_path.is_file():
            for line in self.plan_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self.plan.append(json.loads(line))
            self._replay()
            self._write_grid()
        else:
            self._checkpoint(grid=True)

    def _spawn(self) -> tuple[int, int] | None:
        if self.args.spawn_x is None or self.args.spawn_y is None:
            return None
        return (self.args.spawn_x, self.args.spawn_y)

    def _replay(self) -> None:
        """Rebuild the live game from the recorded plan."""
        self.checkpoint_path.unlink(missing_ok=True)
        for entry in self.plan:
            for op in entry.get("ops", []):
                try:
                    apply_op(self.game, op)
                except Exception as exc:  # deterministic: same failure replays
                    log.warning("replayed op failed: %s", exc)
            self.game.end_decision(entry["decision"])
            self._checkpoint(grid=False)

    def _advance(self, batch: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
        results = []
        for decision_ops in batch:
            decision = len(self.plan) + 1
            applied = []
            for op in decision_ops:
                try:
                    applied.append(apply_op(self.game, op))
                except Exception as exc:  # one bad order must not kill the decision
                    applied.append(
                        {"op": op.get("op"), "error": f"{type(exc).__name__}: {exc}"}
                    )
            self.game.end_decision(decision)
            entry = {"decision": decision, "ops": decision_ops}
            self.plan.append(entry)
            with self.plan_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
            results.extend(applied)
            self._checkpoint(
                grid=(decision % self.args.grid_every == 0)
                if self.args.grid_every > 0
                else False
            )
        return results

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        cmd = request.get("cmd")
        if cmd == "observe":
            return {"ok": True, "obs": compact(self.game)}
        if cmd == "full":
            return {"ok": True, "projection": self.game.overview()}
        if cmd == "status":
            obs = compact(self.game)
            return {
                "ok": True,
                "tick": obs["tick"],
                "decision": obs["decision"],
                "tiles": obs["me"]["tiles"],
                "troops": obs["me"]["troops"],
                "max": obs["me"]["max"],
                "gold": obs["me"]["gold"],
                "incoming": sum(i["troops"] for i in obs["incoming"]),
                "nations_alive": obs["nations_alive"],
                "tribes_alive": obs["tribes_alive"],
                "winner": obs["winner"],
            }
        if cmd == "calc":
            return {"ok": True, "calc": calculate(self.game, request)}
        if cmd == "grid":
            step = int(request.get("step", 12))
            with self.game._lock:  # read-only snapshot access
                engine = self.game._engine
                assert engine is not None
                grid = engine.grid(step=step)
            return {"ok": True, "grid": grid}
        if cmd == "ops":
            results = []
            for op in request.get("ops", []):
                try:
                    results.append(apply_op(self.game, op))
                except Exception as exc:
                    results.append(
                        {"op": op.get("op"), "error": f"{type(exc).__name__}: {exc}"}
                    )
            return {"ok": True, "results": results}
        if cmd == "advance":
            if "batch" in request:
                batch = [list(entry.get("ops", [])) for entry in request["batch"]]
            else:
                count = int(request.get("decisions", 1))
                ops = list(request.get("ops", []))
                batch = [ops] + [[] for _ in range(count - 1)]
            results = self._advance(batch)
            return {
                "ok": True,
                "results": results,
                "obs": compact(self.game),
            }
        if cmd == "plan":
            return {
                "ok": True,
                "decisions": len(self.plan),
                "nonempty": sum(1 for e in self.plan if e.get("ops")),
                "path": str(self.plan_path),
            }
        if cmd == "close":
            self.game.close()
            return {"ok": True, "closed": True}
        return {"ok": False, "error": f"unknown cmd {cmd!r}"}


def serve(args: argparse.Namespace) -> None:
    socket_path = Path(args.socket)
    if socket_path.exists():
        socket_path.unlink()
    daemon = Daemon(args)
    daemon.boot()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(socket_path))
    server.listen(4)
    log.info("daemon ready on %s", socket_path)
    try:
        while True:
            conn, _ = server.accept()
            closing = False
            with conn:
                data = b""
                while not data.endswith(b"\n"):
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                try:
                    request = json.loads(data.decode("utf-8"))
                    with daemon.lock:
                        response = daemon.handle(request)
                    closing = request.get("cmd") == "close"
                except Exception as exc:  # report, never kill the game
                    response = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
            if closing:
                break
    finally:
        server.close()
        if socket_path.exists():
            socket_path.unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--map", default="world")
    parser.add_argument("--nations", type=int, default=50)
    parser.add_argument("--tribes", type=int, default=400)
    parser.add_argument("--difficulty", default="hard")
    parser.add_argument("--game-id", default=None)
    parser.add_argument("--spawn-x", type=int, default=None)
    parser.add_argument("--spawn-y", type=int, default=None)
    parser.add_argument("--grid-every", type=int, default=25)
    parser.add_argument("--grid-step", type=int, default=8)
    parser.add_argument("--grid-keep", type=int, default=40)
    parser.add_argument("--log", default=None)
    args = parser.parse_args(argv)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if args.log:
        handlers = [logging.FileHandler(args.log)]
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
    )
    logging.getLogger("openfrontbench").setLevel(logging.WARNING)
    serve(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
