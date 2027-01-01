"""Regression tests for the Library tab layout polish.

Covers:
- the toolbar row: Full text / Fuzzy between the search box and the renamed
  Import button, Find Duplicates before Refresh;
- the filter row: a labeled Collection dropdown, chip-styled labels and
  checkboxes, Favorites only pinned to the far right, no "Manage..." button;
- the tag-filter bar hugging its rows instead of reserving empty space;
- the detail-pane button row: no Edit button, "Add to collection" left of
  the Collections button (a plain button that opens the manager dialog);
- the divider line above the card grid matching the one below it, and the
  taller detail sections.
"""
from __future__ import annotations

import os
import re

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import QEvent, QPointF, QTimer, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)


@pytest.fixture
def tab(qapp, tmp_path):
    from src.database import LibraryDatabase
    from src.ui.library_tab import LibraryTab

    db = LibraryDatabase(str(tmp_path / 'lib.db'))
    t = LibraryTab(db)
    yield t
    t.deleteLater()


def _row_widgets(layout) -> list:
    """The direct child widgets of *layout*, in layout order."""
    widgets = []
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item is not None and item.widget() is not None:
            widgets.append(item.widget())
    return widgets


def _labels(widgets: list) -> list:
    """A comparable label per widget: text where there is one, else its role."""
    out = []
    for w in widgets:
        if isinstance(w, QLineEdit):
            out.append('search')
        elif isinstance(w, QComboBox):
            out.append('combo')
        elif hasattr(w, 'text'):
            out.append(w.text())
        else:
            out.append(type(w).__name__)
    return out


def _toolbar_row(tab) -> list:
    return _row_widgets(tab.layout().itemAt(0).layout())


def _filter_row(tab) -> list:
    return _row_widgets(tab.layout().itemAt(1).layout())


def _detail_button_row(tab) -> list:
    """The button row inside the detail pane (nested under the detail layout)."""
    detail_layout = tab._fav_btn.parentWidget().layout()
    for i in range(detail_layout.count()):
        item = detail_layout.itemAt(i)
        if item is not None and item.layout() is not None:
            widgets = _row_widgets(item.layout())
            if tab._fav_btn in widgets:
                return widgets
    raise AssertionError('detail button row not found')


def _scroll_area_of(widget) -> QScrollArea:
    w = widget.parentWidget()
    while w is not None and not isinstance(w, QScrollArea):
        w = w.parentWidget()
    assert w is not None
    return w


def _line_height(tab) -> int:
    return max(16, tab.fontMetrics().lineSpacing())


class TestToolbarRow:
    def test_search_modes_sit_between_search_and_import(self, tab):
        assert _labels(_toolbar_row(tab)) == [
            'search', 'Full text', 'Fuzzy',
            'Import', 'Find Duplicates', 'Refresh', 'Settings',
        ]

    def test_the_import_button_is_just_import(self, tab):
        texts = [w.text() for w in _toolbar_row(tab) if hasattr(w, 'text')]
        assert 'Import' in texts
        assert 'Import Card' not in texts

    def test_refresh_and_find_duplicates_swapped(self, tab):
        labels = _labels(_toolbar_row(tab))
        assert labels.index('Find Duplicates') < labels.index('Refresh')


