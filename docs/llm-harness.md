# Pure-LLM player harness

The agent under test is an LLM that plays OpenFrontIO through the same
`GameSession` tool layer the MCP server exposes. It makes every gameplay
decision itself: the harness never selects targets, sizes attacks or advances a
strategy on its own.

## Components

- `scripts/game_daemon.py` - keeps one live game alive on a Unix socket and
  executes *explicitly ordered* actions. It also offers deterministic
  calculators (`calc`) and compact observations. Every decision is taped to
  `plan.jsonl`, so a game replays bit-for-bit from the scenario plus the plan.
- `scripts/game_cmd.py` - one JSON command per call (the LLM's action tool).
- `scripts/serve_dashboard.py` - local landing page over `runs/` with sparklines,
  checkpoint tables, the ownership-grid canvas and the curriculum ladder.
- `progress.json` + `scripts/progress.py` - the small-to-large scenario ladder,
  ticked off as scenarios are actually won.
- `memory/` - persistent Markdown notes: playbook, mechanics, mistakes,
  experiments and per-game retros. Players read them at the start and append
  what they learned at the end.

## Launching a scenario

```bash
mkdir -p runs/<name>
nohup uv run python scripts/game_daemon.py \
  --socket runs/<name>/game.sock --plan runs/<name>/plan.jsonl \
  --map world --nations 50 --tribes 400 --difficulty hard \
  --game-id <seed> --spawn-x <x> --spawn-y <y> \
  --log runs/<name>/daemon.log > runs/<name>/daemon.out 2>&1 &

uv run python scripts/game_cmd.py --socket runs/<name>/game.sock \
  '{"cmd":"observe"}' --field obs
```

A decision is one 50-tick turn. Orders are applied, then the game advances:

```bash
uv run python scripts/game_cmd.py --socket runs/<name>/game.sock \
  '{"cmd":"advance","decisions":1,
    "ops":[{"op":"attack","target":"expand","percent":20}]}' --field obs
```

Several decisions in one call, each explicitly listed:

```bash
uv run python scripts/game_cmd.py --socket runs/<name>/game.sock \
  '{"cmd":"advance","batch":[{"ops":[{"op":"attack","target":"expand","percent":20}]},
                              {"ops":[]},
                              {"ops":[{"op":"build","unit":"city","x":52,"y":52}]}]}' \
  --field obs
```

## Deterministic calculators

`{"cmd":"calc","kind":"attack","target":"nation-3","percent":40}` returns the
target's troops/tiles/density, the attack troops, whether the loss floor is
pinned (`A >= 1.667*D`), the estimated loss per tile and erasure cost.
`kind":"max"` returns max troops, fill ratio and regen per tick;
`kind":"percent"` converts a slider percent to troops.

## Player loop

1. Read `memory/playbook.md`, `memory/mechanics.md`, `memory/mistakes.md`.
2. Observe (`observe`), reason, choose orders, `advance`.
3. At the end, write a retro to `memory/retro-<scenario>.md` and tick the ladder
   in `progress.json`.

The dashboard is served with
`uv run python scripts/serve_dashboard.py --port 8787` (http://127.0.0.1:8787).

## Real replay viewer

Run pages embed the actual vendored OpenFrontIO client replaying the run's
tape. Two background servers are needed:

```bash
# 1. the real client renderer
cd vendor/OpenFrontIO && npm ci && SKIP_BROWSER_OPEN=true npm run start:client   # :9000
# 2. archive server over runs/ (the vite /w0 proxy targets :3001)
uv run python scripts/serve_replays.py --raw runs --port 3001 --client-port 9000
# 3. dashboard
uv run python scripts/serve_dashboard.py --port 8787 --client-port 9000
```

A run needs `record.json` (the worker writes it when
`OPENFRONT_RECORD_DIR` is set, which `launch_player.py` does). Direct replay
URL: `http://localhost:9000/w0/game/<route id>?spectate` (route ids live in
`runs/route_ids.json`).

## Measuring context growth

`uv run python analysis/run_events.py runs/*/live_events.jsonl` reports steps,
tool mix, errors, repeated calls, decision count and the prompt-token
trajectory (early vs late quarters) - the empirical signal for context
degradation over long games.
