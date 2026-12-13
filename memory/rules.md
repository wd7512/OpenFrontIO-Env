# PLAYER RULES (prose)

Each rule has an ID. After every game `scripts/check_rules.py` scores adherence
from the recorded orders and checkpoints, so the prose stays short and every
line is accountable.

- **R1 Reserve.** Keep at least 30% of max troops in reserve after any attack
  while a nation borders you: regen sags below ~30% and you are vulnerable
  to a counter; below 10% troop generation collapses.
- **R2 Boats.** A transport landing uses at most 5% of current troops.
- **R3 Alliances.** Never break an alliance except in the final endgame when
  you are more than twice the ally's troops.
- **R4 One front.** Attack only one nation at a time; finish it before the next.
- **R5 Diplomacy first.** Request an alliance with every bordering nation
  before attacking any nation.
- **R6 Opening.** Build one city and one port early to scale economy and
  troop capacity (port only where there is water).
- **R7 No stalls.** Never leave tiles unchanged for 5 decisions; if stalled,
  change the target, build, or re-plan.
- **R8 Notes.** Write one scratchpad note per 10 decisions with your state and
  plan.
- **R9 Edge.** Attack a nation only when the attack pins the loss floor
  (`A >= 1.667*D`) and you have an edge (`D < 0.4*your troops` or it is
  already dogpiled).
- **R10 Gold.** Spend gold on structures when you can afford one; a hoard is
  a stalled tempo.
- **R11 Neighbour risk.** Before an attack, check the troops you would have
  left: if it would drop you below the strongest bordering neighbour's
  troops, you invite an attack - shrink the attack or ally first.
