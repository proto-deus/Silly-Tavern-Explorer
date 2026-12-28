"""Regression tests for dialog lifetime around exec() + deleteLater().

WA_DeleteOnClose + exec() destroys a dialog's C++ object as soon as it
closes; any getter called after ``exec()`` returns then raises
"RuntimeError: wrapped C/C++ object has been deleted".  The handlers must
snapshot dialog state *before* scheduling deletion.  These tests drive the
real dialogs through a real (offscreen) event loop so that regression
reintroduces the crash instead of silently passing.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication

from src.ui.widgets.tag_filter_dialog import TagFilterDialog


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


def _add_tag_via_db(tab, tag: str) -> None:
    """Insert a card row carrying one tag (direct DB, no PNG needed)."""
    import json

    with tab.db._conn() as conn:
        conn.execute(
            'INSERT INTO characters (name, source_path, tags) VALUES (?, ?, ?)',
            ('T', f'T-{tag}.png', json.dumps([tag])),
        )


def test_tag_filter_selection_survives_exec(tab, qapp):
    """The reported crash: select a tag, accept, read selection post-exec."""
    _add_tag_via_db(tab, 'fantasy')

    def auto_accept():
        dlg = QApplication.activeModalWidget()
        assert isinstance(dlg, TagFilterDialog)
        for i in range(dlg._list.count()):
            item = dlg._list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == 'fantasy':
                item.setCheckState(Qt.CheckState.Checked)
                break
        dlg.accept()

    # The timer fires inside exec()'s event loop, simulating the user
    # checking a tag and clicking OK.
    QTimer.singleShot(0, auto_accept)

    tab._open_tag_filter_dialog()  # must not raise RuntimeError

    assert tab._selected_filter_tags == {'fantasy'}


def test_tag_filter_cancel_keeps_previous_selection(tab, qapp):
    _add_tag_via_db(tab, 'sci-fi')
    tab._selected_filter_tags = {'keep-me'}

    def auto_reject():
        dlg = QApplication.activeModalWidget()
        assert isinstance(dlg, TagFilterDialog)
        dlg.reject()

    QTimer.singleShot(0, auto_reject)

    tab._open_tag_filter_dialog()

    assert tab._selected_filter_tags == {'keep-me'}
