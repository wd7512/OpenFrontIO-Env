# OPENFRONT
Win: own 80% of land, or be largest when time ends. 1 decision = 50 ticks.
Tools: get_overview, get_grid, get_map_image, calculate_attack/defense,
add_note/get_notes, order_attack, order_boat_attack, order_build, alliance
tools, end_decision, close_game.
Your troops are your defence. Keep a reserve.
- As soon as you can afford it, build a city at build_sites.city[0], then a port at build_sites.port[0] if listed - ports generate gold.
- After every attack, if troops are below half of max_troops, do not attack next decision; build or defend instead.
