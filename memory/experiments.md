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

## 2026-12-13 - memory A/B on plains 1v1 Medium (DeepSeek v4.1 Flash)
- v1 memory (long playbook only): lost at tick 503 after expanding at 75%
  five decisions in a row (peak 5,196 tiles, then 0 troops).
- v2 memory (+6 short STOP rules at the top + calculate_attack tool):
  **won at tick 353**, 8,426 tiles, 7 decisions. The player expanded at
  30%, checked `calculate_attack` for the nation, then attacked at 90%
  when it pinned the loss floor.
- Same model, same seed. Supports the harness thesis: concise imperative
  rules + deterministic calculators change behavior more than a long
  passive playbook.

## 2026-12-13 - plains 1v1 Hard won (DeepSeek v4.1 Flash)
- CLI+MCP player, 24 decisions, winner "Agent", 9,532 tiles. Same memory
  as the Medium win; the model kept a reserve and used calculate_attack
  before committing.

## 2026-12-13 - alternative harness survey
- Google Research **Harness²** (arXiv 2610.14224) is the closest published
  framework: it treats the harness as 8 editable components (system prompt,
  guardrails, memory, tool guidance, subagents, skills, scripts, plugins) and
  improves them by Propose-Probe-Compose recursion with an EXPERIENCE.md
  library, keeping model weights fixed. It supports OpenCode executors.
- We adopt its methodology (memory-as-library, evidence-backed edits, matched
  probes) but keep our own MCP game harness, since the game tools and replay
  evidence are domain-specific. Not installed: it targets its own benchmark
  suites and would not add game capability in the remaining window.

## 2026-12-13 - plains 1v1 Hard, second win (DeepSeek v4.1 Flash)
- 13 decisions, winner "Agent", 8,944 tiles. Hard 1v1 is now 2/2 with the
  current memory + MCP tools; still a small sample.

## 2026-12-13 - World 10 nations Easy: 60.7% of land at the decision cap
- CLI+MCP DeepSeek v4.1 Flash, seed WORLD10E. 250 decisions (tick 12,503):
  **395,634 tiles / 651,569 land = 60.7%**, 8.16M troops, no winner.
  It ran out of decision budget, not ability - the run was capped at 250.
- Context: prompt tokens 7k at the start, 63k early mean, 569k late mean,
  631k max. The model kept playing coherently at 600k+ tokens (no error or
  retry), but the cap ended the game before 80%.
- Rerun with a 400-decision cap on the same seed to test whether it converts.
- Tool mix: 250 end_decision, 97 land attacks, 52 boat attacks, 48 overviews,
  17 calculate_attack, 8 notes, 6 grids, 5 builds, 3 upgrades.

## 2026-12-13 - World 50/400 Hard baseline: eliminated at decision 25
- CLI+MCP DeepSeek v4.1 Flash, seed WORLD50H. 25 decisions (~tick 1253),
  0 tiles at the end. 27 land attacks, 4 alliance requests, 3 builds.
- Confirms the target scenario's difficulty: the human must survive a dense
  Hard neighbourhood; early wars are fatal. Next attempts should prioritise
  alliances and neutral expansion over attacking nations.

## 2026-12-13 - World 10 Easy variance: three runs, three regimes
| run | seed | decisions | outcome |
|---|---|---|---|
| cli-world-10-easy | WORLD10E | 250 | 395,634 tiles (60.7%), decision cap |
| cli-world-10-easy-c400 | WORLD10E | 400 | stuck at 150,529 from decision 121-280, ended 96,110 |
| cli-world-10-easy-b | WORLD10F | 249 | peaked 258,806 at decision 168, then dogpiled to 864 |

- The c400 run idled for ~160 decisions at max troops while spamming boat
  attacks at unlisted coordinates; the harness now returns `stall_hint`
  when tiles do not change for 5 decisions and warns on unlisted boat
  targets. Same seed will be rerun as a matched A/B.
- The b-run shows the other late-game failure: snowball to #1, then the
  dogpile. Alliances late in the game are the missing behaviour.

## 2026-12-13 - World 20 Medium: peaked 195k then eliminated (decision 259)
- CLI+MCP DeepSeek v4.1 Flash, seed WORLD20M, 300-decision cap.
- Trajectory: 68k by decision 41, 112k by 101, peak ~195,885 at 161, then
  steady decline to 0 at decision 259 (tick 12,953).
