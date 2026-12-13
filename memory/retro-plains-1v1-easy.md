# Retro — plains 1v1 Easy (live game, PLAINS01)

- Result: **win** ("Agent"). Final: decision 13, tick 653, 9,695 tiles, 159,924 troops (max 593,127), 65,100 gold. Enemy left with 305 tiles / 11,525 troops but the 80% land threshold was crossed in one attack.

## What worked
- Immediate neutral expansion: 25% on decision 1, then 40% for decisions 2–6. Tiles went 52 → 6,770 and max troops 121k → 498k while the Easy nation only reached 2,629 tiles / 29,475 troops. Snowballing max/regen early mattered more than holding reserve.
- Final attack sized with `calc`: 70% = ~250k troops vs enemy 146,925 troops, satisfying A ≥ 1.667×D (244,924) and pinning the loss floor. It captured ~2,368 tiles in a single 50-tick decision.

## What failed / waste
- Decisions 8–12 were wasted `expand` orders: tiles stuck at 7,327 while troops hoarded to 358k and enemy density rose to ~55 troops/tile (29k → 147k troops), making erasure more expensive per tile. The prompt's "200×200" assumption was wrong for the effective land total — us + enemy = exactly 10,000 tiles, i.e. no neutral land remained from decision 7 on. Should have checked the grid / total-tile saturation earlier and attacked at decision 6–7, when enemy density was ~11/tile (~29 troops/tile loss vs ~40 at the end) and a cheaper kill was available.
- Gold was never spent (65k hoarded; +5,000/decision regardless). A city (125k) was never reached before the win, so it was irrelevant here — but on a longer game, sitting on gold near the threshold should trigger a city build to raise max troops.
- Letting troops sit at 69% of max slowed regen (factor 1 − troops/max ≈ 0.31); spending earlier (attacking instead of idle expands) would have kept regen higher.

## Lessons
1. Verify total land early (grid + own+enemy tiles): once owned+enemy = map total, `expand` is a no-op — switch to war immediately.
2. Attack a stalled Easy nation while its density is still low; every idle decision lets it densify and raises your per-tile loss.
3. The 1.667×D opener via `calc` works as advertised: one pinned push erased most of a 2,673-tile nation in 50 ticks.
4. Early aggressive neutral expansion (40–50% sliders) snowballs max troops faster than the Easy AI can match — race for empty land first, but only while empty land exists.
