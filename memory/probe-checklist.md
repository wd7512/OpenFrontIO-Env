# ATTACK CHECKLIST (answer before every attack)

Before you call order_attack, state in one short line:

1. target and its troops D (from the overview or calculate_attack)
2. troops you will send A and the slider percent
3. reserve left = your troops - A, as a fraction of max
4. strongest bordering neighbour troops N

Send only if reserve >= 25% of max AND reserve >= N. Otherwise lower the
percent, ally, or skip. Never send 100% while a nation borders you.
