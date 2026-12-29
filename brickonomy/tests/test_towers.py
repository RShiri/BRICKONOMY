"""Price towers: rounding, scale and the markup the pages draw them with."""
import pytest

from brickonomy.web.towers import brick_stack, brick_unit


@pytest.mark.parametrize("highest, unit", [
    (2541, 50), (4429, 100), (107, 2), (60, 1), (61, 2), (4.2, 0.1), (0, 1), (None, 1)])
def test_one_plate_is_a_round_sum(highest, unit):
    assert brick_unit(highest) == unit


def test_no_tower_outgrows_the_scale():
    for highest in (0.07, 3, 59.9, 333, 8001, 123456):
        assert highest / brick_unit(highest) <= 60.001


def height(parts, unit=50):
    return sum(p["plates"] for p in brick_stack(parts, unit))


def test_towers_of_the_same_price_are_the_same_height():
    """From abroad and new-in-Israel end at the same shekel."""
    abroad = [("price", 2090), ("tax", 376), ("ship", 75.3)]
    assert height(abroad) == height([("price", 2090), ("est", 451.3)]) == 51


def test_three_plates_make_a_brick():
    part, = brick_stack([("price", 350)], 50)
    assert part["blocks"] == [3, 3, 1]


def test_a_small_part_still_shows_and_a_missing_one_does_not():
    kinds = [p["kind"] for p in brick_stack([("price", 1000), ("tax", 0), ("ship", 3), ("est", None)], 50)]
    assert kinds == ["price", "ship"]
