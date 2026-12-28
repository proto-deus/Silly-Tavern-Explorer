"""Tests for the Edit tab's Favorite toggle (next to Preview HTML).

The button mirrors the Library tab behavior: checkable, reflects the DB
``is_favorite`` flag on load, and toggles it via ``db.toggle_favorite``.
The in-memory card's ``fav`` is kept in sync so a later save() can never
revert a favorite toggled elsewhere (library/sidebar).
"""
from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QApplication

from src.card_parser import write_chara_card_dual


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def edit_tab(qapp):
    from src.ui.edit_tab import EditTab

    return EditTab(MagicMock())


@pytest.fixture
def png_no_fav(tmp_path):
    """A valid card PNG whose embedded fav flag is False."""
    from PIL import Image

    data = {
        'spec': 'chara_card_v2',
        'spec_version': '2.0',
        'name': 'Fav Hero',
        'data': {
            'name': 'Fav Hero',
            'description': 'Card for favorite-toggle tests.',
            'extensions': {'talkativeness': 0.5},
        },
    }
    png = tmp_path / 'fav_hero.png'
    Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(png, 'PNG')
    write_chara_card_dual(png, png, data)
    return png


def _db_entry(png_path, is_favorite: int) -> dict:
    return {
        'id': 7,
        'source_path': str(png_path),
        'thumbnail_path': '',
        'is_favorite': is_favorite,
        'user_notes': '',
    }


class TestFavoriteButtonBasics:
    def test_button_exists_next_to_preview(self, edit_tab):
        assert edit_tab._fav_btn.isCheckable()
        assert not edit_tab._fav_btn.isEnabled()
        # The header container's first layout entry is the button row.
        header_vlayout = edit_tab._preview_html_btn.parentWidget().layout()
        header_row = header_vlayout.itemAt(0).layout()
        buttons = [
            header_row.itemAt(i).widget()
            for i in range(header_row.count())
            if header_row.itemAt(i).widget() is not None
        ]
        assert buttons.index(edit_tab._fav_btn) == buttons.index(edit_tab._preview_html_btn) + 1


class TestFavoriteOnLoad:
    def test_button_reflects_db_flag(self, edit_tab, png_no_fav):
        edit_tab.db.get_by_id.return_value = _db_entry(png_no_fav, is_favorite=1)
        edit_tab.load_card_by_id(7)
        assert edit_tab._fav_btn.isEnabled()
        assert edit_tab._fav_btn.isChecked()
        # DB says favorite although the PNG's embedded fav is False:
        # the in-memory card must be healed so save() can't revert it.
        assert edit_tab._current_card.fav is True

    def test_unfavorited_card_loads_unchecked(self, edit_tab, png_no_fav):
        edit_tab.db.get_by_id.return_value = _db_entry(png_no_fav, is_favorite=0)
        edit_tab.load_card_by_id(7)
        assert edit_tab._fav_btn.isEnabled()
        assert not edit_tab._fav_btn.isChecked()
        # Embedded fav was False here too, but the DB wins either way.
        assert edit_tab._current_card.fav is False

    def test_clear_disables_and_unchecks(self, edit_tab, png_no_fav):
        edit_tab.db.get_by_id.return_value = _db_entry(png_no_fav, is_favorite=1)
        edit_tab.load_card_by_id(7)
        edit_tab._clear_form()
        assert not edit_tab._fav_btn.isEnabled()
        assert not edit_tab._fav_btn.isChecked()


class TestFavoriteToggle:
    def test_click_toggles_db_and_card(self, edit_tab, png_no_fav):
        edit_tab.db.get_by_id.return_value = _db_entry(png_no_fav, is_favorite=0)
        edit_tab.load_card_by_id(7)
        edit_tab.db.toggle_favorite.return_value = True

        emitted = []
        edit_tab.card_updated.connect(emitted.append)
        edit_tab._fav_btn.click()

        edit_tab.db.toggle_favorite.assert_called_once_with(7)
        assert edit_tab._fav_btn.isChecked()
        assert edit_tab._current_card.fav is True
        assert emitted == [7]
        # Toggling is an immediate action, not an unsaved form edit.
        assert not edit_tab.is_dirty()

    def test_click_unfavorite_syncs_card(self, edit_tab, png_no_fav):
        edit_tab.db.get_by_id.return_value = _db_entry(png_no_fav, is_favorite=1)
        edit_tab.load_card_by_id(7)
        edit_tab.db.toggle_favorite.return_value = False

        edit_tab._fav_btn.click()

        assert not edit_tab._fav_btn.isChecked()
        assert edit_tab._current_card.fav is False

    def test_failure_restores_button_state(self, edit_tab, png_no_fav):
        edit_tab.db.get_by_id.return_value = _db_entry(png_no_fav, is_favorite=1)
        edit_tab.load_card_by_id(7)
        edit_tab.db.toggle_favorite.side_effect = RuntimeError('boom')

        with patch('src.ui.edit_tab.QMessageBox') as mb:
            edit_tab._fav_btn.click()

        mb.critical.assert_called_once()
        # Button restored to its pre-click state; card untouched.
        assert edit_tab._fav_btn.isChecked()
        assert edit_tab._current_card.fav is True

    def test_no_selection_is_noop(self, edit_tab):
        edit_tab._fav_btn.setEnabled(True)
        edit_tab._fav_btn.click()
        edit_tab.db.toggle_favorite.assert_not_called()