"""Regression tests for the chat/sidebar polish work.

Covers:
- the Test tab's Auto-Summarize button and the Memories checkbox following
  each other in both directions;
- the shared sidebar's sort-by dropdown (matching the Library tab's) and its
  forwarding of the sort key to the database;
- the incremental tail render on send / new reply (no full rebuild, previous
  assistant's variant controls retired) and the repaint guards around
  full re-renders.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from src.settings_manager import save_provider_models
from tests.test_settings_manager import _FakeSettings


@pytest.fixture
def fake_settings(monkeypatch) -> _FakeSettings:
    fake = _FakeSettings({
        'api/active_provider': 'LM Studio',
        'api/providers/LM Studio/base_url': 'http://localhost:1234/v1',
        'api/providers/LM Studio/model': 'model-b',
        'api/providers/LM Studio/context_size': 4096,
        'api/providers/LM Studio/temperature': 0.7,
        'api/providers/LM Studio/min_p': 0.1,
    })
    monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
    return fake


@pytest.fixture
def tab(qapp, tmp_path, fake_settings):
    from src.database import LibraryDatabase
    from src.ui.test_tab import TestTab

    save_provider_models(
        'LM Studio', ['model-a', 'model-b'], 'http://localhost:1234/v1',
    )
    db = LibraryDatabase(str(tmp_path / 'lib.db'))
    t = TestTab(db)
    yield t
    t._sampling_save_timer.stop()
    t.deleteLater()


class TestAutoSummarizeSync:
    def _open_memory(self, tab):
        # Buttons are disabled until a card is loaded; mirror that state so
        # toolbar clicks behave as they do in the app.
        tab._set_inputs_enabled(True)
        tab._current_id = 1
        tab._on_memory()
        return tab._memory_dialog

    def test_auto_summarize_defaults_on(self, tab):
        assert tab._auto_summarize is True
        assert tab._auto_summarize_btn.isChecked()

    def test_memory_checkbox_updates_toolbar_button(self, tab):
        dlg = self._open_memory(tab)
        assert dlg._auto_check.isChecked()
        dlg._auto_check.setChecked(False)
        assert tab._auto_summarize is False
        assert not tab._auto_summarize_btn.isChecked()
        dlg._auto_check.setChecked(True)
        assert tab._auto_summarize is True
        assert tab._auto_summarize_btn.isChecked()

    def test_toolbar_button_updates_memory_checkbox(self, tab):
        dlg = self._open_memory(tab)
        tab._auto_summarize_btn.click()
        assert tab._auto_summarize is False
        assert not dlg._auto_check.isChecked()
        tab._auto_summarize_btn.click()
        assert tab._auto_summarize is True
        assert dlg._auto_check.isChecked()

    def test_dialog_opened_later_shows_current_state(self, tab):
        tab._set_inputs_enabled(True)
        tab._current_id = 1
        tab._auto_summarize_btn.click()
        tab._on_memory()
        assert not tab._memory_dialog._auto_check.isChecked()


class TestMemoryAttributeCheckboxes:
    """The Persistent Attributes table's leading On checkbox per row."""

    def _dialog(self, tab):
        from src.chat_sessions import new_attribute_entry

        tab._set_inputs_enabled(True)
        tab._current_id = 1
        tab._on_memory()
        dlg = tab._memory_dialog
        dlg.set_attributes([
            new_attribute_entry('Setting', 'tavern'),
            new_attribute_entry('Char mood', 'smug'),
        ])
        return dlg

    def test_table_has_leading_checkbox_column(self, tab):
        from PyQt6.QtCore import Qt

        dlg = self._dialog(tab)
        assert dlg._attr_table.columnCount() == 4
        assert dlg._attr_table.horizontalHeaderItem(0).text() == 'On'
        assert dlg._attr_table.horizontalHeaderItem(1).text() == 'Attribute'
        for row in range(2):
            item = dlg._attr_table.item(row, 0)
            assert item.checkState() == Qt.CheckState.Checked

    def test_unchecking_row_disables_attribute(self, tab):
        from PyQt6.QtCore import Qt

        dlg = self._dialog(tab)
        dlg._attr_table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
        assert tab._attributes[1]['enabled'] is False
        assert tab._attributes[0]['enabled'] is True
        # Re-enabling round-trips through the same path.
        dlg._attr_table.item(1, 0).setCheckState(Qt.CheckState.Checked)
        assert tab._attributes[1]['enabled'] is True


class TestMemoryDialogCompactness:
    """The dialog must open compact: an unwrapped hint label drags it wide."""

    def test_opens_compact_with_wrapped_hint(self, tab):
        from PyQt6.QtWidgets import QLabel

        tab._set_inputs_enabled(True)
        tab._current_id = 1
        tab._on_memory()
        dlg = tab._memory_dialog
        hints = dlg.findChildren(QLabel)
        assert hints
        assert all(h.wordWrap() for h in hints)
        # The opened size is set explicitly; the hint's size hint (unwrapped:
        # screen-wide) must not drive it.
        assert dlg.width() <= 680
        assert dlg.height() <= 560

    def test_attribute_rows_stay_single_line(self, tab):
        from src.chat_sessions import default_attributes

        tab._set_inputs_enabled(True)
        tab._current_id = 1
        tab._on_memory()
        dlg = tab._memory_dialog
        dlg.set_attributes(default_attributes())
        heights = [
            dlg._attr_table.rowHeight(r) for r in range(dlg._attr_table.rowCount())
        ]
        # Multi-line rows would push all but one attribute out of view.
        assert heights and max(heights) <= 36


