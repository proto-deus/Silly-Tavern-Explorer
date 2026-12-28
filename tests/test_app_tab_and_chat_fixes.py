"""Tests for the settings App tab, edit-tab layout, and chat delete changes.

Covers:
- the settings dialog's renamed App tab with the logging checkbox and the
  font-size field (plus the live app-log toggle helper);
- the Edit tab's removed "Save Notes" button, the version field sharing the
  talkativeness row, and the Character Book button sitting between the
  creator name field and the Extensions button;
- the Test tab's Delete button deleting only the currently displayed
  response when several alternatives (New >) exist at the same depth;
- the Auto-Memory button rename.
"""
from __future__ import annotations

import logging
import os
from unittest.mock import MagicMock

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.test_settings_manager import _FakeSettings


# ---- settings ---------------------------------------------------------

class TestAppLogSetting:
    def test_logging_enabled_roundtrip(self, monkeypatch):
        from src.settings_manager import load_logging_enabled, save_logging_enabled

        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        assert load_logging_enabled() is True  # default on
        save_logging_enabled(False)
        assert load_logging_enabled() is False
        save_logging_enabled(True)
        assert load_logging_enabled() is True

    def test_apply_logging_enabled_toggles_file_handler(self, monkeypatch, tmp_path):
        from src.settings_manager import apply_logging_enabled

        log_path = tmp_path / 'app.log'
        monkeypatch.setattr(
            'src.settings_manager.app_log_path', lambda: log_path,
        )
        root = logging.getLogger()
        before = list(root.handlers)
        old_level = root.level
        root.setLevel(logging.INFO)

        def _log_handlers():
            return [
                h for h in root.handlers
                if isinstance(h, logging.FileHandler)
                and getattr(h, 'baseFilename', '') == str(log_path)
            ]

        try:
            apply_logging_enabled(True)
            file_handlers = _log_handlers()
            assert len(file_handlers) == 1

            # The added handler actually writes.
            logging.getLogger('log-toggle-test').info('hello log')
            for h in root.handlers:
                h.flush()
            assert 'hello log' in log_path.read_text(encoding='utf-8')

            apply_logging_enabled(False)
            assert not _log_handlers()
            # The removed handler was closed, not leaked.
            file_handlers[0].close()
        finally:
            root.setLevel(old_level)
            for handler in list(root.handlers):
                if handler not in before:
                    root.removeHandler(handler)
                    if isinstance(handler, logging.FileHandler):
                        handler.close()


class TestAppSettingsTab:
    def _dialog(self, qapp, monkeypatch, **stored):
        fake = _FakeSettings(stored)
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.settings_dialog import SettingsDialog

        dlg = SettingsDialog()
        yield dlg
        dlg.deleteLater()

    def test_the_tab_is_called_app_not_editor(self, qapp, monkeypatch):
        for dlg in self._dialog(qapp, monkeypatch):
            labels = [dlg._tabs.tabText(i) for i in range(dlg._tabs.count())]
            assert 'App' in labels
            assert 'Editor' not in labels

    def test_the_app_tab_holds_logging_and_font_size(self, qapp, monkeypatch):
        for dlg in self._dialog(qapp, monkeypatch):
            panel = dlg._app_panel
            assert panel._logging.isChecked() is True
            assert panel._font_size.value() == 13

    def test_font_size_field_respects_the_stored_value(self, qapp, monkeypatch):
        for dlg in self._dialog(
            qapp, monkeypatch, **{'ui/font_size': 17},
        ):
            assert dlg._app_panel.font_size() == 17

    def test_disabled_logging_starts_unchecked(self, qapp, monkeypatch):
        for dlg in self._dialog(
            qapp, monkeypatch, **{'logging/enabled': 'false'},
        ):
            assert dlg._app_panel._logging.isChecked() is False


class _FakeResetBox:
    """Stand-in for the QMessageBox._reset_all shows; records its scope."""

    confirm = True
    last = None

    class Icon:
        Warning = 'warning'

    class ButtonRole:
        AcceptRole = 'accept'
        RejectRole = 'reject'

    def __init__(self, parent=None):
        self._buttons = []
        self.informative = ''
        _FakeResetBox.last = self

    def setIcon(self, icon):
        self.icon = icon

    def setWindowTitle(self, title):
        self.title = title

    def setText(self, text):
        self.text = text

    def setInformativeText(self, text):
        self.informative = text

    def addButton(self, text, role):
        self._buttons.append(text)
        return text

    def setDefaultButton(self, button):
        pass

    def exec(self):
        self.clicked = (
            self._buttons[0] if _FakeResetBox.confirm else self._buttons[-1]
        )
        return 0

    def clickedButton(self):
        return self.clicked


