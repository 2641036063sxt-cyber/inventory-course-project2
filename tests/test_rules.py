import math

import pytest

from backend.rules import Recommendation, recommend_reorder


@pytest.mark.parametrize(
    ("on_hand", "expected"),
    [
        (12, Recommendation(17, 33, True)),
        (17, Recommendation(17, 28, True)),
        (18, Recommendation(17, 0, False)),
    ],
)
def test_reorder_rule_normal_and_boundary(on_hand, expected):
    assert recommend_reorder(on_hand, 4.0, 3, 5) == expected


@pytest.mark.parametrize(
    ("on_hand", "demand", "lead", "safety"),
    [(-1, 2.0, 3, 1), (2, math.inf, 3, 1), (2, -0.5, 3, 1), (2, 1.0, -1, 1)],
)
def test_reorder_rule_rejects_invalid_input(on_hand, demand, lead, safety):
    with pytest.raises(ValueError):
        recommend_reorder(on_hand, demand, lead, safety)