- Same late-game failure shape as World 10 Easy-b: snowball to #1, then lose
  the endgame. The new `alive` field lets the player stop once eliminated
  instead of spending the remaining budget.

## 2026-12-13 - World 30 nations + 100 tribes Hard: survived the cap
- 300 decisions (tick 15,003), 27,618 tiles, 1.02M troops, no winner.
- Small but alive at the cap - the only World/Hard run so far that was not
  eliminated.

## 2026-12-13 - World 50/400 Hard, Antarctica spawn: alive at self-stop
- Seed WORLD50J, spawn 1280,975. 122 decisions (tick 6,103), 31,993 tiles,
  max troops 2.61M, not eliminated; the player stopped itself citing an
  exhausted reasoning budget (context peaked at 365,812 prompt tokens).
- Better survival than the random-spawn baselines (dead at decisions 25/30):
  isolated spawn + two alliances + city upgrades kept it alive. It then broke
  an alliance, peaked at 40,266 tiles (top-4) and got dogpiled.
- Leaders at that tick: Indonesia ~73k, Japan ~67k, Russia ~65k.

## 2026-12-13 - custom instruction charter v1
- `memory/custom-instructions.md` v1: reserve-before-force, diplomacy
  before war, war only with an edge (A>=1.667D and D<0.4x or dogpiled),
  one front, no stalls, spend gold, endgame dogpile plan, note every 10
  decisions.
- First run with the charter: plains 1v1 Medium (seed PLAINM3) **won**,
  winner Agent, 9,021 tiles, 12 decisions. Matched with the earlier Medium
  win (2/2 for the current memory generation).

## 2026-12-13 - World 20 Medium A/B
- Attempt 1 (seed WORLD20M): peak ~195k tiles, eliminated at decision 259.
- Attempt 2 (same seed, + alive field, + endgame-plan memory): 74,802 tiles
  at decision 195, not eliminated, no winner. Different sample; survival
  improved but the tile count at the same stage does not (variance dominates).

## 2026-12-13 - FIRST WORLD WIN: World 10 Easy (seed WORLD10E)
- CLI+MCP DeepSeek v4.1 Flash: **winner Agent at decision 231**, 528,858
  tiles = 81.2% of World land, 8.89M troops.
- Matched A/B: the same seed earlier stalled at 150,529 tiles for ~160
  decisions (unlisted boat spam) and ended at 96k. The only harness change
  between them: `stall_hint` + unlisted-boat warning + the stop rule in
  memory. One sample, but a clean same-world contrast.
- Rule adherence for this run (check_rules): 1 PASS / 9 FAIL - it still
  broke reserve and boat rules; the win came from volume, not discipline.

## 2026-12-13 - charter batch results (v1/v2 memory)
| run | scenario | decisions | outcome |
|---|---|---|---|
| cli-custom-plains-1v1-medium | plains Medium | 12 | **won** (9,021 tiles) |
| cli-custom-world-10-easy | World 10 Easy | 120 | 316,950 tiles, no winner (self-stop) |
| cli-custom2-plains-1v1-hard | plains Hard | 59 | **lost** to "Fork Hotel" (798 tiles left) |
| cli-custom2-britannia-5-hard | Britannia 5 Hard | 64 | lost (0 tiles) |
- The charter does not make the agent invincible: Britannia remains 0/3 and
  the Hard 1v1 finally lost one. Rule adherence (check_rules) is the
  diagnostic to watch, not only the outcome.
- cli-custom2-world-50-400-hard (charter v2, random spawn): eliminated at
  decision 52 - better than the 25/30-decision pre-charter baselines, still
  no win. Isolated spawns remain the strongest survival lever (Antarctica
  survived to 122; Greenland 135; Australia 92).
- cli-custom-britannia-5-hard (charter v1): timed out at 2,400 s after 106
  decisions - Britannia remains unwon (0/4 attempts).

## 2026-12-13 - stripped-memory A/B on plains 1v1 Hard (seed PLAINH2)
- Full prose memory (playbook+mechanics+mistakes+charter): won, 24 decisions,
  adherence 5 PASS / 5 FAIL.
- Rules-only memory (rules.md+mechanics.md): **won**, 26 decisions, 8,268
  tiles, adherence **7 PASS / 3 FAIL** (city built, no stall, notes written;
  still 100% attacks at low reserve and one alliance break).
