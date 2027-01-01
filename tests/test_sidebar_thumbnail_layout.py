"""Layout of the sidebar's compact CardThumbnail rows.

The sidebar rows used to be horizontal strips: a 48px portrait on the left
with the name squeezed to its right, which made the thumbnails hard to see.
They now run as tall cards in the same style as the Library grid - a
full-row-width portrait with the name underneath, the favorite star in the
portrait's lower-left corner and the token count as a badge opposite it on
the lower-right, exactly like the grid cards.  These tests pin that shape
so a future tweak does not quietly bring the strips back.
"""
from __future__ import annotations

import os
from unittest.mock import MagicMock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

from PyQt6.QtWidgets import QApplication


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def db(tmp_path):
    from src.database import LibraryDatabase

    return LibraryDatabase(db_path=str(tmp_path / 'library.db'))


def _make_thumb(qapp, compact: bool = True, name: str = 'Seraphina',
                token_count: int = 1234):
    from src.ui.widgets.card_thumbnail import CardThumbnail

    thumb = CardThumbnail(
        char_id=1, name=name, thumb_path='', token_count=token_count,
        compact=compact,
    )
    # Fixed sizes are set in the constructor; force the layouts to place
    # the children so the geometry assertions below see real positions.
    thumb.layout().activate()
    qapp.processEvents()
    return thumb


class TestCompactRowShape:
    def test_portrait_is_big_and_fills_the_row(self, qapp):
        thumb = _make_thumb(qapp)
        img = thumb._image_label
        # Much bigger than the old 48px strip, and it spans the row.
        assert img.width() > 100
        assert img.width() + 12 == thumb.width()
        assert img.height() == img.width()

    def test_name_sits_below_the_portrait(self, qapp):
        thumb = _make_thumb(qapp)
        img = thumb._image_label
        name = thumb._name_label
        assert name.y() >= img.y() + img.height()
        # The name spans the row under the portrait, not a narrow column
        # to the right of it.
        assert name.x() < img.x() + img.width()
        assert name.width() + 12 >= thumb.width() - 4

    def test_row_height_follows_its_content(self, qapp):
        """The card is as tall as portrait + name plus margins and gap."""
        thumb = _make_thumb(qapp)
        parts = (
            thumb._image_label.height()
            + 12  # top and bottom margins
            + 6   # the gap between portrait and name
            + thumb._name_label.height()
        )
        assert thumb.height() == parts
        assert thumb.height() > thumb._image_label.height()


class TestSidebarOverlays:
    def test_token_badge_overlaps_the_portrait(self, qapp):
        """The token count is a badge over the portrait, not a text line."""
        thumb = _make_thumb(qapp)
        badge = thumb._token_badge
        assert badge.isVisibleTo(thumb._image_label)
        assert badge.text() == '1,234'
        # Inside the portrait's bounds (an overlay, not a layout row).
        assert badge.parent() is thumb._image_label
        assert badge.y() + badge.height() <= thumb._image_label.height()

    def test_token_badge_hides_without_a_count(self, qapp):
        thumb = _make_thumb(qapp, token_count=0)
        assert not thumb._token_badge.isVisibleTo(thumb._image_label)

    def test_badge_and_star_match_the_grid_cards(self, qapp):
        """Star lower-left, token badge lower-right - like the grid."""
        thumb = _make_thumb(qapp)
        badge = thumb._token_badge
        star = thumb._star_label
        img = thumb._image_label
        assert badge.x() + badge.width() >= img.width() - 8
        assert star.x() <= 8
        # Both pinned to the bottom edge.
        assert badge.y() + badge.height() >= img.height() - 8
        assert star.y() + star.height() >= img.height() - 8

    def test_grid_keeps_badge_right_star_left(self, qapp):
        """The Library grid's arrangement is untouched."""
        thumb = _make_thumb(qapp, compact=False)
        badge = thumb._token_badge
        star = thumb._star_label
        img = thumb._image_label
        assert badge.x() + badge.width() >= img.width() - 8
        assert star.x() <= 8


class TestGridThumbnailUnchanged:
    def test_grid_tile_keeps_its_own_size(self, qapp):
        """The Library grid's (non-compact) card is untouched by this."""
        thumb = _make_thumb(qapp, compact=False)
        assert thumb._image_label.width() == 152
        assert thumb.width() == 164
        # The grid card has always stacked the name under the portrait.
        assert thumb._name_label.y() >= (
            thumb._image_label.y() + thumb._image_label.height()
        )


class TestSidebarBoundary:
    """The buffer between the sidebar's divider and the tab content.

    The sidebar paints its own right border as the divider, so the inner
    margin and the main window's layout spacing are kept slim: a little
    buffer, not a wide dead strip.
    """

    def test_the_sidebar_keeps_a_slim_right_margin(self, qapp):
        from src.ui.widgets.character_sidebar import CharacterSidebar

        sidebar = CharacterSidebar(MagicMock())
        margins = sidebar.layout().contentsMargins()
        assert margins.right() == 4
        assert margins.left() == 12  # the far edge is unchanged

    def test_the_window_keeps_a_slim_gap_before_the_tabs(self, qapp, db):
        from src.ui.main_window import MainWindow

        window = MainWindow(db)
        try:
            layout = window.centralWidget().layout()
            assert layout.spacing() == 4
        finally:
            try:
                window._st_status.shutdown()
            except Exception:
                pass
            window.close()
            window.deleteLater()
            qapp.processEvents()
