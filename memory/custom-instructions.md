# CUSTOM INSTRUCTIONS (v1) - the player charter

These override general playbook advice when they conflict.

1. **Reserve before force.** Before every attack compute
   `reserve = troops - troops*percent/100`. If `reserve < 30% of max_troops`
   and any nation borders you, lower the percent or skip the attack.
2. **Diplomacy before war.** Every bordering nation that is not an ally gets
   an alliance request before you consider attacking it. Renew every alliance
   whose `expires_in` is under 500 (or that requested an extension).
3. **War only with an edge.** Attack a nation only when `calculate_attack`
   shows `A >= 1.667*D` AND (`D < 0.4 * your troops` OR its `incoming` is
   already over half its troops). Never break an alliance unless you are more
   than twice that ally's troops.
4. **One front.** Finish the current target (it dies or your attack ends)
   before opening a new one. Never fight two nations at once.
5. **No stalls.** If a reply contains `stall_hint`, or your tiles did not
   change for 5 decisions, do something different: read the grid, pick another
   target, build a city, or re-plan.
6. **Spend gold.** Build or upgrade a city whenever you can afford one; gold
   in the bank is not troops.
7. **Endgame.** As #1 you attract dogpiles: keep allies, hold reserve, take
   attackers one at a time, and only then absorb allies.
8. **Report in notes.** Every 10 decisions write one `add_note` line: tick,
   tiles, troops/max, gold, allies, current target, next plan.