- Direction supported: fewer, sharper rules did not hurt the win and improved
  adherence. n=1 each; rerun on more seeds before claiming a general effect.

## 2026-12-13 - model comparison, plains 1v1 Hard (seed PLAINH2, rules memory)
| model | decisions | outcome |
|---|---|---|
| DeepSeek v4.1 Flash | 26 | **won**, 8,268 tiles |
| Muse Spark 1.3 Contributor | 30 | **won**, 8,067 tiles |
| Hy4 Flash | 11 | **lost** to "Certified Organic Hamster" |
- Both winners played long games; Hy4 Flash was eliminated early. n=1 each.
- Muse Ember 1.1 Free could not be re-tested here after the free-limit error;
  the model pool below keeps trying it with backoff.

## 2026-12-13 - World 20 Medium + 50/400 Antarctica with charter
- World 20 Medium (WORLD20N): eliminated at decision 101.
- World 50/400 Hard Antarctica spawn (WORLD50N): eliminated at decision 135
  (matches Greenland's 135; still no 50/400 win).
- Model pool started: 5 Muse slots (cycling Muse Ember 1.1 Free and Muse
  Spark 1.3 Contributor) + 5 Hy4 Flash slots, supervised by run_pool.py.

## 2026-12-13 - model pool, first batch (10 slots)
- hy4-flash (5): 1 win (plains Hard, 14 dec), one 400-decision World 10 Easy
  run reached 292,121 tiles (44.8%), three losses.
- muse-spark-1.3-contributor (2): 1 win (plains Hard, 19 dec), one World 20
  Medium ended at 2,964 tiles.
- muse-ember-1.1-free (3): one run made 0 decisions (free limit), two long
  World games were still playing when the supervisor was restarted.
- Supervisor bug: finished launcher children stayed zombies, so slots never
  freed and the pool silently stopped launching. Fixed with zombie-aware
  reaping and pid-ownership checks; the restarted pool adopted the two live
  games and relaunched the other eight.

## 2026-12-13 - 50/400 Hard diagnosis from rule reports
All 50/400 runs fail the same way, earliest deaths worst:
- R11 (reserve vs strongest neighbour): 21/26, 6/23, 17/34, 14/14, 22/23
  attacks left fewer troops than the strongest bordering neighbour.
- R1 (25% reserve): always fails; several 100% attacks at the decision
  before a collapse.
- Secondary: city built late (decision 12-15), 1 alliance break in three
  runs, boats over 5% in the Australia run, stalls in Greenland.
- Across all scored runs, R9 (calculated attack that pins the floor) is the
  one rule that separates wins from losses (82% vs 39% pass); R1/R11 are
  violated by everyone, so prose alone does not change them - only
  tool-level feedback does. The pool is now pinned to this scenario.

## 2026-12-13 - context degradation: action rate collapses as context grows
Tool calls per 100 decisions (non-end_decision) and mean prompt tokens:
| run | dec 0-99 | 100-199 | 200-299 | 300-399 |
|---|---|---|---|---|
| world-10-easy-c400 | 109 calls / 99k tok | 42 / 223k | 15 / 280k | 2 / 302k |
| world-10-easy-b | 157 / 133k | 79 / 375k | 20 / 519k | - |
| world-20-medium | 121 / 158k | 89 / 436k | 16 / 593k | - |
| world-30-100-hard | 117 / 207k | 34 / 446k | 7 / 515k | 2 / 527k |
| pool-hy4-2 (400 dec) | 155 / 130k | 55 / 294k | 3 / 383k | 1 / 402k |
- The model does not get worse at individual calls; it makes fewer and
  fewer calls, eventually only end_decision. Late-game passivity is a
  context effect, not a strategy choice.
- Mitigations to test: earlier compaction, smaller observations, the
  scratchpad (notes survive compaction), and per-chapter prompts.

## 2026-12-13 - Meta API unblocked; Muse Ember 1.1 via Meta
- The Meta platform key now returns HTTP 200 (billing fixed). First game:
  plains 1v1 Hard, seed PLAINH2, rules memory -> **lost** to "Certified
  Organic Hamster" at decision 16, adherence 6 PASS / 4 FAIL (R1, R3, R6,
  R11 - 12/12 attacks below the strongest neighbour).
