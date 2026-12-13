"""Shared compact observation for one live game.

Used by both the socket daemon and the MCP server so a run's status.json has
the same shape whichever transport produced it.
"""

from __future__ import annotations

from typing import Any

from openfrontbench.session import GameSession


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
