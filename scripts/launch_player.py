"""Launch one pure-LLM OpenFront player through the OpenCode CLI + MCP.

Unlike the subagent/daemon path, this is the real deployment shape: an
OpenCode CLI session, configured with only the game MCP server, runs the
chosen model (Muse Ember 1.1 Free by default) in an isolated directory. The
LLM observes the game through MCP tools and makes every decision itself.

    uv run python scripts/launch_player.py --name world-hard-50-400 \
        --map world --nations 50 --tribes 400 --difficulty hard \
        --max-decisions 400 --timeout 7200

Artifacts (record.json tape, live events, summary) land in the output dir
under runs/; the agent runtime lives in a temp dir outside the repository.
Provider auth is reused from the host OpenCode data dir (never printed or
copied into the repo).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from openfrontbench.live_smoke import _summarise_events, parse_dotenv
from openfrontbench.opencode_launcher import (
    McpServerSpec,
    build_config,
    build_isolated_env,
    prepare_run,
    run_bounded,
    seed_models_cache,
)
from openfrontbench.paths import REPO_ROOT

log = logging.getLogger("launch_player")

DEFAULT_MODEL = "opencode-go/muse-ember-1.1-free"
AGENT_NAME = "game"
AGENT_PROMPT = (
    "OpenFrontIO player. You act only through the game MCP tools; every "
    "gameplay decision is yours. Observe, reason, order, advance."
)


def memory_block(paths: list[Path]) -> str:
    chunks = []
    for path in paths:
        if path.is_file():
            chunks.append(f"## {path.name}\n{path.read_text(encoding='utf-8').strip()}")
    if not chunks:
        return ""
    return (
        "\nPERSISTENT MEMORY from earlier games (general strategy - follow it "
        "unless the board says otherwise):\n" + "\n\n".join(chunks)
    )


def build_prompt(args: argparse.Namespace) -> str:
    spawn = f', spawn="{args.spawn}"' if args.spawn else ""
    game_id = f', game_id="{args.game_id}"' if args.game_id else ""
    memory = memory_block([Path(p) for p in args.memory])
    return (
        "You are the player in a live OpenFrontIO game. Use ONLY the game_* "
        "MCP tools: do not read files, do not run shell commands, do not "
        "search the web. Every gameplay decision is yours.\n\n"
        f"Scenario: {args.difficulty} difficulty on the {args.map} map against "
        f"{args.nations} nations and {args.tribes} tribes.\n"
        "Start the game with exactly:\n"
        f'game_start_solo_game(map="{args.map}", nations={args.nations}, '
        f'tribes={args.tribes}, difficulty="{args.difficulty}"{spawn}{game_id})\n\n'
        f"You may make at most {args.max_decisions} decisions (one decision = "
        "50 ticks). That is a ceiling, not a target: keep playing until you "
        "win or are eliminated.\n"
        "- Read the overview before every decision; it lists your troops, "
        "max troops, gold, bordering nations and tribes, boats and diplomacy.\n"
        "- Use game_order_attack for expansion and war, game_order_build for "
        "cities/posts, the alliance tools for diplomacy, and "
        "game_end_decision to advance 50 ticks.\n"
        "- game_get_grid shows the ownership map; game_calculate_attack "
        "returns exact combat numbers for a target and slider percent.\n"
        "- Keep your plan and key numbers in game_add_note; game_get_notes "
        "reads them back after context compaction.\n"
        "- If the overview says `alive` is false you have been eliminated: "
        "stop playing, call game_close_game and report.\n"
        "- If a reply contains `stall_hint` (tiles unchanged for 5 "
        "decisions), stop repeating orders: re-read the overview and grid, "
        "pick a different target, and only use listed boat_targets.\n"
        "- Size attacks from observed troops: A >= 1.667*D pins the cheapest "
        "loss regime (D = defender troops). Never leave troops idle while "
        "there is neutral land or a beatable target.\n"
        f"{memory}\n"
        "When the game ends (winner set, or you are eliminated), call "
        "game_close_game and finish with a short report: winner, final tick, "
        "tiles, troops, decisions made, and what you learned."
    )


def copy_provider_auth(run) -> bool:
    """Reuse host OpenCode provider auth inside the isolated run.

    Returns whether auth was available. The file is copied, never logged,
    and stays under the temp runtime dir (never the repository).
    """
    source = Path.home() / ".local" / "share" / "opencode" / "auth.json"
    if not source.is_file():
        return False
    dest = run.xdg_data / "opencode" / "auth.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(source.read_bytes())
    os.chmod(dest, 0o600)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--out", default=None)
    parser.add_argument("--map", default="world")
    parser.add_argument("--nations", type=int, default=50)
    parser.add_argument("--tribes", type=int, default=400)
    parser.add_argument("--difficulty", default="hard")
    parser.add_argument("--spawn", default="")
    parser.add_argument("--game-id", default="")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-decisions", type=int, default=300)
    parser.add_argument("--timeout", type=float, default=3600.0)
    parser.add_argument(
        "--memory",
        action="append",
        default=[],
        help="markdown memory file to put in the prompt (repeatable)",
    )
    parser.add_argument("--opencode-bin", default="opencode")
    parser.add_argument(
        "--hypothesis",
        default=None,
        help="documented purpose of this game (stored in meta.json)",
    )
    parser.add_argument(
        "--local-base-url",
        default=None,
        help="OpenAI-compatible local server, e.g. http://127.0.0.1:8050/v1",
    )
    parser.add_argument(
        "--local-model",
        default="unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M",
        help="model id served by the local endpoint",
    )
    parser.add_argument(
        "--max-ticks",
        type=int,
        default=10_000,
        help="stop a game at this tick (0 disables)",
    )
    parser.add_argument(
        "--max-idle-decisions",
        type=int,
        default=20,
        help="stop a game after this many decisions with no orders (0 disables)",
    )
    parser.add_argument(
        "--require-calc",
        action="store_true",
        help="refuse a player attack unless calculate_attack ran first",
    )
    parser.add_argument(
        "--attack-guard",
        action="store_true",
        help="refuse attacks above safe_attack_percent unless acknowledged",
    )
    parser.add_argument(
        "--compact-buffer",
        type=int,
        default=None,
        help="force auto-compaction earlier: triggers at context - buffer",
    )
    parser.add_argument(
        "--standalone",
        action="store_true",
        help="run a private OpenCode server instead of the shared service",
    )
    parser.add_argument(
        "--auth",
        choices=("host", "isolated"),
        default="host",
        help="host: reuse the running OpenCode service credentials; "
        "isolated: copy auth.json into the sandbox",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )

    out = Path(args.out) if args.out else REPO_ROOT / "runs" / args.name
    out.mkdir(parents=True, exist_ok=True)
    try:
        harness_commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        harness_commit = None
    (out / "meta.json").write_text(
        json.dumps(
            {
                "harness_commit": harness_commit,
                "memory": list(args.memory),
                "map": args.map,
                "nations": args.nations,
                "tribes": args.tribes,
                "difficulty": args.difficulty,
                "game_id": args.game_id or None,
                "spawn": args.spawn or None,
                "model": args.model,
                "hypothesis": args.hypothesis,
                "kind": "cli",
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    python_bin = sys.executable
    wrapper = REPO_ROOT / "src" / "openfrontbench" / "mcp_scrub_wrapper.py"
    mcp = McpServerSpec(
        name="game",
        command=(python_bin, str(wrapper)),
        cwd=str(REPO_ROOT),
        environment={
            "OPENFRONT_RECORD_DIR": str(out.resolve()),
            "OPENFRONT_RUN_DIR": str(out.resolve()),
            **({"OPENFRONT_ATTACK_GUARD": "1"} if args.attack_guard else {}),
            **({"OPENFRONT_REQUIRE_CALC": "1"} if args.require_calc else {}),
            "OPENFRONT_MAX_TICKS": str(args.max_ticks),
            "OPENFRONT_MAX_IDLE_DECISIONS": str(args.max_idle_decisions),
        },
    )
    config = build_config(
        model=args.model,
        mcp=mcp,
        agent_name=AGENT_NAME,
        agent_prompt=AGENT_PROMPT,
        provider=None,
        key_env_var=None,
    )
    # v2 permission keys are per built-in tool: the wildcard alone does not
    # take the shell/file tools away from the model.
    restricted = {
        "*": "deny",
        "game_*": "allow",
        "bash": "deny",
        "read": "deny",
        "edit": "deny",
        "write": "deny",
        "webfetch": "deny",
        "websearch": "deny",
        "task": "deny",
    }
    config["permission"] = dict(restricted)
    # Meta's platform serves Muse Ember through an OpenAI-compatible API.
    # The key lives in the gitignored .env.local and is only referenced as
    # {env:MUSE_API_KEY} in the config - never written into a run.
    dotenv = (
        parse_dotenv((REPO_ROOT / ".env.local").read_text(encoding="utf-8"))
        if (REPO_ROOT / ".env.local").is_file()
        else {}
    )
    meta_key = dotenv.get("MUSE_API_KEY")
    local_url = args.local_base_url
    if local_url:
        providers = config.setdefault("providers", {})
        providers["local"] = {
            "package": "@opencode/ai/providers/openai-compatible",
            "name": "Local",
            "settings": {
                "baseURL": local_url,
                "apiKey": "{env:LOCAL_API_KEY}",
            },
            "models": {
                args.local_model: {
                    "name": f"Local {args.local_model}",
                    "type": "chat",
                    "capabilities": {
                        "tools": True,
                        "input": ["text"],
                        "output": ["text"],
                    },
                    "limit": {"context": 1048576, "output": 32768},
                }
            },
        }
    if meta_key:
        providers = config.setdefault("providers", {})
        providers["meta"] = {
            "package": "@opencode/ai/providers/openai-compatible",
            "name": "Meta",
            "settings": {
                "baseURL": "https://api.meta.ai/v1",
                "apiKey": "{env:MUSE_API_KEY}",
            },
            "models": {
                "muse-ember-1.1": {
                    "name": "Muse Ember 1.1 (Meta)",
                    "type": "chat",
                    "capabilities": {
                        "tools": True,
                        "input": ["text"],
                        "output": ["text"],
                    },
                    "limit": {"context": 1048576, "output": 524288},
                }
            },
        }
    if args.compact_buffer is not None:
        config["compaction"] = {"auto": True, "buffer": args.compact_buffer}
    for agent in config.get("agent", {}).values():
        agent["permission"] = dict(restricted)
    if "mcp" in config:
        # OpenCode v2 nests server definitions under mcp.servers.
        config["mcp"] = {"servers": config["mcp"]}
    temp_root = Path(tempfile.mkdtemp(prefix="openfront-player-"))
    run = prepare_run(temp_root / "agent", config)
    seed_models_cache(run, Path.home() / ".cache" / "opencode" / "models.json")
    if args.auth == "host":
        # Reuse the credentials of the already-authenticated OpenCode
        # service: keep the host HOME/XDG and only override the config.
        env = dict(os.environ)
        env["OPENCODE_CONFIG"] = str(run.config_file)
    else:
        if not copy_provider_auth(run):
            raise SystemExit(
                "no host OpenCode auth found; run `opencode auth login` first"
            )
        env = build_isolated_env(run=run)
    if meta_key:
        env["MUSE_API_KEY"] = meta_key
    if dotenv.get("OPENROUTER_API_KEY"):
        env["OPENROUTER_API_KEY"] = dotenv["OPENROUTER_API_KEY"]
    if local_url:
        env["LOCAL_API_KEY"] = "local"
    env["OPENCODE_DISABLE_AUTOUPDATE"] = "true"
    prompt = build_prompt(args)
    (out / "player_prompt.md").write_text(prompt, encoding="utf-8")
    argv_run = [
        args.opencode_bin,
        "run",
        "--format",
        "json",
        "--model",
        args.model,
        "--auto",
        prompt,
    ]
    if args.auth == "isolated" or args.standalone:
        # A private server avoids the shared background service and reads
        # the generated config at startup.
        argv_run.insert(2, "--standalone")
    log.info(
        "launching %s on %s (%s/%s/%s)",
        args.model,
        args.map,
        args.nations,
        args.tribes,
        args.difficulty,
    )
    t0 = time.monotonic()
    result = run_bounded(
        argv_run,
        env=env,
        cwd=run.work_dir,
        timeout_s=args.timeout,
        events_path=out / "live_events.jsonl",
    )
    summary = _summarise_events(result.stdout)
    payload = {
        "model": args.model,
        "scenario": {
            "map": args.map,
            "nations": args.nations,
            "tribes": args.tribes,
            "difficulty": args.difficulty,
            "spawn": args.spawn or None,
            "game_id": args.game_id or None,
        },
        "max_decisions": args.max_decisions,
        "duration_s": round(time.monotonic() - t0, 1),
        "returncode": result.returncode,
        "timed_out": result.timed_out,
        "summary": summary,
        "runtime_dir": str(run.root),
    }
    (out / "live_result.json").write_text(
        json.dumps(payload, indent=1), encoding="utf-8"
    )
    log.info(
        "done rc=%s timed_out=%s decisions=%s",
        result.returncode,
        result.timed_out,
        len(summary.get("decisions", [])),
    )
    print(
        json.dumps({k: payload[k] for k in ("returncode", "timed_out", "duration_s")})
    )
    return 0 if result.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
