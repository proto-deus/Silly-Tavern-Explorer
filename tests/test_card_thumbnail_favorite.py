"""Tests for the favorite star on CardThumbnail.

The star is an overlay pinned to the card image's lower-left corner.  It is
always visible: an outline star (``☆``) while the card is unfavorited and a
filled star (``★``) once it is.  ``update_from_entry`` must switch the glyph
when ``is_favorite`` changes, and clicking the star must ask for a favorite
toggle *without* selecting the card.
"""
from __future__ import annotations

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication

import pytest


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def _make_thumb(qapp, is_favorite: bool = False):
    from src.ui.widgets.card_thumbnail import CardThumbnail

    return CardThumbnail(
        char_id=1, name='Star Hero', thumb_path='', is_favorite=is_favorite,
    )


def _press_star(qapp, star) -> None:
    """Deliver a left-click to the star overlay the way Qt would."""
    pos = star.rect().center()
    event = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(pos.x(), pos.y()),
        QPointF(star.mapToGlobal(pos)),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(star, event)


class TestFavoriteStarLifecycle:
    def test_init_favorite_shows_filled_star(self, qapp):
        thumb = _make_thumb(qapp, is_favorite=True)
        assert thumb._star_label is not None
        assert thumb._star_label.text() == '\u2605'
        assert thumb._is_favorite is True

    def test_init_unfavorite_shows_outline_star(self, qapp):
        """Unfavorited cards still show the star - as an outline."""
        thumb = _make_thumb(qapp, is_favorite=False)
        assert thumb._star_label is not None
        assert thumb._star_label.text() == '\u2606'
        assert thumb._is_favorite is False

    def test_star_overlays_the_image_not_the_name_row(self, qapp):
        """The star sits on the card image (its lower-left corner), not in
        the name row."""
        thumb = _make_thumb(qapp, is_favorite=True)
        # A child of the image label, not of the name row.
        assert thumb._star_label.parent() is thumb._image_label
        assert thumb._name_row.count() == 1
        assert thumb._name_row.itemAt(0).widget() is thumb._name_label
        # Pinned at the lower-left corner of the image.
        assert thumb._star_label.x() <= 4
        assert (
            thumb._star_label.y() + thumb._star_label.height()
            >= thumb._image_label.height() - 4
        )

    def test_update_switches_to_filled_star(self, qapp):
        thumb = _make_thumb(qapp, is_favorite=False)
        thumb.update_from_entry('Star Hero', '', is_favorite=True, token_count=0)
        assert thumb._star_label is not None
        assert thumb._star_label.text() == '\u2605'
        assert thumb._is_favorite is True

    def test_update_switches_back_to_outline_star(self, qapp):
        thumb = _make_thumb(qapp, is_favorite=True)
        thumb.update_from_entry('Star Hero', '', is_favorite=False, token_count=0)
        assert thumb._star_label is not None
        assert thumb._star_label.text() == '\u2606'
        assert thumb._is_favorite is False

    def test_repeated_updates_never_recreate_star(self, qapp):
        thumb = _make_thumb(qapp, is_favorite=False)
        thumb.update_from_entry('A', '', is_favorite=True)
        first = thumb._star_label
        thumb.update_from_entry('A', '', is_favorite=True)
        assert thumb._star_label is first

    def test_toggle_off_then_on_keeps_single_star(self, qapp):
        thumb = _make_thumb(qapp, is_favorite=False)
        first = thumb._star_label
        thumb.update_from_entry('A', '', is_favorite=True)
        thumb.update_from_entry('A', '', is_favorite=False)
        thumb.update_from_entry('A', '', is_favorite=True)
        assert thumb._star_label is first
        assert thumb._star_label.text() == '\u2605'


class TestFavoriteStarClick:
    def test_click_emits_favorite_toggled(self, qapp):
        thumb = _make_thumb(qapp, is_favorite=False)
        emitted: list[int] = []
        thumb.favorite_toggled.connect(lambda cid: emitted.append(cid))
        _press_star(qapp, thumb._star_label)
        assert emitted == [1]

    def test_click_does_not_select_the_card(self, qapp):
        """A click on the star must toggle the favorite, not select the
        card: the press is accepted by the overlay and never reaches the
        thumbnail."""
        thumb = _make_thumb(qapp, is_favorite=False)
        clicked: list[int] = []
        selected: list[tuple[int, bool, bool]] = []
        thumb.clicked.connect(lambda cid: clicked.append(cid))
        thumb.selection_requested.connect(
            lambda cid, ctrl, shift: selected.append((cid, ctrl, shift)),
        )
        _press_star(qapp, thumb._star_label)
        assert clicked == []
        assert selected == []


