"""Regression tests for the Library tab's detail-panel buttons.

``clicked`` delivers its checked-state bool to any slot that can accept an
argument.  The detail-panel handlers take an optional ``char_id``, so a
direct ``clicked.connect(handler)`` fed that bool into the parameter:
``db.toggle_favorite(False)`` raised "Character ID False not found", and a
checked click would have passed ``True`` - which SQLite binds as id 1.
The connections must drop the bool; these tests click the real buttons
offscreen and assert what reached the database.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QApplication


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def tab(qapp, tmp_path):
    from src.database import LibraryDatabase
    from src.ui.library_tab import LibraryTab

    (tmp_path / 'library').mkdir(exist_ok=True)
    (tmp_path / 'thumbnails').mkdir(exist_ok=True)
    db = LibraryDatabase(tmp_path / 'lib.db')
    return LibraryTab(db)


@pytest.fixture
def error_boxes(monkeypatch):
    """Record error dialogs instead of blocking the test on a modal."""
    from src.ui import library_tab

    shown: list[tuple] = []
    monkeypatch.setattr(
        library_tab.QMessageBox, 'critical',
        lambda *args, **kwargs: shown.append(args),
    )
    return shown


def _insert_card(tab, name: str = 'Fav Hero') -> int:
    with tab.db._conn() as conn:
        cursor = conn.execute(
            'INSERT INTO characters (name, source_path, tags) VALUES (?, ?, ?)',
            (name, f'{name}.png', json.dumps([])),
        )
        conn.commit()
        return cursor.lastrowid


class TestFavoriteButton:
    def test_unchecked_click_toggles_the_selected_card(self, tab, error_boxes):
        """An unchecked button emits clicked(True), which SQLite would bind
        as card id 1 - the bug silently toggled the wrong card when the
        selection happened to be id 1, and "Character ID True not found"
        otherwise.  The click must act on the selection, not the bool."""
        _insert_card(tab, 'Filler')  # id 1: never the selected card here
        char_id = _insert_card(tab, 'Fav Hero')
        tab._selected_id = char_id
        tab._fav_btn.setEnabled(True)

        tab._fav_btn.click()

        assert tab.db.get_by_id(char_id)['is_favorite'] == 1
        assert tab.db.get_by_id(char_id - 1)['is_favorite'] == 0
        assert error_boxes == []

    def test_checked_click_toggles_back_off(self, tab, error_boxes):
        """A checked button emits clicked(False): "Character ID False not
        found" - the error the bug was reported with."""
        _insert_card(tab, 'Filler')
        char_id = _insert_card(tab, 'Fav Hero')
        tab._selected_id = char_id
        tab._fav_btn.setEnabled(True)
        tab.db.set_favorite(char_id, True)
        tab._fav_btn.setChecked(True)  # the detail pane shows the favorite

        tab._fav_btn.click()

        assert tab.db.get_by_id(char_id)['is_favorite'] == 0
        assert tab.db.get_by_id(char_id - 1)['is_favorite'] == 0
        assert error_boxes == []

    def test_click_without_selection_is_ignored(self, tab, error_boxes):
        tab._fav_btn.setEnabled(True)

        tab._fav_btn.click()

        with tab.db._conn() as conn:
            count = conn.execute('SELECT COUNT(*) FROM characters').fetchone()[0]
        assert count == 0
        assert error_boxes == []


class TestSiblingButtons:
    """The same bool leak silently disabled several sibling buttons."""

    def test_delete_button_reaches_the_selected_card(self, tab, monkeypatch):
        char_id = _insert_card(tab)
        tab._selected_id = char_id
        tab._delete_btn.setEnabled(True)

        from src.ui import library_tab

        asked: list[tuple] = []
        monkeypatch.setattr(
            library_tab.QMessageBox, 'question',
            lambda *args, **kwargs: asked.append(args)
            or library_tab.QMessageBox.StandardButton.No,
        )
        tab._delete_btn.click()

        # The confirm dialog must name the selected card, not silently
        # no-op on a bool id.
        assert asked and 'Fav Hero' in asked[0][2]
        assert tab.db.get_by_id(char_id) is not None

    def test_open_folder_button_reaches_the_selected_card(self, tab, error_boxes, monkeypatch):
        char_id = _insert_card(tab)
        tab._selected_id = char_id
        tab._open_folder_btn.setEnabled(True)

        from src.ui import library_tab

        warnings: list[str] = []
        monkeypatch.setattr(
            library_tab.QMessageBox, 'warning',
            lambda *args, **kwargs: warnings.append(args[1]),
        )
        tab._open_folder_btn.click()

        # The source file does not exist, so the handler warns instead of
        # silently returning (which is what a bool char_id used to cause).
        assert warnings == ['Open Folder']
        assert error_boxes == []