- Provider works end to end (model "meta/muse-ember-1.1", base
  https://api.meta.ai/v1); one sample is not a verdict on the model.

## 2026-12-13 - prompt-variant probe (World 50/100 Hard, Meta Muse Ember)
First probe, 3 replicates per variant, matched spawn 1280,975:
| variant | adherence (full) | adherence (first 50 dec) | mean decisions | best tiles |
|---|---|---|---|---|
| baseline | 52% | **65%** | 116 | 75,332 |
| checklist | 58% | 58% | 50.7 | 0 |
| tool-first | 56% | 62% | 89.7 | 29,138 |
- **Negative result:** the full-game adherence gain of the prompt variants is
  an artifact of dying earlier (fewer late decisions, where adherence
  collapses). In the matched first-50-decisions window the baseline is best.
  More prose rules did not help.
- Follow-up probe: a tool-level guardrail (order_attack refuses a percent
  above safe_attack_percent unless acknowledge_risk=true) vs baseline.

## 2026-12-13 - second probe: attack guardrail vs baseline (4 replicates)
- Full-game adherence 54% vs 49%, but baseline died sooner (66.8 vs 89.0
  decisions); first-50-decision adherence is 67% vs 58% (baseline better).
- Best tiles: baseline 68, guardrail 16,088 - the guardrail runs survived
  longer but did not follow rules better.
- **Conclusion after two probes:** neither extra prose nor a refusal
  guardrail reliably raises adherence in the matched window. Variance
  between runs is larger than the effect at n=3-4. Adherence is dominated
  by late-game collapse, not by prompt wording.

## 2026-12-13 - local Qwen4 35B (llama.cpp-compatible server)
- Endpoint http://127.0.0.1:8050/v1 serves unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M
  (1M context, vision, reasoning).
- 3 games in parallel on plains 1v1 Hard: ~2.5-3 min per decision; all three
  hit the 30-min timeout at 6, 9 and 11 decisions. It can play, but it is far
  too slow for long World games at this concurrency; use it for short probes
  only (or one game at a time).

## 2026-12-13 - adherence across 58 pool runs (Meta Muse Ember)
Most-failed rules: R1 reserve 56/58, R11 neighbour risk 55/58,
R6 opening builds 47/58, R9 calculated attack 47/58. Then R3 alliance
breaks 21, R5 diplomacy-first 18, R7 stalls 12, R8 notes 9.
- The four chronic failures are exactly the ones with the newest tool
  support (safe_attack_percent, neighbour numbers, build_sites/next_costs,
  calculate_attack). The next sample (pool runs after 23:10, which use all
  of them) is the test of whether tool feedback moves these rates.

## 2026-12-14 00:10 UTC - enriched end_decision: still no adherence movement
- 6 pool runs after the enriched reply (safe_attack_percent,
  strongest_neighbour_troops, troop_fill_ratio in every end_decision):
  R1 0/6, R11 0/6, R6 0/6, R9 3/6 - unchanged from the 66-run baseline.
- Cumulative negative evidence: prose variants, attack guardrail, and now
  reply-level constraint numbers all fail to move R1/R11. The model does
  not condition attack size on the reserve.
- Next lever: require a calculate_attack for a player target before
  order_attack (R9 is the one rule that correlates with winning). It
  constrains the process, not the choice.

## 2026-12-14 00:40 UTC - what separates longer-surviving target games
65 Meta Muse Ember target games: 7 survived >=100 decisions, 58 died earlier.
Per-game means (survivorship confound - longer games accumulate actions):
| intent | >=100 decisions | <100 decisions |
|---|---|---|
| attack | 107.3 | 29.4 |
| allianceRequest | 8.7 | 5.4 |
| breakAlliance | 2.0 | 0.4 |
| boat | 15.1 | 2.0 |
| build_unit | 11.9 | 3.5 |
| upgrade_structure | 3.7 | 0.1 |
- Survivors are *more active*, not more passive: more diplomacy, more
  building, more war. But all 65 ended with 0 tiles, so activity alone does
  not convert into a win. Even the longest runs still lose the late game.

## 2026-12-14 00:45 UTC - require-calc probe: noise-level, not adopted
| variant | runs | wins | adherence | first-N | mean decisions | best tiles |
|---|---|---|---|---|---|---|
| baseline | 3 | 0 | 53% | 53% | 51.7 | 69,619 |
| require-calc | 3 | 0 | 57% | 57% | 46.3 | 0 |
- +4 points adherence is inside the run-to-run spread (50-82% seen earlier),
  and require-calc survived fewer decisions and reached no tiles. Not
  adopted as a default; the variant stays in the rotation for more samples.

## 2026-12-14 - OFstats replay site as a strategy source
- https://replay.ofstats.io is an unofficial replay viewer with a JSON API:
  `GET /api/replay/<gameId>` returns a header (map, ticks, winner,
  winPercent, deaths, nukes, players) plus baked keyframes.
- The index page lists ~24 games at a time out of ~9,000 prepared. Sampling
  the index found one World FFA: 484 players, 80% win threshold, winner
  smallID 8, 11 nukes in a ~7-minute game.
- Deeper analysis needs paging the catalogue and decoding the keyframe
  stream (magic "OFRP38"); not done in this window. The header data alone is
  useful for macro questions (how real World games end, nuke usage).

## 2026-12-14 01:50 UTC - plains fixture has a spawn capacity limit
- plains (100x100, 10,000 land tiles) with 1 nation + 25 tribes failed to boot:
  "not all nations spawned" after 4 attempts. 5 tribes is used instead.
- Consequence: tribe-heavy probes must run on britannia/world, not plains.

## 2026-12-14 01:55 UTC - variant game scored: plains 1v1 Hard, 5 tribes
- Meta Muse Ember, seed INDIV09: peaked 4,320 tiles, eliminated at decision 10.
- Adherence: PASS R3/R4/R5/R7/R10; FAIL R1 (9 attacks <30% max), R6 (no city),
  R8 (no notes), R9 (1 attack without calculate_attack), R11 (8/8 attacks
  below the strongest neighbour). Same reserve/neighbour failure as always.
- Next variant launched in the freed slot: dense-FFA on Britannia 5 Hard.

## 2026-12-14 02:10 UTC - variant games scored
- absolute-troop sizing, World 10 Medium (INDIV03): eliminated at decision 46,
  peak 10,700. R1 9 attacks <30% max, R11 7/9 below the strongest neighbour.
- dense-FFA memory, Britannia 5 Hard (INDIV10): peak 27,317 tiles (strong
  growth) but eliminated at decision 45. R1 31 attacks, R11 26/30, R9 6
  attacks without calculate_attack.
- Both confirm R1/R11 as the dominant failure; neither wording fixed them.
  Replacements: a baseline control on the same R1PROBE1 world and a second
  r1-cap replicate on R1PROBE2.

## 2026-12-14 02:30 UTC - r1-cap works on the first matched world
- R1PROBE1 (Britannia 5 Hard, Meta Muse Ember), first matched comparison:
  | variant | decisions | tiles | R1 |
  |---|---|---|---|
  | baseline | 45 | 0 (eliminated) | FAIL, 29 attacks <30% max |
  | r1-postcheck | 76 | 85 | FAIL, 17 attacks |
  | **r1-cap** | **120 (cap)** | **59,010** | **PASS, 0 attacks, worst exactly 30%** |
- "Treat safe_attack_percent as a hard ceiling" is the first prompt-only change
  that fixes R1 and extends survival to the whole decision budget.
- It does not fix R11 (31/65 attacks still below the strongest neighbour).
- Replicates running: r1-cap-2 (R1PROBE2), r1-cap-3 (R1PROBE3), each with a
  paired baseline control. Fold into rules.md R1 if they repeat.

## 2026-12-14 02:35 UTC - two Britannia runs hit the 40-min timeout
- require-calc (INDIV07): 83 decisions, R1 FAIL 74 attacks, R9 FAIL 2,
  R11 34/45. Timeout, no winner.
- absolute-troop (INDIV08): 99 decisions, timeout, no winner.
- Britannia games are slow (~12 s/decision); the 2400 s timeout catches them
  mid-game. The 10k-tick cap would end them at 200 decisions naturally.
- Replacements on R1PROBE4: composed r1-cap + require-calc, and its control.

## 2026-12-14 02:40 UTC - r1-arithmetic also fixes R1 (R1PROBE1)
| variant | decisions | tiles | R1 | R11 |
|---|---|---|---|---|
| baseline | 45 | 0 | FAIL 29 | 21/26 |
| r1-postcheck | 76 | 85 | FAIL 17 | - |
| r1-cap | 120 | 59,010 | PASS 0 | 31/65 |
| **r1-arithmetic** | **120** | **72,021** | **PASS 0** | **3/18** |
- Two wordings now fix R1 on the same world. Arithmetic made far fewer
  attacks (18 vs 65) and had much better R11, but that may be caution rather
  than a rule effect. Replicate arithmetic on R1PROBE3 (next to baseline-3
  and cap-3) before choosing.

## 2026-12-14 - harness design rule: clean state, no advice
The user's rule: MCP tools and prompts present a clean representation of the
game state; the harness may not edit raw values out (except absolute ->
relative conversions) or hardcode constants, and should not inject advice.
Applied: removed safe_attack_percent, strongest-neighbour aggregates,
reserve-after blocks, gold_hint, stall_hint text, boat-target warnings,
detail=auto nation filtering and the attack guard from the tool layer. The
prompt now lists only the scenario, the exact start call, the available tools
and the stop conditions. Calculators (calculate_attack/defense), raw grids,
prices, build sites and relation/betrayals remain as state or model-invoked
tools. Variants that encoded constant rules were dropped from the rotation.

## 2026-12-14 02:50 UTC - early-compaction variant, World 10 Easy
- --compact-buffer 400000, seed INDIV05: 200 decisions (hit the 10k-tick cap),
  60,052 tiles, no winner, troops 47,806.
- Prompt tokens still peaked at 648k despite the buffer, so compaction did not
  keep the context small (it likely compacted and regrew).
- Action rate stayed high (200 attacks, 148 overviews over 200 decisions), so
  the late-game passivity seen in other runs did not happen here - but tiles
  were lower than the 395k-cap run. Not evidence of an improvement, and the
  35 rate-limit retries make it a noisy sample.

## 2026-12-14 02:55 UTC - clean-layer memory A/B: no difference
Same world (R1PROBE5, Britannia 5/60 Hard, Meta Muse Ember):
| arm | decisions | outcome | R1 | R11 |
|---|---|---|---|---|
| no memory | 35 | eliminated | FAIL 27 | 11/19 |
| rules+mechanics | 35 | eliminated | FAIL 28 | 25/25 |
- Both died at decision 35 with the same reserve failure. Under a neutral tool
  layer the rulebook memory did not change attack behaviour: R1 over-commitment
  is the model's default, not an artifact of the harness text.
- Next: compare the same world across models (Muse Spark, Hy4 Flash) to see
  whether reserve discipline is model-dependent.

## 2026-12-14 03:00 UTC - require-calc World 10 Easy (old batch, restriction since rejected)
- 200 decisions (10k-tick cap), 325,410 tiles (50% of World), 9.05M troops,
  no winner. R1 42 attacks <30% max, R11 16/112, R9 10 without a calc.
- Second-best World tile count after the 395k cap run, but no win and the
  reserve rule still fails; the require-calc restriction is not adopted.

## 2026-12-14 03:12 UTC - the 10k-tick cap interacts with World wins
- ember-world10-easy-d: 200 decisions (10k-tick cap), 91,299 tiles, no winner.
- The one World 10 Easy WIN happened at decision 231 (11.5k ticks) - after
  the 10k-tick cap would have ended it. The cap that stops stalemates also
  stops wins on World.
- Decision: keep 10k for small maps, use 20k ticks for World games (the
  --max-decisions bound still applies), so a win is reachable while
  stalemates still end.

## 2026-12-14 03:15 UTC - clean World 10 Easy: 326,919 tiles at the 10k cap
- 200 decisions, 50.2% of World, 7.6M troops, no winner.
- At 200 decisions the clean-harness samples are 60k / 91k / 327k tiles -
  huge variance, and the win threshold needs roughly 231+ decisions. The
  20k-tick cap on the recipe probe is the response.
- ember-world10-easy-c: 200 decisions (10k cap), 349,599 tiles (53.7%), 4.2M
  troops, no winner - the best 200-decision sample so far, still capped.

## 2026-12-14 04:20 UTC - Meta API instability cut a 288-decision run
- recipe-control (WORLDR1, 20k cap): ended rc=1 at decision 288 with 355,915
  tiles (54.6%) and 30.7M max troops after repeated Meta 503/504 errors
  ("Provider request failed with HTTP 503", auth service timeout). Not a
  game outcome - the provider failed.
- The 30.7M troop cap shows city stacking works when the game goes long.
- Relaunched the same control (recipe-control2) to get a complete sample.

## 2026-12-14 04:22 UTC - Meta API outage
- Repeated HTTP 503 from api.meta.ai; recipe-control2 died at 0 decisions.
- Scheduled a one-off automation (aut_272c93568001l2Mqz1gLsWfCzZ, fires
  04:47 UTC) to relaunch the WORLDR1 control as recipe-control3 rather than
  hammering the API. The recipe run itself was still live.
- Both WORLDR1 arms were then cut by the same Meta 503 outage: recipe 297
  decisions / 342,005 tiles (52.5%), control 288 / 355,915 (54.6%). No
  difference at a matched stage, and neither reached a win. Retries for both
  arms are scheduled at 04:47 UTC (aut_272c93568001l2Mqz1gLsWfCzZ,
  aut_272ccde27001TYuTv4Sij6LWVX).

## 2026-12-14 - guide mode (toggleable pre-order confirmation)
- New MCP tools: set_guide_mode(enabled), get_pending_order, confirm_order,
  discard_order, get_tile_info(x,y).
- When guide mode is on, mutating orders with a confirmation step (land
  attack, absolute-troop attack, boat landing, build incl. nukes, break
  alliance, donations) do not execute on the first call: they return
  status=confirmation-required with consequences - troops sent/left and share
  of max, defender troops/tiles, incoming on you, ally warning, gold cost and
  balance, and for nukes the target tile's owner (with an explicit warning if
  it is your own territory). confirm_order executes exactly the proposed
  order; discard_order drops it.
