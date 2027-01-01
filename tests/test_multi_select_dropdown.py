"""The multi-select collection dropdown (Library tab + character sidebar).

Covers the widget itself (checkable popup, caption, signals) and that the
Library tab and the sidebar honour several checked collections at once.
"""
from __future__ import annotations

import os
from contextlib import contextmanager

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def db(tmp_path):
    from src.database import LibraryDatabase

    return LibraryDatabase(db_path=str(tmp_path / 'library.db'))


def _seed_card(db, tmp_path, name: str, **fields) -> int:
    from PIL import Image

    from src.card_models import CharacterCard
    from src.card_parser import write_chara_card_dual

    src = tmp_path / f'{name}.png'
    Image.new('RGB', (32, 32), (30, 60, 90)).save(src, 'PNG')
    fields.setdefault('creator', 'me')
    card = CharacterCard(name=name, **fields)
    card.source_path = str(src)
    write_chara_card_dual(src, src, card.to_spec_dict())
    return db.add_card(card)


@contextmanager
def _safe_widget(widget):
    """Yield a widget, then tear it down without racing async image loads."""
    from PyQt6.QtCore import QThreadPool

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
        QThreadPool.globalInstance().waitForDone(5000)
        widget.close()
        widget.deleteLater()


def _make_dropdown(qapp):
    from src.ui.widgets.multi_select_dropdown import MultiSelectDropdown

    dropdown = MultiSelectDropdown(empty_text='All Cards')
    dropdown.set_options([('No Collection', -1), ('Fantasy (2)', 1), ('Sci-Fi (1)', 2)])
    return dropdown


