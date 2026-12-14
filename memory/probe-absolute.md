# ABSOLUTE TROOP SIZING

For every attack on a player, use `order_attack_troops` (an absolute troop
number), not `order_attack` (a percent):

1. Read D = the defender's troops and N = the strongest bordering neighbour.
2. Decide the force in troops: A >= 1.667 * D to pin the loss floor, and
   never more than `your troops - max(30% of max, N)`.
3. Send A (or the largest allowed if A is unaffordable) and check the reply's
   `reserve_after`; if it is below the floor, do not repeat the order.

Percent sliders hide the reserve arithmetic; absolute troops make it visible.
