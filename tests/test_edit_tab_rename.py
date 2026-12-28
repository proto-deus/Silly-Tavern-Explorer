"""Tests for the Edit tab's save flow with file renaming.

When the character name is changed and the card is saved, ``db.update_card``
is asked to rename the backing file (``rename_file_on_name_change=True``)
and the editor reloads the card from disk so the form, header and
in-memory card all reflect the saved state.
"""
from __future__ import annotations

import os
from unittest.mock import MagicMock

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


def _card_png(tmp_path, filename: str, name: str):
    from PIL import Image

    data = {
        'spec': 'chara_card_v2',
        'spec_version': '2.0',
        'name': name,
        'data': {
            'name': name,
            'description': f'Card for {name}.',
            'extensions': {'talkativeness': 0.5},
        },
    }
    png = tmp_path / filename
    Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(png, 'PNG')
    write_chara_card_dual(png, png, data)
    return png


def _entry(char_id: int, png_path, name: str) -> dict:
    return {
        'id': char_id,
        'name': name,
        'source_path': str(png_path),
        'thumbnail_path': '',
        'is_favorite': 0,
        'user_notes': '',
    }


class TestSaveWithRename:
    def test_save_requests_file_rename(self, edit_tab, tmp_path):
        old_png = _card_png(tmp_path, 'old.png', 'Old Name')
        edit_tab.db.get_by_id.return_value = _entry(7, old_png, 'Old Name')
        edit_tab.load_card_by_id(7)

        edit_tab._name_edit.setText('New Name')
        edit_tab.save()

        edit_tab.db.update_card.assert_called_once()
        args, kwargs = edit_tab.db.update_card.call_args
        assert args[0] == 7
        assert args[1].name == 'New Name'
        assert kwargs.get('rename_file_on_name_change') is True

    def test_save_reloads_editor_with_renamed_file(self, edit_tab, tmp_path):
        old_png = _card_png(tmp_path, 'Old_Name_abc12345.png', 'Old Name')
        # The DB layer produces this renamed file; simulate its result.
        new_png = _card_png(tmp_path, 'New_Name_deadbeef.png', 'New Name')
        entry_old = _entry(7, old_png, 'Old Name')
        entry_new = dict(entry_old, source_path=str(new_png), name='New Name')
        edit_tab.db.get_by_id.side_effect = [entry_old, entry_new]
        edit_tab.load_card_by_id(7)

        emitted = []
        edit_tab.card_updated.connect(emitted.append)

        edit_tab._name_edit.setText('New Name')
        assert edit_tab.is_dirty()
        assert edit_tab.save() is True

        # Editor was refreshed from the renamed file on disk.
        assert edit_tab._name_edit.text() == 'New Name'
        assert edit_tab._header.text() == 'Editing: New Name'
        assert edit_tab._current_card is not None
        assert edit_tab._current_card.source_path == str(new_png)
        assert edit_tab._form_loaded_for_id == 7
        assert not edit_tab.is_dirty()
        assert emitted == [7]

    def test_failed_save_does_not_reload(self, edit_tab, tmp_path):
        old_png = _card_png(tmp_path, 'old.png', 'Old Name')
        edit_tab.db.get_by_id.return_value = _entry(7, old_png, 'Old Name')
        edit_tab.load_card_by_id(7)
        edit_tab.db.update_card.side_effect = RuntimeError('disk full')

        edit_tab._name_edit.setText('New Name')
        from unittest.mock import patch
        with patch('src.ui.edit_tab.QMessageBox'):
            assert edit_tab.save() is False

        assert edit_tab._name_edit.text() == 'New Name'
        assert edit_tab.is_dirty()

    def test_save_persists_user_notes(self, edit_tab, tmp_path):
        """Regression: the notes field was once only written by a separate
        'Save Notes' button (since removed), so Ctrl+S saved everything
        *except* the notes and the reload then discarded the typed text."""
        old_png = _card_png(tmp_path, 'old.png', 'Old Name')
        edit_tab.db.get_by_id.return_value = _entry(7, old_png, 'Old Name')
        edit_tab.load_card_by_id(7)

        edit_tab._user_notes_edit.setPlainText('remember the milk')
        edit_tab._name_edit.setText('Renamed')
        assert edit_tab.save() is True

        edit_tab.db.set_user_notes.assert_called_once_with(7, 'remember the milk')


class TestUndoIntegration:
    """Regression: Ctrl+Z within the debounce window discarded keystrokes,
    and Ctrl+S destroyed the whole undo history."""

    def test_undo_flushes_pending_edits(self, edit_tab, tmp_path):
        old_png = _card_png(tmp_path, 'old.png', 'Old Name')
        edit_tab.db.get_by_id.return_value = _entry(7, old_png, 'Old Name')
        edit_tab.load_card_by_id(7)

        # Establish an undoable step.
        edit_tab._name_edit.setText('Step 1')
        edit_tab._commit_undo_snapshot()
        # Typed but NOT yet committed (debounce still pending).
        edit_tab._name_edit.setText('Step 2')

        edit_tab.undo()

        # The uncommitted keystrokes were folded in, then undone - not lost
        # to a cancelled timer.
        assert edit_tab._name_edit.text() == 'Step 1'
        edit_tab.redo()
        assert edit_tab._name_edit.text() == 'Step 2'

    def test_save_preserves_the_undo_history(self, edit_tab, tmp_path):
        old_png = _card_png(tmp_path, 'old.png', 'Old Name')
        edit_tab.db.get_by_id.return_value = _entry(7, old_png, 'Old Name')
        edit_tab.load_card_by_id(7)

        edit_tab._name_edit.setText('Step 1')
        edit_tab._commit_undo_snapshot()
        edit_tab._name_edit.setText('Step 2')
        edit_tab._commit_undo_snapshot()
        assert edit_tab.save() is True

        # Ctrl+S must not wipe the history.
        assert edit_tab._undo_stack.can_undo
        edit_tab.undo()
        assert edit_tab._name_edit.text() == 'Step 1'
