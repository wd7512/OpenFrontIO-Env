# R1 ARITHMETIC SELF-CHECK

Before every `order_attack`, write this line in your reasoning (and keep it
short in the tool call comment):

`reserve = troops - troops*percent/100 = ___ ; floor = max(0.3*max_troops, strongest_neighbour_troops) = ___ ; reserve >= floor ?`

- If the answer is no, lower the percent to
  `floor / troops * 100` (rounded down) or skip the attack.
- The overview and every end_decision reply already contain
  `safe_attack_percent`, `strongest_neighbour_troops` and `max_troops` -
  just compare against `safe_attack_percent` and never exceed it.
- Exception: none. If you need more troops than the safe percent allows,
  ally with the neighbour or wait for it to be attacked first.
