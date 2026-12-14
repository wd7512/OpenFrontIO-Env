# Progress and next steps

Updated: 2026-12-13 ~14:10 UTC.

## Where we are
- Harness: pure-LLM player runs through the real OpenCode CLI + game MCP
  server (`scripts/launch_player.py`). No in-engine policy, no governor.
- Ladder: plains 1v1 Easy won twice:
  - Muse Ember 1.1 Free subagent: 13 decisions, tick 653, 9,695 tiles.
  - CLI+MCP DeepSeek v4.1 Flash: 8 decisions, tick 403, 8,436 tiles (84%).
- Medium 1v1 in flight; Hard next; then small World scenarios.
- Dashboard: http://127.0.0.1:8787 (runs, checkpoints, maps, curriculum).

## Model access (checked 2026-12-13)
- Muse Ember 1.1 Free exists locally (`opencode-go/muse-ember-1.1-free`,
  `opencode/muse-ember-1.1-free`) and on OpenRouter
  (`meta/muse-ember-1.1:free`).
- It is currently rate-limited in this environment (free usage limit, retry
  ~10h). Per the user's direction, runs fall back to
  `opencode-go/deepseek-v4.1-flash`. Record the model on every result; never
  silently swap it.

## Harness facts learned
- OpenCode v2.4.1: MCP config is `mcp.servers`; `--pure` no longer exists;
  `--standalone` gives a private server that actually reads the generated
  config; the shared service ignores `OPENCODE_CONFIG`.
- `agent` config works in a standalone session, but the wildcard permission
  does not remove built-in tools - deny bash/read/edit/write explicitly.
- The player needs `--standalone` for MCP tools to load; opencode-go auth
  from the host `auth.json` works for DeepSeek v4.1 Flash.

## Next
1. Finish Medium and Hard 1v1, tick the ladder.
2. World 10 nations Easy -> 20 Medium -> 30+100 Hard.
3. Coach memory after each game (fold the player's report into
   `memory/playbook.md` / `mistakes.md`) and measure whether the next game
   improves.
4. Context-degradation experiment: same scenario, different decision caps,
   compare tiles/troops at matched ticks; try a player-maintained running
   summary.
5. Keep commits small and pushed on `research/llm-harness`.

## 2026-12-13 20:10 UTC - model access blocked
- OpenCode Go weekly limit reached (resets ~00:05 UTC, before the deadline).
- All `opencode/*-free` models: "Free usage limit reached" (tested muse-ember
  and hy4-flash).
- Meta platform key (MUSE_API_KEY in gitignored .env.local) authenticates -
  GET https://api.meta.ai/v1/models returns 200 including muse-ember-1.1 -
  but inference returns HTTP 402 "Billing verification failed" for team
  2204757643790737. The user must resolve billing at
  https://dev.meta.ai/billing/?team_id=2204757643790737.
- launch_player now supports the Meta OpenAI-compatible provider
  (model "meta/muse-ember-1.1"); it works as soon as billing is fixed.
- The pool keeps retrying with backoff and resumes when a limit resets.

## 2026-12-14 - model policy (user-set)
- ONE model only: `meta/muse-ember-1.1` through the Meta API route
  (https://api.meta.ai/v1, key in gitignored .env.local).
- Do nothing with the OpenCode route (`opencode-go/*`, `opencode/*`); no
  Muse Spark, no Hy4 Flash, no other models.

## 2026-12-14 - tick cap policy (user-set)
- 20k ticks was too long; World games use the 10k-tick cap (200 decisions)
  like everything else. This knowingly makes an 80% World win unreachable
  (the one win needed 11.5k ticks); the cap is for bounded, comparable runs.
