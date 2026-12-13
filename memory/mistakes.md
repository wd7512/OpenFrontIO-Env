# Recurring mistakes (observed in real runs)

- **Passive turtle loses.** Sitting at fixed tiles while nations snowball ends
  in a dogpile: a 16k-tile/1.8M-troop state was erased in a few hundred ticks
  once bigger nations decided to eat it.
- **Starting a war at parity is suicide.** Runs that attacked a Hard nation
  roughly as strong as themselves collapsed from ~20k tiles to 0 within
  ~1,500 ticks.
- **Alliances lapse.** Nations drop alliances when they are not renewed;
  re-extend before expiry and re-request with neighbours.
- **A counter at any price feeds the attacker.** Only counter when
  `A >= incoming + 1.667 * attacker troops` is affordable; otherwise retreat
  pushes, keep the reserve and post.
- **Idle decisions are lost growth.** During the spawn phase the human cannot
  act; after it, expansion and tribe farming should start immediately.
- **Don't judge a policy by kills.** The metric is land; density-ascending
  targets maximize land per troop.
- **2026-12-13, plains 1v1 Medium (DeepSeek v4.1 Flash): loss.** Expanded at
  75% five decisions in a row, hit a 5,196-tile peak but fell to 0 troops and
  was eliminated by tick 503. The bordering nation was never allied. Over-
  expansion with no reserve is the single most repeated failure.
- **2026-12-13, Britannia 5 nations Hard: loss.** Peaked at 18,800 tiles
  (tick 1,553) then was worn down and eliminated by tick 2,253. Five Hard
  neighbours must be split diplomatically; fighting them all at once loses.
- **2026-12-13, Britannia 5 nations Hard retry: loss after an alliance break.**
  Grew to 35,834 tiles (tick 2,153), broke alliance with nation-2, then
  collapsed to 0 by tick 3,103. Breaking an alliance to attack a peer opens
  the dogpile; keep allies and only strike players already losing.
- **2026-12-13, World 50/100 Meta Ember, 108 decisions: decline not collapse.**
  21,780 tiles at decision 61, then 17,907 -> 7,245 -> 2,645 -> 0 while the
  player fought one nation with acknowledge_risk overrides and noted
  "City 98 LOST". Losing cities cut max troops from ~1.8M to ~0.3M.