class TestSidebarRefreshShowsStar:
    def test_refresh_card_picks_up_new_favorite(self, qapp, tmp_path):
        """The Edit-tab toggle path: sidebar.refresh_card -> update_from_entry."""
        from unittest.mock import MagicMock

        from src.ui.widgets.character_sidebar import CharacterSidebar

        db = MagicMock()
        db.get_all.return_value = [{
            'id': 7,
            'name': 'Hero',
            'thumbnail_path': '',
            'is_favorite': 0,
            'token_count': 10,
        }]
        sidebar = CharacterSidebar(db)
        sidebar.load_cards()
        assert len(sidebar._thumb_widgets) == 1
        assert sidebar._thumb_widgets[0]._star_label.text() == '\u2606'

        db.get_by_id.return_value = {
            'id': 7,
            'name': 'Hero',
            'thumbnail_path': '',
            'is_favorite': 1,
            'token_count': 10,
        }
        sidebar.refresh_card(7)
        assert sidebar._thumb_widgets[0]._star_label.text() == '\u2605'

    def test_star_click_forwards_as_context_action(self, qapp, tmp_path):
        """Clicking the star in the sidebar forwards ('favorite', char_id)
        like the context menu's Favorite entry, so the handler that lives
        in MainWindow / the Library tab runs."""
        from unittest.mock import MagicMock

        from src.ui.widgets.character_sidebar import CharacterSidebar

        db = MagicMock()
        db.get_all.return_value = [{
            'id': 7,
            'name': 'Hero',
            'thumbnail_path': '',
            'is_favorite': 0,
            'token_count': 10,
        }]
        sidebar = CharacterSidebar(db)
        forwarded: list[tuple[str, int]] = []
        sidebar.context_action.connect(
            lambda action, cid: forwarded.append((action, cid)),
        )
        sidebar.load_cards()
        _press_star(qapp, sidebar._thumb_widgets[0]._star_label)
        assert forwarded == [('favorite', 7)]


class TestLibraryStarClick:
    def test_star_click_toggles_the_favorite(self, qapp, tmp_path):
        """Clicking the star in the Library grid toggles the card's
        favorite in the database and flips the glyph, without selecting
        the card."""
        from contextlib import contextmanager

        from src.card_models import CharacterCard
        from src.database import LibraryDatabase
        from src.ui.library_tab import LibraryTab

        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        db = LibraryDatabase(tmp_path / 'lib.db')
        src = tmp_path / 'hero.png'
        from PIL import Image
        Image.new('RGB', (32, 32), (30, 60, 90)).save(src, 'PNG')
        card = CharacterCard(name='Hero', creator='me')
        card.source_path = str(src)
        from src.card_parser import write_chara_card_dual
        write_chara_card_dual(src, src, card.to_spec_dict())
        char_id = db.add_card(card)
        assert db.get_by_id(char_id)['is_favorite'] == 0

        @contextmanager
        def safe(widget):
            from src.ui.widgets.async_image import (
                THUMBNAIL_LOADER_OWNER,
                cancel_pending_image_loads,
            )
            try:
                yield widget
            finally:
                cancel_pending_image_loads(THUMBNAIL_LOADER_OWNER)
                widget.close()
                widget.deleteLater()

        with safe(LibraryTab(db)) as tab:
            tab.load_cards()
            thumb = next(t for t in tab._thumbnails if t.char_id == char_id)
            assert thumb._star_label.text() == '\u2606'
            selected: list[int] = []
            tab.card_selected.connect(selected.append)
            _press_star(qapp, thumb._star_label)
            assert selected == []          # the click did not select the card
            assert db.get_by_id(char_id)['is_favorite'] == 1
            assert thumb._star_label.text() == '\u2605'