class TestSidebarSort:
    def _sidebar(self):
        from src.ui.widgets.character_sidebar import CharacterSidebar

        db = MagicMock()
        db.get_all.return_value = []
        sidebar = CharacterSidebar(db)
        return sidebar, db

    def test_sort_options_match_library_tab_labels(self):
        from src.database import SORT_LABELS

        sidebar, _ = self._sidebar()
        labels = [sidebar._sort_combo.itemText(i) for i in range(sidebar._sort_combo.count())]
        assert labels == list(SORT_LABELS)

    def test_every_sort_label_is_whitelisted(self):
        from src.database import SORT_LABELS, LibraryDatabase

        assert set(SORT_LABELS.values()) <= set(LibraryDatabase._SORT_WHITELIST)

    def test_default_load_sorts_by_name(self):
        sidebar, db = self._sidebar()
        sidebar.load_cards()
        assert db.get_all.call_args.kwargs['sort_by'] == 'name'

    def test_changing_sort_reloads_with_that_key(self):
        sidebar, db = self._sidebar()
        sidebar.load_cards()
        sidebar._sort_combo.setCurrentText('Rating')
        assert db.get_all.call_args.kwargs['sort_by'] == 'rating'
        sidebar._sort_combo.setCurrentText('Date Added')
        assert db.get_all.call_args.kwargs['sort_by'] == 'date_added'

    def test_favorites_filter_still_passed_through(self):
        sidebar, db = self._sidebar()
        sidebar._favorites_check.setChecked(True)
        assert db.get_all.call_args.kwargs['favorites_only'] is True


class TestChatTailRender:
    def _seed(self, tab):
        tab._auto_scroll = True
        tab._at_bottom = True
        tab._messages = [
            {'role': 'assistant', 'content': 'Hello there', 'ts': ''},
            {'role': 'user', 'content': 'Hi', 'ts': ''},
        ]
        tab._render_history()

    def test_new_reply_appends_without_rebuilding_old_bubbles(self, tab):
        self._seed(tab)
        old = list(tab._bubbles)
        tab._messages.append({'role': 'assistant', 'content': 'Reply', 'ts': ''})
        tab._append_message_tail()
        assert len(tab._bubbles) == 3
        assert tab._bubbles[0] is old[0]
        assert tab._bubbles[1] is old[1]

    def test_new_reply_retires_previous_assistant_controls(self, tab):
        self._seed(tab)
        first = tab._bubbles[0]
        assert any(b.text() == 'Regenerate' for b in first._buttons)
        tab._messages.append({'role': 'assistant', 'content': 'Reply', 'ts': ''})
        tab._append_message_tail()
        assert all(b.isHidden() for b in first._action_buttons)
        assert any(b.text() == 'Regenerate' for b in tab._bubbles[2]._buttons)

    def test_send_keeps_last_assistant_controls(self, tab):
        self._seed(tab)
        first = tab._bubbles[0]
        tab._messages.append({'role': 'user', 'content': 'Again', 'ts': ''})
        tab._append_message_tail()
        assert any(
            b.text() == 'Regenerate' and not b.isHidden() for b in first._buttons
        )
        assert tab._bubbles[2]._action_buttons == []

    def test_desynced_bubbles_fall_back_to_full_render(self, tab):
        self._seed(tab)
        tab._add_bubble(9, {'role': 'assistant', 'content': 'partial', 'ts': ''})
        tab._messages.append({'role': 'user', 'content': 'again', 'ts': ''})
        tab._append_message_tail()
        assert len(tab._bubbles) == len(tab._messages)
        assert [b.text for b in tab._bubbles] == [m['content'] for m in tab._messages]

    def test_render_history_leaves_repaints_enabled(self, tab):
        self._seed(tab)
        assert tab._chat_scroll.updatesEnabled()
        assert tab._rebuilding is False

    def test_scroll_follow_suppressed_while_rebuilding(self, tab):
        self._seed(tab)
        scrolled = []
        tab._scroll_to_bottom = lambda: scrolled.append(1)
        tab._rebuilding = True
        tab._at_bottom = True
        tab._follow_if_at_bottom(0, 100)
        assert scrolled == []
        tab._rebuilding = False
        tab._follow_if_at_bottom(0, 100)
        assert scrolled == [1]


# ---------------------------------------------------------------------------
# The Lorebooks tab's left panel buttons
# ---------------------------------------------------------------------------


class TestLorebooksPanelButtons:
    def test_duplicate_sits_below_new_and_delete(self, qapp):
        """Duplicate moved under the New/Delete row: the three buttons no
        longer squeeze into one line, and Import/Export keep their own row
        below it."""
        from unittest.mock import MagicMock

        from PyQt6.QtWidgets import QPushButton

        from src.ui.widgets.lorebooks_tab import LorebooksTab

        tab = LorebooksTab(MagicMock())
        try:
            panel = tab._book_list.parentWidget()
            layout = panel.layout()
            rows = []            # the panel's button rows, top to bottom
            for i in range(layout.count()):
                inner = layout.itemAt(i).layout()
                if inner is None:
                    continue
                texts = {
                    inner.itemAt(j).widget().text()
                    for j in range(inner.count())
                    if isinstance(inner.itemAt(j).widget(), QPushButton)
                }
                if texts:
                    rows.append(texts)
            assert {'New', 'Delete'} in rows
            assert {'Duplicate'} in rows
            assert {'Import...', 'Export...'} in rows
            assert rows.index({'New', 'Delete'}) < rows.index({'Duplicate'})
            assert rows.index({'Duplicate'}) < rows.index({'Import...', 'Export...'})
        finally:
            tab.deleteLater()
