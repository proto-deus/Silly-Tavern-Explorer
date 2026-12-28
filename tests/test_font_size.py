from __future__ import annotations

from src.ui.styles import px_to_pt


class TestPxToPt:
    def test_standard_96_dpi(self, monkeypatch):
        monkeypatch.setattr('src.ui.styles._logical_dpi', lambda: 96.0)
        # 16px -> 12pt at 96dpi (72/96 = 0.75).
        assert px_to_pt(16) == 12
        assert px_to_pt(13) == 10
        assert px_to_pt(8) == 6

    def test_high_dpi(self, monkeypatch):
        monkeypatch.setattr('src.ui.styles._logical_dpi', lambda: 144.0)
        # 16px at 144dpi = 8pt (same physical size).
        assert px_to_pt(16) == 8

    def test_never_returns_zero_or_negative(self, monkeypatch):
        monkeypatch.setattr('src.ui.styles._logical_dpi', lambda: 500.0)
        assert px_to_pt(1) >= 1

    def test_bad_input_clamped(self, monkeypatch):
        monkeypatch.setattr('src.ui.styles._logical_dpi', lambda: 96.0)
        assert px_to_pt(0) == max(1, 0)
        assert px_to_pt(-5) >= 1


class TestLoadFontSizeClamp:
    def _load_with(self, stored, monkeypatch):
        from unittest.mock import MagicMock, patch

        import src.settings_manager as sm

        settings = MagicMock()
        settings.value.side_effect = lambda key, default, *_a, **_k: (
            stored if key == 'ui/font_size' else default
        )
        with patch.object(sm, '_get_settings', return_value=settings):
            return sm.load_font_size()

    def test_normal_value_passes_through(self, monkeypatch):
        assert self._load_with(14, monkeypatch) == 14

    def test_corrupted_zero_clamped(self, monkeypatch):
        assert self._load_with(0, monkeypatch) == 8

    def test_negative_clamped(self, monkeypatch):
        assert self._load_with(-3, monkeypatch) == 8

    def test_huge_value_capped(self, monkeypatch):
        assert self._load_with(999, monkeypatch) == 32

    def test_default_when_missing(self, monkeypatch):
        assert self._load_with(None, monkeypatch) in range(8, 33)

    def test_string_value_coerced(self, monkeypatch):
        assert self._load_with('11', monkeypatch) == 11
