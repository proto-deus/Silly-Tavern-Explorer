"""Right-click context menus on card thumbnails (grid, sidebar, menu builder)."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

import pytest
from PIL import Image

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def db(tmp_path: Path):
    from src.database import LibraryDatabase

    return LibraryDatabase(db_path=str(tmp_path / 'library.db'))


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


@contextmanager
def _safe_widget(widget):
    """Yield a widget, then tear it down without racing async image loads."""
    from PyQt6.QtWidgets import QApplication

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
        QApplication.processEvents()


@contextmanager
def _menu_picker(monkeypatch, choose: str):
    """Run ``QMenu.exec`` as if the user picked the action labelled *choose*."""
    chosen: list[str] = []

    def fake_exec(self, *args, **kwargs):
        for action in self.actions():
            if action.text() == choose:
                chosen.append(action.text())
                action.trigger()
        return None

    monkeypatch.setattr('PyQt6.QtWidgets.QMenu.exec', fake_exec)
    yield chosen


def _right_click(widget):
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent

    widget.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(5, 5),
            QPointF(25, 35),
            Qt.MouseButton.RightButton,
            Qt.MouseButton.RightButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )


class TestMenuEntries:
    def test_labels_and_groups_for_a_single_favorite_card(self):
        from src.ui.widgets.card_context_menu import card_context_menu_entries

        noop = lambda: None
        handlers = {
            'edit': noop, 'favorite': noop, 'collections': noop,
            'full_image': noop, 'open_folder': noop, 'export_png': noop,
            'export_json': noop, 'duplicate': noop, 'delete': noop,
        }
        entries = card_context_menu_entries(handlers, favorite_on=True)
        labels = [e[0] if e else None for e in entries]
        assert labels == [
            'Edit', 'Remove from Favorites', 'Add to Collection...', None,
            'View Full Image', 'Reveal in Folder', 'Export PNG...',
            'Export JSON...', 'Duplicate', None, 'Delete',
        ]

    def test_favorite_label_when_not_favorite(self):
        from src.ui.widgets.card_context_menu import card_context_menu_entries

        entries = card_context_menu_entries(
            {'favorite': lambda: None}, favorite_on=False,
        )
        assert [e[0] for e in entries] == ['Add to Favorites']

    def test_multi_select_labels_and_bulk_favorites(self):
        from src.ui.widgets.card_context_menu import card_context_menu_entries

        entries = card_context_menu_entries(
            {'favorite_add': lambda: None, 'favorite_remove': lambda: None,
             'delete': lambda: None},
            multi_count=3,
        )
        assert [e[0] if e else None for e in entries] == [
            'Add to Favorites (3)', 'Remove from Favorites (3)', None, 'Delete (3)',
        ]

    def test_keys_without_handlers_are_omitted(self):
        from src.ui.widgets.card_context_menu import card_context_menu_entries

        entries = card_context_menu_entries({'edit': lambda: None})
        assert [e[0] for e in entries] == ['Edit']

    def test_empty_handlers_gives_an_empty_menu(self):
        from src.ui.widgets.card_context_menu import card_context_menu_entries

        assert card_context_menu_entries({}) == []


class TestThumbnailSignal:
    def test_right_click_emits_the_context_menu_signal(self, qapp):
        from src.ui.widgets.card_thumbnail import CardThumbnail

        thumb = CardThumbnail(char_id=42, name='Aria', thumb_path='')
        got = []
        thumb.context_menu_requested.connect(lambda cid, pos: got.append((cid, pos)))
        _right_click(thumb)
        assert got and got[0][0] == 42
        assert got[0][1] is not None

    def test_left_click_does_not_emit_the_context_menu_signal(self, qapp):
        from src.ui.widgets.card_thumbnail import CardThumbnail

        thumb = CardThumbnail(char_id=42, name='Aria', thumb_path='')
        got = []
        thumb.context_menu_requested.connect(lambda cid, pos: got.append(1))
        thumb.selection_requested.connect(lambda *args: None)
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent

        thumb.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(5, 5), QPointF(5, 5),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert got == []


class TestShowMenu:
    def test_picking_an_action_runs_its_handler(self, qapp, monkeypatch):
        from PyQt6.QtCore import QPoint

        from src.ui.widgets.card_context_menu import show_card_context_menu

        called = []
        with _menu_picker(monkeypatch, 'Delete'):
            show_card_context_menu(
                qapp.activeWindow() or None,
                QPoint(0, 0),
                {'delete': lambda: called.append('delete')},
            )
        assert called == ['delete']


class TestLibraryGridMenu:
    @contextmanager
    def _grid(self, qapp, db, tmp_path):
        from src.ui.library_tab import LibraryTab

        with _safe_widget(LibraryTab(db)) as library:
            yield library

    def test_right_click_selects_a_lone_card(self, qapp, db, tmp_path, monkeypatch):
        char_id = _seed_card(db, tmp_path, 'Aria')
        with self._grid(qapp, db, tmp_path) as library:
            library.load_cards()
            got = []
            library.edit_requested.connect(got.append)
            with _menu_picker(monkeypatch, 'Edit'):
                library._on_card_context_menu(char_id, None)
            assert library.get_selected_id() == char_id
            assert got == [char_id]

    def test_favorite_action_toggles_the_db_flag(self, qapp, db, tmp_path, monkeypatch):
        char_id = _seed_card(db, tmp_path, 'Aria')
        with self._grid(qapp, db, tmp_path) as library:
            library.load_cards()
            assert not db.get_by_id(char_id)['is_favorite']
            with _menu_picker(monkeypatch, 'Add to Favorites'):
                library._on_card_context_menu(char_id, None)
            assert db.get_by_id(char_id)['is_favorite']

    def test_multi_select_routes_delete_to_the_bulk_handler(
        self, qapp, db, tmp_path, monkeypatch,
    ):
        first = _seed_card(db, tmp_path, 'Aria')
        second = _seed_card(db, tmp_path, 'Bria')
        with self._grid(qapp, db, tmp_path) as library:
            library.load_cards()
            library.set_selected_ids([first, second])
            calls = []
            monkeypatch.setattr(library, '_on_bulk_delete', lambda: calls.append('bulk'))
            monkeypatch.setattr(library, '_on_delete', lambda *a: calls.append('single'))
            with _menu_picker(monkeypatch, 'Delete (2)'):
                library._on_card_context_menu(first, None)
            assert calls == ['bulk']

    def test_multi_select_delete_label_offers_both_favorite_actions(
        self, qapp, db, tmp_path, monkeypatch,
    ):
        first = _seed_card(db, tmp_path, 'Aria')
        second = _seed_card(db, tmp_path, 'Bria')
        with self._grid(qapp, db, tmp_path) as library:
            library.load_cards()
            library.set_selected_ids([first, second])
            calls = []
            monkeypatch.setattr(
                library, '_on_bulk_favorite', lambda fav: calls.append(fav),
            )
            with _menu_picker(monkeypatch, 'Add to Favorites (2)'):
                library._on_card_context_menu(first, None)
            assert calls == [True]

    def test_single_delete_removes_the_card(
        self, qapp, db, tmp_path, monkeypatch,
    ):
        from PyQt6.QtWidgets import QMessageBox

        char_id = _seed_card(db, tmp_path, 'Aria')
        with self._grid(qapp, db, tmp_path) as library:
            library.load_cards()
            monkeypatch.setattr(
                QMessageBox, 'question',
                staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
            )
            with _menu_picker(monkeypatch, 'Delete'):
                library._on_card_context_menu(char_id, None)
            assert db.get_by_id(char_id) is None


class TestSidebarRouter:
    def test_favorite_action_toggles_the_flag(self, qapp, db, tmp_path):
        from src.ui.main_window import MainWindow

        char_id = _seed_card(db, tmp_path, 'Aria')
        window = MainWindow(db)
        try:
            assert not db.get_by_id(char_id)['is_favorite']
            window._on_sidebar_context_action('favorite', char_id)
            assert db.get_by_id(char_id)['is_favorite']
        finally:
            window.deleteLater()

    def test_delete_action_removes_the_card(self, qapp, db, tmp_path, monkeypatch):
        from PyQt6.QtWidgets import QMessageBox

        from src.ui.main_window import MainWindow

        char_id = _seed_card(db, tmp_path, 'Aria')
        window = MainWindow(db)
        try:
            monkeypatch.setattr(
                QMessageBox, 'question',
                staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
            )
            window._on_sidebar_context_action('delete', char_id)
            assert db.get_by_id(char_id) is None
        finally:
            window.deleteLater()

    def test_edit_action_goes_to_the_edit_tab(self, qapp, db, tmp_path):
        from src.ui.main_window import MainWindow

        char_id = _seed_card(db, tmp_path, 'Aria')
        window = MainWindow(db)
        try:
            window._on_sidebar_context_action('edit', char_id)
            assert window._sidebar.current_id() == char_id
        finally:
            window.deleteLater()


class TestSidebarMenu:
    def test_menu_selections_forward_as_context_actions(
        self, qapp, db, tmp_path, monkeypatch,
    ):
        from src.ui.widgets.character_sidebar import CharacterSidebar

        char_id = _seed_card(db, tmp_path, 'Aria')
        with _safe_widget(CharacterSidebar(db)) as sidebar:
            sidebar.load_cards()
            for _ in range(50):
                qapp.processEvents()
                if sidebar._build_done:
                    break
            got = []
            sidebar.context_action.connect(lambda key, cid: got.append((key, cid)))
            with _menu_picker(monkeypatch, 'Add to Favorites'):
                sidebar._on_thumb_context_menu(char_id, None)
            assert got == [('favorite', char_id)]

    def test_right_click_selects_the_row(
        self, qapp, db, tmp_path, monkeypatch,
    ):
        from src.ui.widgets.character_sidebar import CharacterSidebar

        char_id = _seed_card(db, tmp_path, 'Aria')
        with _safe_widget(CharacterSidebar(db)) as sidebar:
            sidebar.load_cards()
            for _ in range(50):
                qapp.processEvents()
                if sidebar._build_done:
                    break
            with _menu_picker(monkeypatch, 'Delete'):
                sidebar._on_thumb_context_menu(char_id, None)
            assert sidebar.current_id() == char_id
