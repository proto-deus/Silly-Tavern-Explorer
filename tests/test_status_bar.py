from __future__ import annotations

from src.ui.main_window import format_library_stats


class TestFormatLibraryStats:
    def test_empty(self):
        text = format_library_stats({'count': 0, 'tokens': 0, 'favorites': 0})
        assert text == '0 cards  |  0 total tokens'

    def test_single_card(self):
        text = format_library_stats({'count': 1, 'tokens': 500, 'favorites': 0})
        assert text == '1 card  |  500 total tokens'

    def test_multiple_cards_with_favorites(self):
        text = format_library_stats({'count': 3, 'tokens': 1500, 'favorites': 2})
        assert text == '3 cards  |  1,500 total tokens  |  2 favorites'

    def test_single_favorite(self):
        text = format_library_stats({'count': 5, 'tokens': 2000, 'favorites': 1})
        assert '1 favorite' in text
        assert 'favorites' not in text

    def test_missing_keys_default_to_zero(self):
        text = format_library_stats({})
        assert text == '0 cards  |  0 total tokens'
