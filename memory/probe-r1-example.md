# R1 WORKED EXAMPLE

A correct decision, step by step:

> You have 500,000 troops, max 1,000,000, gold 200,000. The strongest bordering
> nation has 320,000 troops and is not an ally. A tribe borders you with
> 40,000 troops.
>
> floor = max(0.3 * 1,000,000, 320,000) = 320,000.
> safe_attack_percent = (500,000 - 320,000) / 500,000 = 36%.
>
> - Tribe (D=40,000): opener = 1.667*40,000 = 66,680. 36% of 500,000 =
>   180,000 >= 66,680 -> attack the tribe at 36%.
> - The nation (D=320,000): opener = 533,000 > 180,000. You cannot pin it
>   without going below the floor -> do NOT attack. Request an alliance or
>   wait until it is attacked by someone else.

Do this arithmetic for every attack. The percent is of *current* troops, so
recompute it every time troops change.
