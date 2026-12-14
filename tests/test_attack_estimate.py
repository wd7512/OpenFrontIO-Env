"""Pure combat math shared by the deterministic calculator."""

from openfrontbench.session import attack_estimate


def test_pins_loss_floor_at_1_667x() -> None:
    defender = 1_000.0
    below = attack_estimate(defender, 100, 1_666.0)
    above = attack_estimate(defender, 100, 1_667.0)
    assert below["pins_loss_floor"] is False
    assert above["pins_loss_floor"] is True
    assert above["min_opener"] == 1_667.0
    assert above["loss_per_tile"] < below["loss_per_tile"]


def test_ratio_clamps_between_0_6_and_2() -> None:
    weak_attack = attack_estimate(1_000.0, 100, 100.0)  # D/A = 10 -> clamp 2
    huge_attack = attack_estimate(1_000.0, 100, 100_000.0)  # D/A tiny -> 0.6
    assert weak_attack["loss_per_tile"] > huge_attack["loss_per_tile"]
    assert weak_attack["density"] == 10.0


def test_tribe_defender_is_cheaper() -> None:
    nation = attack_estimate(5_000.0, 2_000, 9_000.0)
    tribe = attack_estimate(5_000.0, 2_000, 9_000.0, tribe=True)
    assert tribe["loss_per_tile"] < nation["loss_per_tile"]
    assert tribe["erasure_troops"] < nation["erasure_troops"]


def test_erasure_scales_with_defender_size() -> None:
    small = attack_estimate(1_000.0, 100, 5_000.0)
    large = attack_estimate(10_000.0, 1_000, 50_000.0)
    assert large["erasure_troops"] > small["erasure_troops"]
    assert large["defender_tiles"] == 1_000


def test_troops_to_percent_rounds_up_and_clamps() -> None:
    from openfrontbench.session import troops_to_percent

    assert troops_to_percent(1_000, 10_000) == 10
    assert troops_to_percent(1_001, 10_000) == 11  # never under-send
    assert troops_to_percent(1, 10_000) == 1
    assert troops_to_percent(20_000, 10_000) == 100
    assert troops_to_percent(500, 0) == 1
