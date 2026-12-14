# R1 POST-CHECK - no two big attacks in a row

Every `order_attack` reply contains `reserve_after` (troops and fraction of
max) and, for player targets, `strongest_neighbour_troops`.

After any attack:

1. If `reserve_after.fraction_of_max < 0.30` **or** `reserve_after.troops <
   strongest_neighbour_troops`, your very next order must be defensive:
   no attack, no boat. Use it to build a structure, request an alliance, or
   simply advance one decision to regenerate.
2. Only after the reserve is back above the floor do you attack again.
3. If you are under attack and the reserve is below the floor, counter only
   with the size `calculate_defense` reports as affordable - otherwise hold
   and ally.
