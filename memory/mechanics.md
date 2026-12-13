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
- Neutral expansion cost: ~16.5 troops/tile plains, 20 highland, 25 mountain,
  plus attacker loss `mag/5` per tile (mag 80/100/120).
- Player combat per tile: `0.36*mag*clamp(D/A,0.6,2) + 0.0052*mag*(D/T)`.
  Pinning the loss floor needs `A >= 1.667 * D` (D = defender troops).
- Cities: cost `min(1M, 2^n * 125k)` gold, +250k max troops per level.
- Alliances expire; both sides must agree to extend
  (`alliance_extend`). `expires_in` and `extension_requested` are in the
  observation.
- Attacking a player costs relation and makes a permanent front; alliances
  are cheaper than wars.
- Defense posts multiply attacker losses ~5x inside their radius.
- Tribes are bots: 1/3 max troops, half regen, accept alliances freely.
