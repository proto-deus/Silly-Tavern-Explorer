"""Shared-sidebar <-> Library-tab sync: search mirroring and selection follow."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture
def qapp():
    import os

    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _seed_card(db, tmp_path: Path, name: str, **fields) -> int:
    from src.card_models import CharacterCard
    from src.card_parser import write_chara_card_dual

    src = tmp_path / f'{name}.png'
    Image.new('RGB', (32, 32), (30, 60, 90)).save(src, 'PNG')
    fields.setdefault('creator', 'me')
    card = CharacterCard(name=name, **fields)
    card.source_path = str(src)
    write_chara_card_dual(src, src, card.to_spec_dict())
    return db.add_card(card)


@pytest.fixture
def db(tmp_path: Path):
    from src.database import LibraryDatabase

    return LibraryDatabase(db_path=str(tmp_path / 'library.db'))


@contextmanager
def _safe_widget(widget):
    """Yield a widget, then tear it down without racing async image loads.

    Thumbnail decodes run on the global thread pool; destroying widgets (or
    exiting) while a decode is in flight crashes in the Qt shutdown path, so
    queued loads are cancelled and in-flight ones are waited out first.
    """
    from src.ui.widgets.async_image import (
        THUMBNAIL_LOADER_OWNER,
        cancel_pending_image_loads,
    )
    from src.ui.widgets.character_sidebar import SIDEBAR_LOADER_OWNER

    try:
        yield widget
    finally:
        cancel_pending_image_loads(SIDEBAR_LOADER_OWNER)
        cancel_pending_image_loads(THUMBNAIL_LOADER_OWNER)
        from PyQt6.QtCore import QThreadPool

        QThreadPool.globalInstance().waitForDone(5000)
        widget.close()
        widget.deleteLater()
        from PyQt6.QtWidgets import QApplication

        QApplication.processEvents()


def _pump(app, sidebar, limit: int = 500) -> None:
    """Spin the event loop until the sidebar has built its whole list.

    The list is built in batches (one per event-loop turn), so a test that
    looks at it has to let those batches run first.
    """
    for _ in range(limit):
        app.processEvents()
        if sidebar._build_done:
            return
    raise AssertionError('the sidebar never finished building its list')


def _seed_many(db, count: int) -> list[int]:
    """Insert *count* cards straight into the database (fast)."""
    ids: list[int] = []
    with db._conn() as conn:
        for i in range(count):
            cur = conn.execute(
                'INSERT INTO characters (name, source_path, thumbnail_path, '
                'tags, creator, description_preview, creator_notes, '
                'token_count, is_favorite) '
                "VALUES (?, ?, '', '[]', 'me', '', '', 100, 0)",
                (f'Hero {i:04d}', f'/nonexistent/hero_{i:04d}.png'),
            )
            ids.append(cur.lastrowid)
    return ids


class TestSearchSync:
    @contextmanager
    def _widgets(self, qapp, db):
        from src.ui.library_tab import LibraryTab
        from src.ui.widgets.character_sidebar import CharacterSidebar

        with _safe_widget(CharacterSidebar(db)) as sidebar, \
                _safe_widget(LibraryTab(db)) as library:
            sidebar.search_changed.connect(library.set_search_text)
            library.search_changed.connect(sidebar.set_search_text)
            yield sidebar, library

    def test_typing_in_sidebar_mirrors_to_library(self, qapp, db):
        with self._widgets(qapp, db) as (sidebar, library):
            sidebar._search_box.setText('aria')
            assert library._search_edit.text() == 'aria'

    def test_typing_in_library_mirrors_to_sidebar(self, qapp, db):
        with self._widgets(qapp, db) as (sidebar, library):
            library._search_edit.setText('aria')
            assert sidebar._search_box.text() == 'aria'

    def test_setter_does_not_echo_back(self, qapp, db):
        with self._widgets(qapp, db) as (sidebar, library):
            emitted = []
            library.search_changed.connect(emitted.append)
            sidebar._search_box.setText('quiet')
            assert library._search_edit.text() == 'quiet'
            assert emitted == []

    def test_sidebar_search_matches_library_fields(self, qapp, tmp_path, db):
        """The sidebar search covers tags/creator/notes, not just names."""
        _seed_card(db, tmp_path, 'Aria')
        _seed_card(db, tmp_path, 'Brave', tags=['cyberpunk'], creator='nyx')
        with self._widgets(qapp, db) as (sidebar, _library):
            sidebar.load_cards()
            assert len(sidebar._thumb_widgets) == 2

            sidebar._search_box.setText('cyberpunk')
            visible = [t.char_id for t in sidebar._thumb_widgets if not t.isHidden()]
            assert len(visible) == 1

            sidebar._search_box.setText('nyx')
            visible = [t.char_id for t in sidebar._thumb_widgets if not t.isHidden()]
            assert len(visible) == 1

            sidebar._search_box.setText('')
            assert all(not t.isHidden() for t in sidebar._thumb_widgets)


class TestRevealCard:
    @contextmanager
    def _tab(self, qapp, db):
        from src.ui.library_tab import LibraryTab

        with _safe_widget(LibraryTab(db)) as tab:
            tab.load_cards()
            yield tab

    def test_reveal_selects_visible_card_without_clearing_filters(
        self, qapp, tmp_path, db,
    ):
        _seed_card(db, tmp_path, 'Aria')
        _seed_card(db, tmp_path, 'Brave', tags=['cyberpunk'])
        with self._tab(qapp, db) as tab:
            tab._selected_filter_tags.add('cyberpunk')
            tab._refresh_tag_filter()
            tab._apply_filters()
            brave = db.search(query='Brave')[0]['id']
            tab.reveal_card(brave)
            assert tab._selection.selected_ids == [brave]
            assert tab._selected_filter_tags == {'cyberpunk'}

    def test_reveal_clears_filters_hiding_the_card(self, qapp, tmp_path, db):
        """An *explicit* selection clears the filters that hide the card."""
        _seed_card(db, tmp_path, 'Aria')
        _seed_card(db, tmp_path, 'Brave', tags=['cyberpunk'])
        with self._tab(qapp, db) as tab:
            aria = db.search(query='Aria')[0]['id']
            tab.set_search_text('Brave')
            tab._apply_filters()
            assert aria not in tab._all_ids

            tab.reveal_card(aria, clear_filters=True)
            assert tab._selection.selected_ids == [aria]
            assert tab._search_edit.text() == ''
            assert tab._selected_filter_tags == set()

    def test_reveal_keeps_the_filters_when_only_following_the_sidebar(
        self, qapp, tmp_path, db,
    ):
        """Switching to the Library tab must not wipe the filters.

        It used to clear the search box, the tag filter and the collection
        filter (and the shared sidebar's search box with them) whenever the
        selected card happened to be hidden by them.
        """
        _seed_card(db, tmp_path, 'Aria')
        _seed_card(db, tmp_path, 'Brave', tags=['cyberpunk'])
        with self._tab(qapp, db) as tab:
            aria = db.search(query='Aria')[0]['id']
            tab.set_search_text('Brave')
            tab._apply_filters()
            assert aria not in tab._all_ids

            tab.reveal_card(aria)
            assert tab._search_edit.text() == 'Brave'
            assert tab._selection.selected_ids == []

    def test_reveal_resets_tag_collection_and_favorites_filters(
        self, qapp, tmp_path, db,
    ):
        aria = _seed_card(db, tmp_path, 'Aria')
        _seed_card(db, tmp_path, 'Brave', tags=['cyberpunk'])
        with self._tab(qapp, db) as tab:
            tab._selected_filter_tags.add('cyberpunk')
            tab._refresh_tag_filter()
            tab._favorites_only_cb.setChecked(True)
            tab._apply_filters()
            assert aria not in tab._all_ids

            tab.reveal_card(aria, clear_filters=True)
            assert tab._selection.selected_ids == [aria]
            assert not tab._favorites_only_cb.isChecked()
            assert tab._selected_filter_tags == set()

    def test_reveal_with_no_id_is_a_noop(self, qapp, tmp_path, db):
        _seed_card(db, tmp_path, 'Aria')
        with self._tab(qapp, db) as tab:
            tab.set_search_text('Aria')
            tab._apply_filters()
            assert tab._search_edit.text() == 'Aria'


class TestSidebarHoldsTheWholeLibrary:
    """The sidebar lists *every* card.

    The Library grid is paged, so a card picked there can sit far down the
    list.  The shared sidebar used to stop at 300 cards, so such a card was
    missing from it entirely and the sidebar could not follow the selection.
    """

    def test_every_card_is_listed(self, qapp, db):
        from src.ui.widgets.character_sidebar import CharacterSidebar

        ids = _seed_many(db, 320)
        with _safe_widget(CharacterSidebar(db)) as sidebar:
            sidebar.load_cards()
            _pump(qapp, sidebar)
            assert len(sidebar._thumb_widgets) == len(ids)
            assert set(sidebar._thumbs_by_id) == set(ids)

    def test_the_search_covers_the_whole_library(self, qapp, db):
        """A card past the old 300-card cap is still findable."""
        from src.ui.widgets.character_sidebar import CharacterSidebar

        ids = _seed_many(db, 320)
        with _safe_widget(CharacterSidebar(db)) as sidebar:
            sidebar.load_cards()
            _pump(qapp, sidebar)
            sidebar.set_search_text('Hero 0319')
            visible = [t.char_id for t in sidebar._thumb_widgets if not t.isHidden()]
            assert visible == [ids[-1]]

    def test_a_selection_from_a_later_page_is_followed(self, qapp, db):
        """Clicking a card on a later page of the grid highlights it here."""
        from src.ui.main_window import MainWindow

        ids = _seed_many(db, 320)
        window = MainWindow(db)
        try:
            library = window._library_tab
            library._page_size = 100
            library.load_cards()
            # The grid starts with a single page...
            assert len(library._all_ids) == 100
            # ...and grows when the user asks for more.
            for _ in range(3):
                library._load_more()
            assert len(library._all_ids) == len(ids)

            last = ids[-1]
            library._on_selection_requested(last, False, False)
            _pump(qapp, window._sidebar)

            assert window._sidebar.current_id() == last
            thumb = window._sidebar._thumbs_by_id.get(last)
            assert thumb is not None
            assert thumb._selected
        finally:
            try:
                window._st_status.shutdown()
            except Exception:
                pass
            window.close()
            window.deleteLater()
            from PyQt6.QtWidgets import QApplication

            QApplication.processEvents()


class TestSidebarScrollsToAClickMadeWhileHidden:
    """A Library-grid click reaches the still-hidden sidebar.

    While the Library tab is up the sidebar is hidden and has never been
    laid out, so its scrollbar range is empty.  The scroll used to run
    anyway, clamp to 0 and report success - the first card clicked after
    opening the app was highlighted but the list never moved to it.
    """

    def test_first_click_after_open_scrolls_when_shown(self, qapp, db):
        from src.ui.widgets.character_sidebar import CharacterSidebar

        ids = _seed_many(db, 30)
        target = ids[len(ids) // 2]
        with _safe_widget(CharacterSidebar(db)) as sidebar:
            sidebar.load_cards()
            _pump(qapp, sidebar)
            assert not sidebar.isVisible()

            sidebar.select_card(target)
            for _ in range(3):
                qapp.processEvents()
            # The hidden sidebar had no scroll range: the target is kept
            # pending instead of being scrolled into a clamped-to-0 bar.
            assert sidebar._pending_scroll_id == target

            # The user switches to another tab: the sidebar shows and must
            # land on the clicked card.
            sidebar.show()
            for _ in range(5):
                qapp.processEvents()
            bar = sidebar._thumb_scroll.verticalScrollBar()
            row_y = next(y for t, y in sidebar._rows if t.char_id == target)
            assert bar.value() == max(0, min(row_y, bar.maximum()))
            assert sidebar._pending_scroll_id is None