class TestMultiSelectDropdown:
    def test_nothing_checked_means_all(self, qapp):
        dd = _make_dropdown(qapp)
        assert dd.selected_values() == []
        assert dd.text() == 'All Cards'

    def test_toggling_updates_caption_and_signal(self, qapp):
        dd = _make_dropdown(qapp)
        seen = []
        dd.selection_changed.connect(lambda: seen.append(dd.selected_values()))

        dd._actions[1].toggle()
        assert dd.selected_values() == [1]
        assert dd.text() == 'Fantasy (2)'

        dd._actions[2].toggle()
        assert dd.selected_values() == [1, 2]
        assert dd.text() == 'Fantasy (2) (+1)'
        assert seen == [[1], [1, 2]]

    def test_unchecking_again_clears_the_caption(self, qapp):
        dd = _make_dropdown(qapp)
        dd._actions[1].toggle()
        dd._actions[1].toggle()
        assert dd.selected_values() == []
        assert dd.text() == 'All Cards'

    def test_set_selected_and_clear_do_not_emit(self, qapp):
        dd = _make_dropdown(qapp)
        seen = []
        dd.selection_changed.connect(lambda: seen.append(1))
        dd.set_selected([1, -1])
        assert dd.selected_values() == [-1, 1]
        dd.clear_selection()
        assert dd.selected_values() == []
        assert seen == []

    def test_set_options_keeps_existing_checks_only(self, qapp):
        dd = _make_dropdown(qapp)
        dd.set_selected([1, 2])
        # Collection 2 is deleted; collection 3 is new.
        dd.set_options([('No Collection', -1), ('Fantasy (2)', 1), ('New (0)', 3)])
        assert dd.selected_values() == [1]
        assert dd.text() == 'Fantasy (2)'

    def test_the_caption_aligns_left_like_a_combo(self):
        import re

        from src.ui.styles import get_dark_theme

        rule = re.search(r'QToolButton\s*\{([^}]*)\}', get_dark_theme(13))
        assert rule is not None
        assert 'text-align: left' in rule.group(1)

    def test_the_widget_carries_the_input_object_name(self, qapp):
        dd = _make_dropdown(qapp)
        assert dd.objectName() == 'multiSelect'

    def test_the_button_dresses_like_the_combos(self):
        """The closed button looks like the QComboBox beside it (an input),
        not like a push button - that mismatch is what users saw on the
        Library tab's Collection row."""
        import re

        from src.ui.styles import DARK_PALETTE, get_dark_theme

        qss = get_dark_theme(13)
        rule = re.search(r'QToolButton#multiSelect\s*\{([^}]*)\}', qss)
        assert rule is not None
        body = rule.group(1)
        assert f"background-color: {DARK_PALETTE['input']}" in body
        assert f"border: 1px solid {DARK_PALETTE['border_strong']}" in body
        assert 'font-weight: normal' in body
        # No bold-button dress and no push-button background.
        assert f"background-color: {DARK_PALETTE['panel']}" not in body

    def test_hover_and_focus_follow_the_combo_states(self):
        import re

        from src.ui.styles import DARK_PALETTE, get_dark_theme

        qss = get_dark_theme(13)
        hover = re.search(
            r'QToolButton#multiSelect:hover\s*\{([^}]*)\}', qss,
        )
        focus = re.search(
            r'QToolButton#multiSelect:(?:pressed, )?focus\s*\{([^}]*)\}', qss,
        )
        assert hover is not None
        assert f"border-color: {DARK_PALETTE['muted_dim']}" in hover.group(1)
        assert focus is not None
        assert 'border: 1px solid' in focus.group(1)

    def test_clicking_a_checkable_item_keeps_the_popup_open(self, qapp):
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent

        dd = _make_dropdown(qapp)
        menu = dd._menu
        menu.show()
        qapp.processEvents()
        action = menu.actions()[1]
        rect = menu.actionGeometry(action)
        pos = QPointF(rect.center())
        menu.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                pos,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        qapp.processEvents()
        assert action.isChecked()
        assert not menu.isHidden()

    def test_keyboard_toggle_keeps_the_popup_open(self, qapp):
        from PyQt6.QtCore import QEvent, Qt
        from PyQt6.QtGui import QKeyEvent

        dd = _make_dropdown(qapp)
        menu = dd._menu
        menu.show()
        qapp.processEvents()
        action = menu.actions()[2]
        menu.setActiveAction(action)
        menu.keyReleaseEvent(
            QKeyEvent(
                QEvent.Type.KeyRelease,
                Qt.Key.Key_Space,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        qapp.processEvents()
        assert action.isChecked()
        assert not menu.isHidden()


class TestLibraryTabFilter:
    @contextmanager
    def _tab(self, qapp, db):
        from src.ui.library_tab import LibraryTab

        with _safe_widget(LibraryTab(db)) as tab:
            tab.load_cards()
            yield tab

    def test_checked_collections_match_any(self, qapp, tmp_path, db):
        ids = {
            'a': _seed_card(db, tmp_path, 'Alpha'),
            'b': _seed_card(db, tmp_path, 'Beta'),
            'c': _seed_card(db, tmp_path, 'Gamma'),
        }
        fantasy = db.create_collection('Fantasy')
        sci_fi = db.create_collection('Sci-Fi')
        db.add_to_collection(ids['a'], fantasy)
        db.add_to_collection(ids['b'], fantasy)
        db.add_to_collection(ids['c'], sci_fi)
        with self._tab(qapp, db) as tab:
            tab._collection_filter.set_selected([fantasy, sci_fi])
            tab._apply_filters()
            assert set(tab._all_ids) == set(ids.values())

            tab._collection_filter.set_selected([fantasy])
            tab._apply_filters()
            assert set(tab._all_ids) == {ids['a'], ids['b']}

    def test_no_collection_mixes_with_real_ones(self, qapp, tmp_path, db):
        ids = {
            'a': _seed_card(db, tmp_path, 'Alpha'),
            'c': _seed_card(db, tmp_path, 'Gamma'),
        }
        fantasy = db.create_collection('Fantasy')
        db.add_to_collection(ids['a'], fantasy)
        with self._tab(qapp, db) as tab:
            tab._collection_filter.set_selected([fantasy, -1])
            tab._apply_filters()
            assert set(tab._all_ids) == set(ids.values())

    def test_nothing_checked_shows_everything(self, qapp, tmp_path, db):
        _seed_card(db, tmp_path, 'Alpha')
        _seed_card(db, tmp_path, 'Gamma')
        with self._tab(qapp, db) as tab:
            tab._collection_filter.set_selected([])
            tab._apply_filters()
            assert len(tab._all_ids) == 2

    def test_clear_all_filters_clears_the_checks(self, qapp, tmp_path, db):
        ids = {'a': _seed_card(db, tmp_path, 'Alpha')}
        fantasy = db.create_collection('Fantasy')
        db.add_to_collection(ids['a'], fantasy)
        with self._tab(qapp, db) as tab:
            tab._collection_filter.set_selected([fantasy])
            tab._apply_filters()
            assert tab._collection_filter.selected_values() == [fantasy]
            tab._clear_all_filters()
            assert tab._collection_filter.selected_values() == []


class TestSidebarFilter:
    @contextmanager
    def _sidebar(self, qapp, db):
        from src.ui.widgets.character_sidebar import CharacterSidebar

        with _safe_widget(CharacterSidebar(db)) as sidebar:
            sidebar.load_cards()
            yield sidebar

    def test_checked_collections_match_any(self, qapp, tmp_path, db):
        ids = {
            'a': _seed_card(db, tmp_path, 'Alpha'),
            'b': _seed_card(db, tmp_path, 'Beta'),
            'c': _seed_card(db, tmp_path, 'Gamma'),
        }
        fantasy = db.create_collection('Fantasy')
        sci_fi = db.create_collection('Sci-Fi')
        db.add_to_collection(ids['a'], fantasy)
        db.add_to_collection(ids['b'], fantasy)
        db.add_to_collection(ids['c'], sci_fi)
        with self._sidebar(qapp, db) as sidebar:
            sidebar._collection_filter.set_selected([fantasy, sci_fi])
            sidebar.load_cards()
            assert {t.char_id for t in sidebar._thumb_widgets} == set(ids.values())

            sidebar._collection_filter.set_selected([sci_fi])
            sidebar.load_cards()
            assert {t.char_id for t in sidebar._thumb_widgets} == {ids['c']}

    def test_no_collection_mixes_with_real_ones(self, qapp, tmp_path, db):
        ids = {
            'a': _seed_card(db, tmp_path, 'Alpha'),
            'c': _seed_card(db, tmp_path, 'Gamma'),
        }
        fantasy = db.create_collection('Fantasy')
        db.add_to_collection(ids['a'], fantasy)
        with self._sidebar(qapp, db) as sidebar:
            sidebar._collection_filter.set_selected([fantasy, -1])
            sidebar.load_cards()
            assert {t.char_id for t in sidebar._thumb_widgets} == set(ids.values())