- Covered by an MCP test; full suite 432 passed, 1 pre-existing failure.

## 2026-12-14 11:15 UTC - guide-mode A/B (GUIDE01, Britannia 5/60 Hard)
| arm | decisions | tiles | R1 | R11 | R3 |
|---|---|---|---|---|---|
| guide on | 102 | 0 (eliminated) | FAIL 36 | 46/56 | FAIL (1 break) |
| guide off | 120 (cap) | 37,270 | FAIL 34 | 47/64 | PASS |
- Showing consequences before each order did not reduce R1/R11 violations - the model confirmed anyway - and the guided run died earlier. Tool calls and prompt tokens were similar (337 vs 371, max 265k vs 264k).
- n=1, but no support for guide mode as an adherence lever; keep it as an optional developer aid, not a default.

## 2026-12-14 11:15 UTC - WORLDR1 recipe A/B at the 10k-tick cap
| arm | decisions | tiles | max troops |
|---|---|---|---|
| recipe memory | 200 | 325,363 (49.9%) | 14.1M |
| control | 200 | 290,121 (44.5%) | 4.5M |
- The recipe arm ends +12% tiles and 3.2x the troop cap. Direction is
  positive but it is one pair, and neither can win under the 10k cap.

## 2026-12-14 11:40 UTC - tiered learning restart (one file, <600 chars, guide mode)
All six tiers on the same world (TIER01, Britannia 5/60 Hard, Meta Muse Ember).
| tier | chars | decisions | adherence full | adherence first 20 |
|---|---|---|---|---|
| 0 | 313 | 48 | 55% | **70%** |
| 1 | 369 | 96 | 45% | 60% |
| 2 | 421 | 48 | 60% | 60% |
| 3 | 480 | 44 | 60% | 60% |
| 4 | 521 | 55 | 36% | 55% |
| 5 | 577 | 78 | 36% | 60% |
- R1, R6 and R11 fail at every tier; R3/R5/R9 pass at every tier (even
  tier 0 with no rules). Adding one rule at a time did not raise adherence -
  the 313-char base is the best sample in the matched window.
