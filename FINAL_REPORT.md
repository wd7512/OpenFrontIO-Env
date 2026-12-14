# FINAL REPORT (2026-12-14 18:30 UTC)

## Goal and outcome

Objective: win OpenFrontIO on World, Hard, against 50 nations and 400 tribes
with an LLM player (Muse Ember 1.1 Free) driving the game through MCP, and
keep improving the harness around that fixed model.

**Outcome: the target scenario is not won.** Every World/Hard/50-nation run
has been eliminated or capped; best survival is ~135 decisions, and the
latest Meta-Muse-Ember batch ended at 23-108 decisions with 0 tiles. What is
verified:

- **World 10 nations, Easy: won** - "Agent" victory at decision 231 with
  528,858 tiles = **81.2% of World land** (`runs/cli-world-10-easy-c400-r2`).
- World 10 Easy also reached 60.7% (395,634 tiles) at a 250-decision cap and
  316,950 tiles in another run.
- World 20 Medium peaked at ~195k tiles before elimination.
- Plains 1v1 wins at Easy, Medium and Hard across several models
  (DeepSeek v4.1 Flash, Muse Spark 1.3 Contributor, Hy4 Flash, Muse Ember).
- Britannia 5 nations Hard: not won (several attempts, best peak ~35.8k tiles).

## Harness improvements

The research question is how far a fixed model can be pushed by its harness.
Everything is on `research/llm-harness`:

- **Real MCP player path** (`scripts/launch_player.py`): an OpenCode CLI
  session restricted to the game MCP server, seed-addressable starts,
  provider auth reused from the host, no file/shell/web tools.
- **Observation tools**: human `max_troops`, `alive`, `neutral_border`,
  `safe_attack_percent`, `build_sites`, `next_costs` (engine cost function
  for every structure), alliance `expires_in`/`extension_requested`,
  per-nation `relation`/`betrayals`, separate `warships` (health) and
  `boats` (troops), `get_grid`, `get_map_image` (PNG for vision models),
  context-frugal `get_overview(detail=auto)`.
- **Deterministic calculators**: `calculate_attack` (density, loss floor,
  erasure cost, reserve after, strongest neighbour) and
  `calculate_defense` (incoming, counter size, affordability).
- **Context management**: `add_note`/`get_notes` scratchpad that survives
  compaction; measured context growth and action-rate collapse.
- **Guardrail (opt-in)**: `--attack-guard` refuses an attack above
  `safe_attack_percent` unless the model passes `acknowledge_risk=true`.
- **Memory**: playbook, mechanics, mistakes, rules, experiments, progress and
  per-game retros under `memory/`, versioned in git.
- **Evaluation**: prose rulebook + `check_rules.py` (R1-R11), the
  `/adherence` dashboard tab (rule x model matrix, token totals and
  per-call avg/median), the run dashboard with real client replays and live
  spectate, `analysis/run_events.py` for context degradation, and
  `harness/probe.py` for matched-seed prompt probes.
- **Pool** (`scripts/run_pool.py`): supervised 10-game cap shared with
  external launchers, model rotation, backoff, and 3 simple-adherence slots
  alongside 7 target slots.

## Evidence on what helped

| Intervention | Evidence |
|---|---|
| Stop-rule memory | same seed/model, Medium 1v1: loss -> win |
| Stall hint + boat warning | same seed: stalled 150k-tile World run -> World win |
| `alive` flag | dead runs stop burning their decision budget |
| Rules-only memory | plains Hard win with 7 PASS/3 FAIL vs 5/5 for full prose |
| Prompt-variant probe | **negative**: after controlling for game length, extra prose variants did not raise adherence (baseline 65% vs 58%/62% in the first 50 decisions) |
| Attack-guardrail probe | **negative** on adherence (67% vs 58% first-50), though guardrail runs survived longer |
| Rule adherence analysis | R9 (calculated attack pinning the loss floor) separates wins from losses (82% vs 39% pass); R1/R11 fail in nearly every run |
| R6 rule (city+port when affordable) | followed in 3 of 4 samples - the only instruction that mostly holds |
| R1 loop | **negative**: 14 formulations and 2 guide mechanisms never made R1 pass; a per-attack "always 30%" rule was obeyed exactly (82/82) and the army still drained geometrically - the reserve is a cumulative constraint |
| Map hypothesis | **closed**: R1 fails identically on Britannia worlds and the World seed where a win is known |

## Context degradation (measured)

Tool calls per 100 decisions collapse as prompt tokens grow, e.g. World 10
Easy: 109 calls at 99k tokens -> 42 at 223k -> 15 at 280k -> 2 at 302k;
World 20 Medium: 121 at 158k -> 89 at 436k -> 16 at 593k. The model does not
get worse per call - it stops making calls, eventually only advancing. That
is why the scratchpad, `detail=auto` overviews and compaction experiments
exist.

## Models used

- Orchestrator: SubQ Savant 1.4 Free.
- Evaluated players (recorded per run): Muse Ember 1.1 Free via OpenCode,
  Meta (`https://api.meta.ai/v1`) and OpenRouter; Muse Spark 1.3 Contributor;
  Hy4 Flash; DeepSeek v4.1 Flash; local Qwen4-35B-A3B (too slow: all three
  parallel games timed out at 6-11 decisions in 30 min).
- Access was intermittent: OpenCode Go weekly limit, free-model daily
  limits, and a Meta billing block that was later resolved.

## Resource usage

Disk: ~240 GB used of 926 GB (643 GB free); the repo and runs stay in
single-digit GB. RAM: 24 GB machine; the local Qwen4 model dominates wired
memory, swap stayed near its long-standing high-water mark, so concurrency
was throttled to a 10-game cap and the local games were not extended. No
runaway builds or unbounded logs were produced.

## Limitations

- The 50-nation dogpile is unsolved; survival is the bottleneck, not engine
  speed.
- Adherence does not predict wins well, and prose does not fix reserve or
  neighbour-risk violations.
- Sample sizes are small (often n=1-4); only a few A/B comparisons are
  matched, and model availability changed during the window.

## Reproduce

```bash
uv sync --dev
cd engine && npm ci && npm run build && cd ..
uv run python scripts/launch_player.py --name demo --map world \
  --nations 10 --tribes 0 --difficulty easy --game-id WORLD10E \
  --model meta/muse-ember-1.1 --standalone --memory memory/rules.md
uv run python scripts/check_rules.py --run runs/demo
uv run python scripts/serve_dashboard.py --port 8787
```
