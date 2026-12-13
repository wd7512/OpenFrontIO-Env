# CUSTOM INSTRUCTIONS (v2) - the player charter

These override the general playbook when they conflict.

## Troops and economy
- **Keep baseline troop capacity above 30% of max at all times.** Troop
  generation scales with current troops, so a low army regenerates slowly;
  dropping below 10% is fatal and takes a long time to recover from.
- **Opening: build one city and one port first.** They fund both economy and
  troop capacity - economy wins in the long term.
- Spend gold steadily on structures; a hoard is a stalled tempo.
- Watch the global leaderboard for two numbers: **gold generated per minute**
  and **total troop capacity**. If you are falling behind, focus gold
  generation - gold buys structures, and structures buy more gold or more
  troop capacity.
- **Ports over factories in general**, but a couple of factories is useful.

## Boats and warships
- **Boats are transports** - they carry a landing. When boating somewhere use
  **under 5% of total troop capacity**: boats can be shot down by enemy
  warships.
- **Warships own the sea** - they steal enemy trade ships and defend against
  (or attack) transport boats. In the overview, `boats` are your landings
  and `warships` are your sea-control fleet.
- If many enemy trade ships pass through your area, build a **warship**.
- If you are on an island and need to protect against incoming invasions,
  build a **warship**.

## Nukes
- When nuking, aim at key structures; scan for **3+ builds** that one nuke
  can hit.

## Diplomacy
- **In almost all cases never break an alliance.** Breaking gives a strong
  defence debuff and leaves you vulnerable to attack.
- If an enemy has a **betrayal debuff**, it is easier to attack - you have the
  advantage even at equal troop count.
- Every bordering nation that is not an ally gets an alliance request before
  you consider attacking it. Renew alliances before `expires_in` runs out.

## Combat
- **Fight one opponent at a time.** Finish the current target before opening
  another front.
- Attack a nation only with an edge: `calculate_attack` shows
  `A >= 1.667*D`, and either `D < 0.4 * your troops` or it is already
  dogpiled.
- **Neighbour risk.** Before an attack, check the troops you would have
  left: if it would drop you below the strongest bordering neighbour's
  troops, shrink the attack or ally first.
- If a reply contains `stall_hint`, or your tiles did not change for 5
  decisions, do something different: read the grid, pick another target,
  build, or re-plan.

## Notes
- Every 10 decisions write one `add_note` line: tick, tiles, troops/max,
  gold, allies, current target, next plan.