class TestFilterRow:
    def test_collection_dropdown_has_a_label(self, tab):
        assert 'Collection:' in _labels(_filter_row(tab))

    def test_collection_dropdown_is_as_wide_as_the_sort_dropdown(self, tab):
        assert (
            tab._collection_filter.minimumWidth()
            == tab._sort_combo.sizeHint().width()
        )

    def test_favorites_only_is_the_last_widget(self, tab):
        widgets = _filter_row(tab)
        assert widgets[-1].text() == 'Favorites only'

    def test_the_manage_button_is_gone(self, tab):
        texts = [w.text() for w in tab.findChildren(type(tab._fav_btn))]
        assert 'Manage...' not in texts

    def test_the_labels_wear_the_chip_style(self, tab):
        styled = [w for w in _filter_row(tab) if isinstance(w, QLabel)]
        assert [w.text() for w in styled] == [
            'Sort:', 'Collection:', 'Cards per page:',
        ]
        for label in styled:
            assert label.objectName() == 'filterChip'

    def test_the_checkboxes_wear_the_chip_style(self, tab):
        for box in (
            tab._favorites_only_cb, tab._full_text_cb, tab._fuzzy_cb,
        ):
            assert box.objectName() == 'filterChip'

    def test_the_chips_are_as_tall_as_the_buttons(self, tab):
        tab._sync_chip_heights()
        btn_h = tab._fav_btn.sizeHint().height()
        chips = tab.findChildren(QWidget, 'filterChip')
        assert len(chips) >= 7
        for chip in chips:
            assert chip.height() == btn_h

    def test_the_filter_by_tags_label_wears_it_too(self, tab):
        for i in range(tab._filter_bar_layout.count()):
            item = tab._filter_bar_layout.itemAt(i)
            w = item.widget() if item is not None else None
            if isinstance(w, QLabel) and w.text() == 'Filter by tags:':
                assert w.objectName() == 'filterChip'
                break
        else:
            raise AssertionError('Filter by tags: label not found')

    def test_the_chip_style_looks_like_the_buttons(self):
        from src.ui.styles import get_theme

        qss = get_theme('dark')
        rule = re.search(r'#filterChip\s*\{([^}]*)\}', qss)
        assert rule is not None
        body = rule.group(1)
        assert 'background-color:' in body
        assert 'border: 1px solid' in body
        assert 'border-radius: 4px' in body
        assert 'font-weight: bold' in body

    def test_label_chips_dress_like_the_dropdowns_not_the_buttons(self):
        """The non-clickable row labels (Sort:, Collection:, ...) get the
        combo's panel/border colours so they don't read as clickable."""
        from src.ui.styles import DARK_PALETTE, get_theme

        qss = get_theme('dark')
        label_rule = re.search(r'QLabel#filterChip\s*\{([^}]*)\}', qss)
        check_rule = re.search(r'QCheckBox#filterChip\s*\{([^}]*)\}', qss)
        assert label_rule is not None and check_rule is not None
        label_body = label_rule.group(1)
        check_body = check_rule.group(1)
        assert f"background-color: {DARK_PALETTE['panel']}" in label_body
        assert f"border: 1px solid {DARK_PALETTE['border_strong']}" in label_body
        # The clickable checkboxes keep the push-button dress.
        assert f"background-color: {DARK_PALETTE['panel']}" not in check_body
        assert f"background-color: {DARK_PALETTE['hover']}" in check_body

    def test_the_filter_bar_hugs_its_rows(self, tab):
        # No tag selected: one row of chips instead of a fixed empty block.
        assert tab._filter_bar_scroll.maximumHeight() <= 48
        assert tab._filter_container.height() <= 56

    def test_the_filter_bar_height_stays_clamped(self):
        from src.ui.library_tab import _filter_bar_height

        # Never shorter than one row, never taller than the cap.
        assert _filter_bar_height(10, 90) == 32
        assert _filter_bar_height(60, 90) == 60
        assert _filter_bar_height(200, 90) == 90


class TestDetailButtons:
    def test_the_edit_button_is_gone(self, tab):
        texts = [w.text() for w in tab.findChildren(type(tab._fav_btn))]
        assert 'Edit' not in texts

    def test_add_to_collection_sits_left_of_collections(self, tab):
        assert _labels(_detail_button_row(tab)) == [
            'Favorite', 'Add to collection', 'Collections', 'Delete',
            'Export as PNG', 'Export as JSON', 'Open Folder',
            'Bulk Delete', 'Bulk Favorite', 'Bulk Unfavorite',
            'Bulk Export PNG', 'Bulk Export JSON',
        ]

    def test_add_to_collection_needs_a_selection(self, tab):
        assert not tab._add_to_collection_btn.isEnabled()

    def test_collections_is_a_plain_button_for_the_manager(self, tab, monkeypatch):
        assert tab._collections_btn.menu() is None
        opened = {}

        class _FakeDialog:
            def __init__(self, db, parent):
                opened['db'] = db

        monkeypatch.setattr(
            'src.ui.widgets.collections_dialog.CollectionsManagerDialog',
            _FakeDialog,
        )
        monkeypatch.setattr(
            'src.ui.library_tab.exec_dialog_with', lambda dlg, collect: False,
        )
        tab._collections_btn.click()
        assert opened.get('db') is tab.db

    def test_collections_stays_available_without_a_selection(self, tab):
        assert tab._collections_btn.isEnabled()