- Consistent with earlier probes: prose rules do not steer this model's
  reserve/neighbour behaviour; keep the instruction file minimal.

## 2026-12-14 12:20 UTC - R1 iteration loop (guide mode + rule adjustments)
Round 1 (25%/40% opening rule, plain guide): R1 FAIL 42 / 40 attacks.
Round 2 (same rules + confirm_order requires a written reason):
- reason25: survived to the 120-decision cap but R1 FAIL 58 attacks.
- reason40: eliminated at 50 decisions, R1 FAIL 35.
Round 3 running: strongest-neighbour line in the guide consequences + a
reflective-question rule.
No adjustment has yet made R1 pass; if round 3 fails, R1 is recorded as not
fixable by prompt/guide changes for this model and the loop moves on.

## 2026-12-14 13:56 UTC - R1 loop: six formulations, none passes
Same world (TIER01), Meta Muse Ember, guide mode unless noted:
| # | rule / guide adjustment | R1 violating attacks |
|---|---|---|
| 1 | open nation attacks at 25%, top up only vs weakened defender | 42 |
| 2 | same at 40% | 40 |
| 3 | 25% + confirm_order requires a written reason | 58 (survived to cap) |
| 4 | 40% + written reason | 35 |
| 5 | reflective question + strongest neighbour in guide | 8, then 40 on replicate |
| 6 | conditional reserve (30% only while a nation borders) | 44 |
| 7 | normal attack is 20-40% | 94 |
| 8 | discard the order if you would keep fewer troops than the neighbour | 39 |
- R1 has never passed. The metric was also corrected to ignore expansion with no bordering nation, and it still fails.
- Conclusion: for this model R1 is not steerable by instruction or guide-mode adjustment. The remaining levers are a hard interface restriction (rejected by the user) or a different model.

