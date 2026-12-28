"""Tests for the audited UI fixes: streaming, grid paging, command palette.

Covers:
  * the incremental stream append (same HTML as a full re-render),
  * the bounded library-grid rebuild (and the bounded DB query behind it),
  * the command palette (filtering, fuzzy matching, triggering, Escape),
  * the "Rating" sort action (registered, checked and routed).
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image

from src.card_models import CharacterCard
from src.database import SORT_LABELS, LibraryDatabase
from src.ui.shortcuts import get_action
from src.ui.widgets.chat_bubble import MessageBubble, _plain_html
from src.ui.widgets.command_palette import (
    SHORTCUT_ROLE,
    CommandPalette,
    filter_entries,
    fuzzy_match,
)


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    """An empty library in a temporary directory."""
    return LibraryDatabase(db_path=str(tmp_path / 'library.db'))


def _seed_card(db: LibraryDatabase, tmp_path: Path, name: str) -> int:
    """Add a card with a real PNG behind it and return its id."""
    source = tmp_path / f'{name}.png'
    Image.new('RGB', (16, 16), (30, 60, 90)).save(source, 'PNG')
    card = CharacterCard(name=name, creator='tester')
    card.source_path = str(source)
    return db.add_card(card)


@contextmanager
def _safe_widget(widget):
    """Yield *widget* and tear it down without racing async image loads."""
    from src.ui.widgets.async_image import (
        THUMBNAIL_LOADER_OWNER,
        cancel_pending_image_loads,
    )
    from src.ui.widgets.character_sidebar import SIDEBAR_LOADER_OWNER

    try:
        yield widget
    finally:
        cancel_pending_image_loads(THUMBNAIL_LOADER_OWNER)
        cancel_pending_image_loads(SIDEBAR_LOADER_OWNER)
        from PyQt6.QtCore import QThreadPool

        QThreadPool.globalInstance().waitForDone(5000)
        widget.close()
        widget.deleteLater()
        from PyQt6.QtWidgets import QApplication

        QApplication.processEvents()


# ---------------------------------------------------------------------------
# 1. Incremental stream append
# ---------------------------------------------------------------------------

class TestIncrementalStreamAppend:
    def test_produces_the_same_html_as_a_full_render(self, qapp):
        bubble = MessageBubble(0, 'assistant', 'Aria', '')
        chunks = ['Hello', ', ', 'world', '\nsecond line', ' & <b>']
        for chunk in chunks:
            bubble.append_stream(chunk)
        full = ''.join(chunks)

        assert bubble.text == full
        assert bubble._content_label.text() == _plain_html(full)

        # ... and the same as a bubble that got the whole text in one go.
        reference = MessageBubble(0, 'assistant', 'Aria', full)
        reference.append_stream('')
        assert bubble._content_label.text() == reference._content_label.text()

    def test_escapes_only_the_new_fragment(self, qapp, monkeypatch):
        """The accumulated text must not be re-escaped on every chunk."""
        import src.ui.widgets.chat_bubble as chat_bubble

        seen: list[int] = []
        original = chat_bubble._plain_html

        def _spy(text: str) -> str:
            seen.append(len(text or ''))
            return original(text)

        monkeypatch.setattr(chat_bubble, '_plain_html', _spy)
        bubble = chat_bubble.MessageBubble(0, 'assistant', 'Aria', '')
        seen.clear()   # ignore the constructor's initial render
        for chunk in ['a' * 10, 'b' * 10, 'c' * 10]:
            bubble.append_stream(chunk)

        # Each chunk is escaped on its own - never the whole 30 chars.
        assert seen == [10, 10, 10]

    def test_special_characters_are_escaped_once(self, qapp):
        bubble = MessageBubble(0, 'assistant', 'Aria', '')
        bubble.append_stream('a & b')
        bubble.append_stream(' < c > "d"')
        assert bubble._content_label.text() == 'a &amp; b &lt; c &gt; &quot;d&quot;'
        assert '&amp;amp;' not in bubble._content_label.text()

    def test_newlines_become_line_breaks(self, qapp):
        bubble = MessageBubble(0, 'assistant', 'Aria', '')
        bubble.append_stream('one\ntwo')
        assert bubble._content_label.text() == 'one<br>two'


# ---------------------------------------------------------------------------
# 2. The grid rebuild is bounded
# ---------------------------------------------------------------------------

class TestGridRebuildIsBounded:
    @pytest.fixture
    def library(self, qapp, db, tmp_path):
        from src.ui.library_tab import LibraryTab

        with _safe_widget(LibraryTab(db)) as tab:
            yield tab

    def test_only_one_page_of_thumbnails_is_built(self, qapp, db, tmp_path, library):
        for i in range(25):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library._page_size = 5
        library.load_cards()

        assert len(library._thumbnails) == 5
        assert library._match_count == 25
        assert len(library._all_ids) == 5

    def test_the_status_row_offers_the_remaining_cards(self, qapp, db, tmp_path, library):
        for i in range(25):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library._page_size = 5
        library.load_cards()

        assert not library._grid_status_row.isHidden()
        assert '5 of 25' in library._grid_status.text()
        assert library._load_more_btn.isEnabled()

    def test_load_more_grows_the_grid(self, qapp, db, tmp_path, library):
        for i in range(25):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library._page_size = 5
        library.load_cards()
        library._load_more()

        assert len(library._thumbnails) == 10
        assert len(library._all_ids) == 10
        assert '10 of 25' in library._grid_status.text()

    def test_a_small_result_set_is_shown_completely(self, qapp, db, tmp_path, library):
        for i in range(3):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library.load_cards()

        assert len(library._thumbnails) == 3
        assert library._match_count == 3
        # Nothing is hidden behind a "load more" button.
        assert library._grid_status_row.isHidden()

    def test_the_unbounded_query_is_not_used(self, qapp, db, tmp_path, library,
                                           monkeypatch):
        """The grid must not pull every matching row out of the database."""
        for i in range(25):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        def _boom(*_args, **_kwargs):
            raise AssertionError('the unbounded search() must not be used')

        monkeypatch.setattr(db, 'search', _boom)
        library._page_size = 5
        library.load_cards()

        assert len(library._thumbnails) == 5

    def test_a_card_on_a_later_page_can_be_revealed(self, qapp, db, tmp_path, library):
        ids = [_seed_card(db, tmp_path, f'Hero {i:02d}') for i in range(12)]

        library._page_size = 3
        library.load_cards()
        assert ids[-1] not in library._all_ids

        library.reveal_card(ids[-1])

        assert ids[-1] in library._all_ids
        assert library._selection.selected_ids == [ids[-1]]


# ---------------------------------------------------------------------------
# 2b. The status bar reports the filter result, not the paged-in count
# ---------------------------------------------------------------------------

class TestStatusBarFilterCount:
    @pytest.fixture
    def library(self, qapp, db, tmp_path):
        from src.ui.library_tab import LibraryTab

        with _safe_widget(LibraryTab(db)) as tab:
            yield tab

    @staticmethod
    def _watch(library) -> list[tuple[int, int]]:
        """Record every (matched, library_total) pair the tab publishes."""
        emitted: list[tuple[int, int]] = []
        library.filter_stats_changed.connect(
            lambda matched, total: emitted.append((matched, total))
        )
        return emitted

    def test_the_whole_library_is_reported_when_nothing_is_filtered(
        self, qapp, db, tmp_path, library,
    ):
        for i in range(25):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library._page_size = 5
        library.load_cards()
        emitted = self._watch(library)

        library._apply_filters()

        # 25 cards match, only 5 of them are built as thumbnails.
        assert len(library._thumbnails) == 5
        assert emitted[-1] == (25, 25)

    def test_loading_more_does_not_change_the_reported_count(
        self, qapp, db, tmp_path, library,
    ):
        for i in range(25):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library._page_size = 5
        library.load_cards()
        emitted = self._watch(library)

        library._load_more()

        assert len(library._thumbnails) == 10
        assert emitted[-1] == (25, 25)

    def test_a_filter_reports_the_matches_out_of_the_whole_library(
        self, qapp, db, tmp_path, library,
    ):
        for i in range(25):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library._page_size = 5
        library.load_cards()
        emitted = self._watch(library)

        library._search_edit.setText('Hero 01')
        library._apply_filters()
        library._search_timer.stop()

        # One card matches the filter, out of the 25 in the library.
        assert library._match_count == 1
        assert emitted[-1] == (1, 25)

    def test_a_filter_that_matches_everything_reports_the_whole_library(
        self, qapp, db, tmp_path, library,
    ):
        for i in range(25):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library._page_size = 5
        library.load_cards()
        emitted = self._watch(library)

        library._search_edit.setText('Hero')
        library._apply_filters()
        library._search_timer.stop()

        # All 25 match, so the report is "25 of 25" - not the 5 that
        # happen to be paged in.
        assert emitted[-1] == (25, 25)

    def test_a_deleted_card_leaves_the_reported_count(
        self, qapp, db, tmp_path, library,
    ):
        ids = [_seed_card(db, tmp_path, f'Hero {i:02d}') for i in range(25)]

        library._page_size = 5
        library.load_cards()
        emitted = self._watch(library)

        library.db.remove_card(ids[0], delete_files=True)
        library._remove_thumbnail_in_place(ids[0])

        assert emitted[-1] == (24, 24)


# ---------------------------------------------------------------------------
# 2c. The "cards per page" dropdown
# ---------------------------------------------------------------------------

class TestPageSizeCombo:
    @pytest.fixture
    def library(self, qapp, db, tmp_path):
        from src.ui.library_tab import LibraryTab

        with _safe_widget(LibraryTab(db)) as tab:
            yield tab

    def test_the_standard_choices_are_offered(self, qapp, db, tmp_path, library):
        from src.ui.library_tab import PAGE_SIZE_CHOICES

        values = [
            library._page_size_combo.itemData(i)
            for i in range(library._page_size_combo.count())
        ]
        for _text, value in PAGE_SIZE_CHOICES:
            assert value in values, value
        # 50, 100 and "all" are what the dropdown is for.
        assert 50 in values
        assert 100 in values
        assert 0 in values

    def test_the_default_selection_is_the_configured_size(
        self, qapp, db, tmp_path, library,
    ):
        from src.ui.library_tab import GRID_PAGE_SIZE

        assert library._page_size_combo.currentData() == GRID_PAGE_SIZE
        assert library._page_size == GRID_PAGE_SIZE

    def test_changing_it_reloads_the_grid(self, qapp, db, tmp_path, library):
        for i in range(30):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library.load_cards()
        assert len(library._thumbnails) == 30

        library._page_size_combo.setCurrentIndex(
            library._page_size_combo.findData(25)
        )

        assert library._page_size == 25
        assert len(library._thumbnails) == 25
        assert library._match_count == 30
        # The rest is behind the "Load more" button.
        assert not library._grid_status_row.isHidden()
        assert '25 of 30' in library._grid_status.text()

    def test_all_shows_every_card_at_once(self, qapp, db, tmp_path, library):
        for i in range(25):
            _seed_card(db, tmp_path, f'Hero {i:02d}')

        library._page_size_combo.setCurrentIndex(
            library._page_size_combo.findData(0)
        )
        library.load_cards()

        assert library._page_size == 0
        assert len(library._thumbnails) == 25
        # Nothing is left behind a button.
        assert library._grid_status_row.isHidden()

    def test_the_choice_is_saved(self, qapp, db, tmp_path, library):
        from src.portable_config import get

        library._page_size_combo.setCurrentIndex(
            library._page_size_combo.findData(50)
        )

        assert get('library.page_size') == 50

    def test_a_hand_edited_size_is_offered_too(self, qapp, db, tmp_path, library):
        """A config that names a size off the list must not be lost."""
        from src.portable_config import set_value
        from src.ui.library_tab import LibraryTab

        set_value('library.page_size', 250)
        with _safe_widget(LibraryTab(db)) as tab:
            values = [
                tab._page_size_combo.itemData(i)
                for i in range(tab._page_size_combo.count())
            ]
            assert 250 in values
            assert tab._page_size_combo.currentData() == 250
            assert tab._page_size == 250


# ---------------------------------------------------------------------------
# 3. The command palette
# ---------------------------------------------------------------------------

class TestCommandPalette:
    def _palette(self, qapp):
        from PyQt6.QtGui import QAction

        triggered: list[str] = []
        entries = [
            ('file.import', 'File > Import Cards...', 'Ctrl+I'),
            ('view.sort_rating', 'View > Sort > Rating', ''),
            ('view.statistics', 'View > Statistics...', ''),
        ]
        actions = {}
        for action_id, _label, _shortcut in entries:
            action = QAction(_label, None)
            action.triggered.connect(lambda checked=False, a=action_id: triggered.append(a))
            actions[action_id] = action
        palette = CommandPalette(entries, actions)
        return palette, entries, actions, triggered

    def test_filters_the_entries(self, qapp):
        palette, entries, _actions, _triggered = self._palette(qapp)
        try:
            palette._search.setText('statis')
            assert palette._list.count() == 1
            assert palette.current_action_id() == 'view.statistics'

            palette._search.setText('zzz')
            assert palette._list.count() == 0
        finally:
            palette.close()

    def test_the_shortcut_is_shown_in_a_second_column(self, qapp):
        palette, _entries, _actions, _triggered = self._palette(qapp)
        try:
            item = palette._list.item(0)
            assert item.text() == 'File > Import Cards...'
            assert item.data(SHORTCUT_ROLE) == 'Ctrl+I'
        finally:
            palette.close()

    def test_enter_triggers_the_action_and_closes(self, qapp):
        palette, _entries, _actions, triggered = self._palette(qapp)
        try:
            palette._search.setText('import')
            assert palette.current_action_id() == 'file.import'

            palette.trigger_selected()

            assert triggered == ['file.import']
            assert not palette.isVisible()
        finally:
            palette.close()

    def test_escape_closes_without_triggering(self, qapp):
        from PyQt6.QtCore import QEvent, Qt
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtWidgets import QApplication

        palette, _entries, _actions, triggered = self._palette(qapp)
        try:
            palette.show()
            event = QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(palette._search, event)

            assert triggered == []
            assert not palette.isVisible()
        finally:
            palette.close()

    def test_the_arrow_keys_move_the_selection(self, qapp):
        palette, _entries, _actions, _triggered = self._palette(qapp)
        try:
            assert palette._list.currentRow() == 0
            palette._move_selection(1)
            assert palette._list.currentRow() == 1
            palette._move_selection(-1)
            assert palette._list.currentRow() == 0
        finally:
            palette.close()

    def test_fuzzy_match_finds_the_rating_sort(self):
        assert fuzzy_match('vsr', 'View > Sort > Rating')
        assert fuzzy_match('VSR', 'View > Sort > Rating')
        assert not fuzzy_match('xyz', 'View > Sort > Rating')
        assert fuzzy_match('', 'anything')

    def test_filter_entries_keeps_the_matching_ones(self):
        entries = [
            ('a', 'File > Import Cards...', 'Ctrl+I'),
            ('b', 'View > Sort > Rating', ''),
        ]
        assert [e[0] for e in filter_entries(entries, 'rating')] == ['b']
        assert filter_entries(entries, '') == entries


# ---------------------------------------------------------------------------
# 4. The "Rating" sort action
# ---------------------------------------------------------------------------

class TestRatingSortAction:
    def test_it_is_in_the_shortcut_registry(self):
        action = get_action('view.sort_rating')
        assert action is not None
        assert action.menu_path == 'View/Sort'

    def test_the_library_combo_offers_rating(self, qapp, db):
        from src.ui.library_tab import LibraryTab

        with _safe_widget(LibraryTab(db)) as tab:
            labels = [
                tab._sort_combo.itemText(i)
                for i in range(tab._sort_combo.count())
            ]
            assert 'Rating' in labels
            assert labels == list(SORT_LABELS)

    def test_the_menu_action_is_wired(self, qapp, db):
        from src.ui.main_window import MainWindow

        window = MainWindow(db)
        try:
            action = window._actions['view.sort_rating']
            assert action.isCheckable()

            # The sort action group stays exclusive.
            action.trigger()
            assert window._library_tab._sort_combo.currentText() == 'Rating'
            assert action.isChecked()
            assert not window._actions['view.sort_name'].isChecked()

            # ... and the combo keeps the menu in sync.
            window._library_tab.set_sort_by_label('Name')
            assert window._actions['view.sort_name'].isChecked()
            assert not action.isChecked()
        finally:
            try:
                window._st_status.shutdown()
            except Exception:
                pass
            window.close()
            window.deleteLater()
            from PyQt6.QtWidgets import QApplication

            QApplication.processEvents()

    def test_the_command_palette_action_is_registered(self, qapp, db):
        from src.ui.main_window import MainWindow, _palette_label

        window = MainWindow(db)
        try:
            action = window._actions['view.command_palette']
            assert action.shortcut().toString() == 'Ctrl+K'
            # Ctrl+P is an alias for the same action.
            shortcuts = {
                seq.toString() for seq in action.shortcuts()
            }
            assert shortcuts == {'Ctrl+K', 'Ctrl+P'}

            entries, actions = window._command_palette_entries()
            labels = [label for _id, label, _shortcut in entries]
            assert 'View > Sort > Rating' in labels
            assert actions['view.sort_rating'] is window._actions['view.sort_rating']
            assert _palette_label('View/Sort', 'Sort by Rating') == 'View > Sort > Rating'
        finally:
            try:
                window._st_status.shutdown()
            except Exception:
                pass
            window.close()
            window.deleteLater()
            from PyQt6.QtWidgets import QApplication

            QApplication.processEvents()

    def test_the_palette_only_offers_enabled_actions(self, qapp, db):
        from src.ui.main_window import MainWindow

        window = MainWindow(db)
        try:
            window._actions['edit.undo'].setEnabled(False)
            window._on_command_palette()
            palette = window._command_palette
            assert palette is not None
            offered = [entry[0] for entry in palette.visible_entries]
            assert 'edit.undo' not in offered
            assert 'view.sort_rating' in offered
            palette.close()
        finally:
            try:
                window._st_status.shutdown()
            except Exception:
                pass
            window.close()
            window.deleteLater()
            from PyQt6.QtWidgets import QApplication

            QApplication.processEvents()
