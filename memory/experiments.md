# Experiment log

## 2026-12-13 - model access check
- Muse Ember 1.1 Free is available locally in OpenCode:
  `opencode-go/muse-ember-1.1-free` (also `opencode/muse-ember-1.1-free`),
  confirmed with `opencode models`.
- OpenRouter also serves it as `meta/muse-ember-1.1:free` (free, 1M context,
  tool calling). No `OPENROUTER_API_KEY` exists in this environment, so the
  local OpenCode provider is the path used here.
- The orchestrator (this session) runs on SubQ Savant 1.4 Free; the evaluated
  player and coding subagents are launched on Muse Ember 1.1 Free.

## 2026-12-13 - deterministic-policy detour (rejected direction)
- An in-engine autopilot and a parameterised "governor" were tried before the
  research direction was clarified. Results on World/Hard/50 nations/400
  tribes (full map): turtle play survives to ~tick 10k at best and dies by
  ~25k; aggressive hunting dies faster. In-engine `evolve_me` policy died at
  tick 4.4k. These runs are kept on disk under `runs/` for evidence.
- Decision: this direction is out of scope now. The agent under test is a pure
  LLM player making every decision through the game tools.

## 2026-12-13 - harness facts
- World map: 2000x1000, 651,569 land tiles, 80% win bar = 521,255 tiles.
- One decision = 50 ticks; engine cost ~0.11-0.15 s per decision on a
  World/Hard/50/400 game, so simulation speed is not the bottleneck.
- The 400 tribes are gone by ~tick 2000; nations snowball and the strongest
  nation reached ~70k tiles by tick 5000 in one probe.