## 2026-12-14 14:36 UTC - R6 loop: pass then fail on replicate
- TIER01: city 23, port 30 -> R6 PASS (first pass of the loop).
- TIER02: city 18, port never -> R6 FAIL.
- Stacked R6+R11 file: city 28 (just late), R11 17/17 FAIL.
- No rule has replicated yet; a third R6 sample is running on TIER03.
- Pattern across R1/R6/R11: one-run passes are noise; the model does not
  hold an instruction consistently.

## 2026-12-14 14:52 UTC - R6 is the one rule that mostly holds
- Four samples of r6-b: PASS (TIER01, city 23 / port 30), FAIL (TIER02,
  city 18 / port never), PASS (TIER03, 22 / 29), PASS (TIER01 stacked with
  the R1 rule, 19 / 30) = 3/4.
- R1 remains 0/9 formulations; R11 0/2. Map hypothesis closed: R1 also fails
  on the World map (180 attacks) where a win is known.
- Next: two target games with r6-b + guide mode to see whether the one
  followed rule helps survival in World/Hard/50/100.

## 2026-12-14 15:15 UTC - TGETR6B matched target pair: the 164 was variance
| arm (same world, same model) | decisions |
|---|---|
| r6-b | 164, then 59 |
| base control | 60 |
- The R6 rule is followed (3/4 on Britannia) but does not improve target
  survival: the matched replicate lands at the control's level. No
  attribution claimed.