class TestGridDividerAndDetailHeights:
    def test_a_line_sits_between_the_tag_filter_and_the_grid(self, tab):
        lines = [
            w for w in tab.findChildren(QWidget)
            if w.objectName() == 'gridSeparator' and w.maximumHeight() == 2
        ]
        assert lines

    def test_both_dividers_use_the_same_colour(self):
        from src.ui.styles import get_theme

        qss = get_theme('dark')
        sep = re.search(
            r'QWidget#gridSeparator\s*\{[^}]*background-color:\s*([^;]+);', qss,
        )
        handle = re.search(
            r'QSplitter::handle\s*\{[^}]*background-color:\s*([^;]+);', qss,
        )
        assert sep is not None and handle is not None
        assert sep.group(1) == handle.group(1)

    def test_each_detail_section_gained_one_text_line(self, tab):
        line_h = _line_height(tab)
        assert _scroll_area_of(tab._detail_tags).maximumHeight() == 60 + line_h
        assert tab._detail_text.maximumHeight() == 220 + line_h

    def test_the_detail_pane_is_taller_by_the_four_lines(self):
        from src.ui.library_tab import _detail_pane_initial_height

        # One extra text line per display section (tags, summary,
        # description) plus one more so the summary keeps its height now
        # that the tags section also grew by a line.
        assert _detail_pane_initial_height(18) == 200 + 4 * 18
        assert _detail_pane_initial_height(30) == 200 + 4 * 30

    def test_the_summary_floor_gained_one_text_line(self):
        from src.ui.library_tab import _summary_max_height

        # Small panes: the floor - one extra text line over the old 48px -
        # decides, so this would fail against the old max(48, h/3).
        assert _summary_max_height(120, 18) == 48 + 18
        # Tall panes: the 1/3 rule keeps deciding.
        assert _summary_max_height(300, 18) == 100


def _add_tag_via_db(tab, tag: str) -> None:
    """Insert a card row carrying one tag (direct DB, no PNG needed)."""
    import json

    with tab.db._conn() as conn:
        conn.execute(
            'INSERT INTO characters (name, source_path, tags) VALUES (?, ?, ?)',
            ('T', f'T-{tag}.png', json.dumps([tag])),
        )


def _click(qapp, widget) -> None:
    """Deliver a left-click release to *widget* the way Qt would."""
    pos = QPointF(widget.rect().center())
    event = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        pos,
        QPointF(widget.mapToGlobal(widget.rect().center())),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


class TestTagFilterHeaderChip:
    """'Select Tags...' is gone; the 'Filter by tags:' chip opens the picker."""

    def test_the_select_tags_button_is_gone(self, tab):
        texts = [w.text() for w in tab.findChildren(QPushButton)]
        assert 'Select Tags...' not in texts

    def test_the_header_is_the_label_plus_clear(self, tab):
        assert tab._filter_header_count == 2
        widgets = []
        for i in range(tab._filter_bar_layout.count()):
            item = tab._filter_bar_layout.itemAt(i)
            if item is not None and item.widget() is not None:
                widgets.append(item.widget())
        assert [w.text() for w in widgets[:2]] == ['Filter by tags:', 'Clear']

    def test_the_label_wears_the_chip_style(self, tab):
        assert isinstance(tab._filter_label, QLabel)
        assert tab._filter_label.objectName() == 'filterChip'
        assert tab._filter_label.cursor().shape() == (
            Qt.CursorShape.PointingHandCursor
        )

    def test_clicking_the_label_opens_the_tag_dialog(self, tab, qapp):
        opened = []

        def auto_reject():
            dlg = QApplication.activeModalWidget()
            opened.append(dlg)
            dlg.reject()

        QTimer.singleShot(0, auto_reject)
        _click(qapp, tab._filter_label)
        qapp.processEvents()
        assert len(opened) == 1

    def test_return_key_opens_the_tag_dialog(self, tab, qapp):
        opened = []

        def auto_reject():
            dlg = QApplication.activeModalWidget()
            opened.append(dlg)
            dlg.reject()

        QTimer.singleShot(0, auto_reject)
        event = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Return,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(tab._filter_label, event)
        qapp.processEvents()
        assert len(opened) == 1

    def test_a_click_can_filter_by_a_tag(self, tab, qapp):
        _add_tag_via_db(tab, 'fantasy')

        def auto_accept():
            dlg = QApplication.activeModalWidget()
            for i in range(dlg._list.count()):
                item = dlg._list.item(i)
                if item.data(Qt.ItemDataRole.UserRole) == 'fantasy':
                    item.setCheckState(Qt.CheckState.Checked)
                    break
            dlg.accept()

        QTimer.singleShot(0, auto_accept)
        _click(qapp, tab._filter_label)
        qapp.processEvents()
        assert tab._selected_filter_tags == {'fantasy'}

    def test_cancel_keeps_the_selection(self, tab, qapp):
        tab._selected_filter_tags = {'keep-me'}

        def auto_reject():
            QApplication.activeModalWidget().reject()

        QTimer.singleShot(0, auto_reject)
        _click(qapp, tab._filter_label)
        qapp.processEvents()
        assert tab._selected_filter_tags == {'keep-me'}
