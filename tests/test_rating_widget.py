from __future__ import annotations

from src.ui.widgets.rating_widget import (
    clamp_rating,
    filled_star_count,
    next_rating,
)


class TestClampRating:
    def test_valid_range_unchanged(self):
        assert clamp_rating(0) == 0
        assert clamp_rating(3) == 3
        assert clamp_rating(5) == 5

    def test_out_of_range_clamped(self):
        assert clamp_rating(-2) == 0
        assert clamp_rating(7) == 5


class TestNextRating:
    def test_click_sets_rating(self):
        assert next_rating(0, 3) == 3
        assert next_rating(2, 5) == 5

    def test_click_same_star_clears(self):
        assert next_rating(3, 3) == 0

    def test_click_zero_clears(self):
        assert next_rating(4, 0) == 0


class TestFilledStarCount:
    def test_rating_only(self):
        assert filled_star_count(3) == 3

    def test_hover_wins(self):
        assert filled_star_count(2, 5) == 5

    def test_hover_zero_uses_rating(self):
        assert filled_star_count(4, 0) == 4