## 2026-12-14 16:45 UTC - R1 mechanism: guide re-asks on low reserve
- 11 rule formulations have failed to make R1 pass (opening percentages,
  written reasons, reflective question, conditional reserve, 20-40% band,
  discard procedure, expand <= 20%, one attack per decision, half-max gate).
- New mechanism (not a rule): when a guide-mode confirmation shows the
  reserve would fall below the strongest neighbour, confirm_order returns
  status "re-confirm" with that single number instead of executing; the model
  must call confirm_order again explicitly. Still the model's decision.

## 2026-12-14 17:05 UTC - "all attacks 30%" was followed perfectly and still failed R1
- All 82 attacks were exactly 30% (the rule was obeyed 100%), yet R1 failed
  50 times, worst 5% of max at decision 84.
- Why: the reserve is a *cumulative* constraint. Attacking 30% every decision
  multiplies troops by 0.7 each time, so troops decay far below max no matter
  how small each individual attack is.
- Consequence: per-attack rules cannot enforce R1. The next test is a state
  floor: "Attack only while troops are at least 60% of max_troops."

## 2026-12-14 17:56 UTC - R1 conclusion: not fixable through the harness
- 14 rule formulations and 2 guide-mode mechanisms were tested. None made R1
  pass (zero attacks below 30% of max).
- Best single sample: floor60 with 8 violations; its direct replicate had 26.
  So even the best result is variance, not convergence.
- Diagnosis of why: the reserve is a cumulative state constraint. The model
  will obey a per-attack rule exactly (all 82 attacks at 30% once) and still
  drain the army geometrically.
- Remaining levers are outside the prompt/harness: a hard interface
  restriction (rejected by the user) or a different model (restricted to
  Meta Muse Ember). Stated plainly rather than claiming progress.