class TestResetAllSettingsDialog:
    """The footer "Reset All Settings" button and its confirmation."""

    def _dialog(self, qapp, monkeypatch, **stored):
        fake = _FakeSettings(stored)
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.settings_dialog import SettingsDialog

        dlg = SettingsDialog()
        yield dlg
        dlg.deleteLater()

    def test_footer_button_shows_on_every_tab(self, qapp, monkeypatch):
        for dlg in self._dialog(qapp, monkeypatch):
            for index in range(dlg._tabs.count()):
                dlg._tabs.setCurrentIndex(index)
                assert dlg._reset_all_btn.isVisibleTo(dlg)

    def test_reset_page_restores_only_the_selected_page(self, qapp, monkeypatch):
        from src import ai_prompts

        for dlg in self._dialog(qapp, monkeypatch):
            panel = dlg._prompts_panel
            panel._prompt_combo.setCurrentIndex(0)
            page = panel._stack.currentWidget()
            assert page._keys == ['impersonate_user', 'continue_user']
            page._edits['impersonate_user'].setPlainText('custom text')
            panel._reset_page_btn.click()
            assert page._edits['impersonate_user'].toPlainText() == (
                ai_prompts.default_prompt('impersonate_user')
            )

    def test_cancel_leaves_everything_alone(self, qapp, monkeypatch):
        for dlg in self._dialog(qapp, monkeypatch):
            monkeypatch.setattr(
                'src.ui.widgets.settings_dialog.QMessageBox', _FakeResetBox,
            )
            _FakeResetBox.confirm = False
            calls = []
            monkeypatch.setattr(
                'src.settings_manager.reset_all_settings',
                lambda: calls.append(1),
            )
            dlg._reset_all()
            assert not calls
            box = _FakeResetBox.last
            assert box.title == 'Reset All Settings'
            assert 'cannot be undone' in box.informative

    def test_confirm_resets_and_closes_the_dialog(self, qapp, monkeypatch):
        for dlg in self._dialog(qapp, monkeypatch):
            monkeypatch.setattr(
                'src.ui.widgets.settings_dialog.QMessageBox', _FakeResetBox,
            )
            _FakeResetBox.confirm = True
            calls = []
            monkeypatch.setattr(
                'src.settings_manager.reset_all_settings',
                lambda: calls.append(1),
            )
            monkeypatch.setattr(
                'src.settings_manager.apply_logging_enabled', lambda e: None,
            )
            monkeypatch.setattr(
                'src.settings_manager.load_logging_enabled', lambda: True,
            )
            from PyQt6.QtWidgets import QDialog

            dlg._reset_all()
            assert calls == [1]
            assert dlg.result() == QDialog.DialogCode.Accepted


# ---- edit tab layout --------------------------------------------------

@pytest.fixture
def edit_tab(qapp):
    from src.ui.edit_tab import EditTab

    tab = EditTab(MagicMock())
    yield tab
    tab.deleteLater()


def _row_of(widget):
    """The layout that directly holds *widget* (rows are nested in the form)."""
    stack = [widget.parentWidget().layout()]
    while stack:
        lay = stack.pop()
        if lay is None:
            continue
        for i in range(lay.count()):
            item = lay.itemAt(i)
            if item is None:
                continue
            if item.widget() is widget:
                return lay
            if item.layout() is not None:
                stack.append(item.layout())
    raise AssertionError('row layout not found')


class TestEditTabLayout:
    def test_the_save_notes_button_is_gone(self, edit_tab):
        buttons = [b.text() for b in edit_tab.findChildren(type(edit_tab._fav_btn))]
        assert 'Save Notes' not in buttons

    def test_version_lives_in_the_talkativeness_row(self, edit_tab):
        """The version edit's row also holds the talkativeness spin."""
        row = _row_of(edit_tab._version_edit)
        widgets = [row.itemAt(i).widget() for i in range(row.count())]
        assert edit_tab._talk_spin in widgets
        # And the creator row no longer holds it.
        creator_widgets = [
            _row_of(edit_tab._creator_edit).itemAt(i).widget()
            for i in range(_row_of(edit_tab._creator_edit).count())
        ]
        assert edit_tab._version_edit not in creator_widgets

    def test_character_book_sits_between_creator_and_extensions(self, edit_tab):
        row = _row_of(edit_tab._creator_edit)
        widgets = [row.itemAt(i).widget() for i in range(row.count())]
        assert widgets.index(edit_tab._char_book_btn) \
            == widgets.index(edit_tab._creator_edit) + 1
        assert widgets.index(edit_tab._extensions_btn) \
            == widgets.index(edit_tab._char_book_btn) + 1


# ---- test tab: auto-memory rename -------------------------------------

@pytest.fixture
def fake_settings(monkeypatch):
    fake = _FakeSettings({
        'api/active_provider': 'LM Studio',
        'api/providers/LM Studio/base_url': 'http://localhost:1234/v1',
        'api/providers/LM Studio/model': 'model-b',
    })
    monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
    return fake


@pytest.fixture
def chat_tab(qapp, tmp_path, fake_settings):
    from src.database import LibraryDatabase
    from src.ui.test_tab import TestTab

    db = LibraryDatabase(str(tmp_path / 'lib.db'))
    t = TestTab(db)
    yield t
    t._sampling_save_timer.stop()
    t.deleteLater()


