# R1 HARD CAP - safe_attack_percent is the ceiling

Every observation contains `safe_attack_percent`, computed from a 30% reserve
and the strongest bordering neighbour's troops.

**Treat it as a hard ceiling for every attack, including expansion.**

- If you want to attack and the percent you need is above the ceiling, you
  cannot attack now. Instead: request an alliance with that neighbour, farm a
  tribe, build a city, or wait one decision for troops to regenerate.
- Re-read the ceiling after every decision - it moves as your troops and the
  neighbours' troops change.
- Attacking above the ceiling is how games are lost: the counter arrives when
  you have nothing left to absorb it.
