# FINAL REPORT (draft - updated through 2026-12-13 22:00 UTC)

## Goal and outcome

Objective: win OpenFrontIO on World, Hard, against 50 nations and 400 tribes
with an LLM player (Muse Ember 1.1 Free) driving the game through MCP.

**Outcome so far: the target scenario is not won.** Every World/Hard/50-nation
run has been eliminated (best survival ~135 decisions) or capped. What *is*
verified:

- **World 10 nations, Easy: won** - "Agent" victory at decision 231 with
  528,858 tiles = **81.2% of World land** (`runs/cli-world-10-easy-c400-r2`).
- World 10 Easy also reached 60.7% (395,634 tiles) at a decision cap and
  316,950 tiles in another run.
- Plains 1v1 wins at Easy, Medium and Hard across several models
  (DeepSeek v4.1 Flash, Muse Spark 1.3 Contributor, Hy4 Flash, Muse Ember).

## What was built (harness improvements)

The research question is how far a fixed model can be pushed by its harness.
Changes, all on `research/llm-harness`:

- **Real MCP player path**: OpenCode CLI session restricted to the game MCP
  server (`scripts/launch_player.py`), seed-addressable starts, host provider
  auth, no file/shell/web tools.
- **Observation tools**: human `max_troops`, `alive`, `neutral_border`,
  `safe_attack_percent`, `build_sites` (coastal port coordinates), alliance
  `expires_in`/`extension_requested`, per-nation `relation`/`betrayals`,
  separate `warships` (health) and `boats` (troops), `get_grid`,
  `get_map_image` (real PNG for vision models).
- **Deterministic calculators**: `calculate_attack` (density, loss floor,
  erasure cost, reserve after) and `calculate_defense` (incoming, counter
  size, affordability).
- **Context management**: `add_note`/`get_notes` scratchpad that survives
  compaction; measured context growth and action-rate collapse are recorded.
- **Memory**: playbook, mechanics, mistakes, rules, experiments, progress and
  per-game retros in `memory/`, versioned in git.
- **Evaluation**: prose rulebook + `scripts/check_rules.py` adherence scores,
  the `/adherence` dashboard tab (rule x model matrix, token usage, overall
  adherence), the run dashboard with real client replays and live spectate,
  and `harness/probe.py` for matched-seed prompt probes.

## Evidence on what helped

| Intervention | Evidence |
|---|---|
| Stop-rule memory | same seed/model, Medium 1v1: loss -> win |
| Stall hint + boat warning | same seed: stalled 150k-tile World run -> World win |
| `alive` flag | dead runs stop burning their decision budget |
| Rules-only memory | plains Hard win with 7 PASS/3 FAIL vs 5/5 for full prose |
| Prompt-variant probe | **negative**: after controlling for game length, extra prose variants did not raise adherence (baseline 65% vs 58%/62% in the first 50 decisions) |
| Rule adherence analysis | R9 (calculated attack pinning the loss floor) separates wins from losses (82% vs 39%); R1/R11 fail in nearly every run |

## Models used

- Orchestrator: SubQ Savant 1.4 Free.
- Evaluated players (documented per run): Muse Ember 1.1 Free via OpenCode,
  Meta (`https://api.meta.ai/v1`) and OpenRouter; Muse Spark 1.3 Contributor;
  Hy4 Flash; DeepSeek v4.1 Flash.
- Access was intermittent: OpenCode Go weekly limit, free-model daily limits,
  and a Meta billing block that was later resolved.

## Resource usage

Disk: ~200 GB used of 926 GB at the repo volume, ~690 GB free; the repo and
runs stay in single-digit GB. RAM: 24 GB machine; 10 parallel game sessions
were the cap, swap had pre-existing high usage, so concurrency was throttled
when needed. No runaway builds or unbounded logs were produced.

## Limitations

- The 50-nation dogpile is unsolved; survival is the bottleneck, not engine
  speed.
- Adherence does not predict wins well, and most rule violations (reserve,
  neighbour risk) are not fixed by prose.
- Sample sizes are small (often n=1-4); only a few A/B comparisons are
  matched.
- Muse Ember availability changed during the window, so model comparisons
  are not all on the same model.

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
