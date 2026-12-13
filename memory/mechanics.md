# OpenFrontIO mechanics (verified from the pinned engine)

- World map: 2000x1000, **651,569 land tiles**. FFA win = own **80% of land**
  (`percentageTilesOwnedToWin`, base 80) or be the largest when the 170-minute
  hard limit fires. One decision = 50 ticks = 5 s of game time.
- Troop cap: `max = 2*(tiles^0.6*1000 + 50000) + 250000*city_levels`
  (humans get the full value; tribes 1/3; Hard nations 1.0x).
- Regen: `(10 + troops^0.73/4) * (1 - troops/max)` per tick. Low troops
  relative to max regen fastest - spending is not wasted.
- Attack slider: `troops = attackRatio * current troops`; every order is a
  percent of *current* troops (1-100).
- Defence is your troops: an incoming attack is cancelled 1:1 by your counter
  and the surplus decides the push. Spending troops on attacks therefore
  lowers your defence directly - keep a reserve.
- Neutral expansion cost: ~16.5 troops/tile plains, 20 highland, 25 mountain,
  plus attacker loss `mag/5` per tile (mag 80/100/120).
- Player combat per tile: `0.36*mag*clamp(D/A,0.6,2) + 0.0052*mag*(D/T)`.
  Pinning the loss floor needs `A >= 1.667 * D` (D = defender troops).
- Cities: cost `min(1M, 2^n * 125k)` gold, +250k max troops per level.
- Ports need a coastal owned tile; `build_sites` in the overview lists valid
  coordinates for city/port/defense-post/missile-silo so you never guess.
- Alliances expire; both sides must agree to extend
  (`alliance_extend`). `expires_in` and `extension_requested` are in the
  observation.
- Attacking a player costs relation and makes a permanent front; alliances
  are cheaper than wars.
- Defense posts multiply attacker losses ~5x inside their radius.
- Tribes are bots: 1/3 max troops, half regen, accept alliances freely.
- Relation to each nation is Hostile/Distrustful/Neutral/Friendly; a nation
  that has betrayed alliances (betrayals > 0) fights at a debuff, so it is a
  better target at equal troop counts.

## World map specifics
- 2000x1000, 651,569 land tiles, 80% win bar = 521,255 tiles.
- Big separated landmasses (Americas, Eurasia+Africa, Australia,
  Antarctica, islands): a land war cannot cross water - boats are required
  to reach another continent, and boat_targets in the overview lists
  reachable coasts.
- 50 nations spawn across the map; the strongest snowball by eating tribes
  and weaker neighbours. Alliances are geographic: your neighbours are the
  only players that can attack you by land.
- The 400 tribes are usually gone by ~tick 2000: the early race for tribal
  land decides who snowballs.
- A full game can run to the 170-minute hard limit (1,020,000 ticks), so
  long-run survival and economy matter as much as the opening.

## Endgame mechanic: cities are the troop cap
- `max = 2*(tiles^0.6*1000 + 50000) + 250000*city_levels`. Losing a city
  drops max troops immediately; a lost city cluster starts a death spiral
  (lower max -> lower regen -> fewer troops -> lose more tiles).
- The overview's `units` list has every city's (x, y, level): defend them
  like the win condition, because they are.