class TestAutoMemoryRename:
    def test_the_button_says_auto_memory(self, chat_tab):
        assert chat_tab._auto_summarize_btn.text() == 'Auto-Memory'

    def test_the_old_label_is_gone(self, chat_tab):
        buttons = [b.text() for b in chat_tab.findChildren(type(chat_tab._memory_btn))]
        assert 'Auto-Summarize' not in buttons


# ---- test tab: delete only the displayed variant -----------------------

class TestDeleteDisplayedVariant:
    def _chat(self, chat_tab):
        chat_tab._set_inputs_enabled(True)
        chat_tab._current_id = 1
        chat_tab._card = MagicMock()
        chat_tab._card.name = 'Hero'

    def test_delete_with_alternates_removes_only_the_displayed_one(
        self, chat_tab, monkeypatch,
    ):
        self._chat(chat_tab)
        chat_tab._messages = [
            {'role': 'user', 'content': 'hi'},
            {
                'role': 'assistant', 'content': 'try 2',
                'variants': ['try 1', 'try 2', 'try 3'], 'variant_pos': 1,
            },
            {'role': 'user', 'content': 'and more'},
        ]
        chat_tab._render_history()
        monkeypatch.setattr(
            'src.ui.test_tab.QMessageBox.question',
            lambda *a, **k: __import__('PyQt6.QtWidgets', fromlist='QMessageBox')
            .QMessageBox.StandardButton.Yes,
        )

        chat_tab._on_delete_message(1)

        assert len(chat_tab._messages) == 3  # later message kept
        msg = chat_tab._messages[1]
        assert msg['variants'] == ['try 1', 'try 3']
        assert msg['variant_pos'] == 1
        assert msg['content'] == 'try 3'

    def test_delete_of_last_variant_points_at_the_previous_one(
        self, chat_tab, monkeypatch,
    ):
        self._chat(chat_tab)
        chat_tab._messages = [
            {'role': 'user', 'content': 'hi'},
            {
                'role': 'assistant', 'content': 'try 2',
                'variants': ['try 1', 'try 2'], 'variant_pos': 1,
            },
        ]
        chat_tab._render_history()
        monkeypatch.setattr(
            'src.ui.test_tab.QMessageBox.question',
            lambda *a, **k: __import__('PyQt6.QtWidgets', fromlist='QMessageBox')
            .QMessageBox.StandardButton.Yes,
        )

        chat_tab._on_delete_message(1)

        msg = chat_tab._messages[1]
        assert msg['variants'] == ['try 1']
        assert msg['variant_pos'] == 0
        assert msg['content'] == 'try 1'

    def test_delete_without_alternates_still_truncates(
        self, chat_tab, monkeypatch,
    ):
        self._chat(chat_tab)
        chat_tab._messages = [
            {'role': 'user', 'content': 'one'},
            {'role': 'assistant', 'content': 'two'},
            {'role': 'user', 'content': 'three'},
        ]
        chat_tab._render_history()
        monkeypatch.setattr(
            'src.ui.test_tab.QMessageBox.question',
            lambda *a, **k: __import__('PyQt6.QtWidgets', fromlist='QMessageBox')
            .QMessageBox.StandardButton.Yes,
        )

        chat_tab._on_delete_message(1)

        assert len(chat_tab._messages) == 1
        assert chat_tab._messages[0]['content'] == 'one'

    def test_declining_variant_delete_changes_nothing(
        self, chat_tab, monkeypatch,
    ):
        self._chat(chat_tab)
        chat_tab._messages = [
            {'role': 'user', 'content': 'hi'},
            {
                'role': 'assistant', 'content': 'try 1',
                'variants': ['try 1', 'try 2'], 'variant_pos': 0,
            },
        ]
        chat_tab._render_history()
        from PyQt6.QtWidgets import QMessageBox
        monkeypatch.setattr(
            'src.ui.test_tab.QMessageBox.question',
            lambda *a, **k: QMessageBox.StandardButton.No,
        )

        chat_tab._on_delete_message(1)

        msg = chat_tab._messages[1]
        assert msg['variants'] == ['try 1', 'try 2']
        assert msg['variant_pos'] == 0

    def test_corrupt_variant_pos_does_not_crash(self, chat_tab, monkeypatch):
        self._chat(chat_tab)
        chat_tab._messages = [
            {'role': 'user', 'content': 'hi'},
            {
                'role': 'assistant', 'content': 'try 2',
                'variants': ['try 1', 'try 2'], 'variant_pos': 'bogus',
            },
        ]
        chat_tab._render_history()
        monkeypatch.setattr(
            'src.ui.test_tab.QMessageBox.question',
            lambda *a, **k: __import__('PyQt6.QtWidgets', fromlist='QMessageBox')
            .QMessageBox.StandardButton.Yes,
        )

        chat_tab._on_delete_message(1)

        msg = chat_tab._messages[1]
        # 'bogus' falls back to the newest (pos 1) and that one is deleted.
        assert msg['variants'] == ['try 1']
        assert msg['content'] == 'try 1'
