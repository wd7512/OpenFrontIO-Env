# TOOL-FIRST ATTACKS

- Before any attack on a player: call calculate_attack for that target.
- Before any attack at all: read safe_attack_percent from the overview.
  Never use a percent above safe_attack_percent unless you write one
  sentence explaining why the neighbour risk is already covered
  (alliance, dogpile, or the kill ends the game).
- If order_attack returns safe_percent_warning or neighbour_warning, your
  next order must reduce the percent or ally - never repeat it.
