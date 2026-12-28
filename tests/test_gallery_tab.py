"""Tests for the Gallery tab: panes, selection, reorder persistence, helpers."""
from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture(scope='module')
def qapp():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def db(tmp_path: Path):
    from src.database import LibraryDatabase
    db_path = tmp_path / 'test_library.db'
    with patch('src.database._get_data_dir', return_value=tmp_path), \
         patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
         patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        yield LibraryDatabase(db_path)


@pytest.fixture
def card_png(tmp_path: Path, card_data_v2: dict) -> Path:
    from src.card_parser import write_chara_card_dual
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    png_path = tmp_path / 'source_card.png'
    img.save(png_path, 'PNG')
    write_chara_card_dual(png_path, png_path, card_data_v2)
    return png_path


@pytest.fixture
def char_id(db, card_png: Path) -> int:
    new_id = db.import_card(card_png)
    assert new_id is not None
    return new_id


@pytest.fixture
def gallery_tab(qapp, db):
    from src.ui.widgets.gallery_tab import GalleryTab
    tab = GalleryTab(db)
    yield tab
    tab.cleanup_workers(timeout_ms=1000)


def _make_image(path: Path, color=(200, 10, 10)) -> Path:
    Image.new('RGB', (4, 4), color).save(path, 'PNG')
    return path


class TestPureHelpers:
    def test_filter_image_paths_keeps_only_images(self):
        from src.ui.widgets.gallery_tab import filter_image_paths
        paths = ['a.png', 'b.JPG', 'c.json', 'd.webp', 'e.txt']
        assert filter_image_paths(paths) == ['a.png', 'b.JPG', 'd.webp']

    def test_expression_slots_defaults_then_custom(self):
        from src.gallery_store import DEFAULT_EXPRESSIONS
        from src.ui.widgets.gallery_tab import expression_slots
        slots = expression_slots({'happy': Path('happy.png'), 'smug': Path('smug.png')})
        names = [name for name, _key in slots]
        assert names[:len(DEFAULT_EXPRESSIONS)] == list(DEFAULT_EXPRESSIONS)
        assert 'smug' in names
        assert names.index('smug') >= len(DEFAULT_EXPRESSIONS)

    def test_format_pane_counts(self):
        from src.ui.widgets.gallery_tab import format_pane_counts
        assert '12 gallery' in format_pane_counts(12, 5, 2)
        assert '2 missing' in format_pane_counts(12, 5, 2)
        assert 'missing' not in format_pane_counts(3, 7, 0)


class TestTabPanes:
    def test_no_selection_shows_the_empty_state(self, gallery_tab):
        gallery_tab.refresh()
        assert gallery_tab._title_label.text() == 'No character selected'
        assert gallery_tab._gallery_list.count() == 0

    def test_gallery_pane_lists_imported_images(
        self, gallery_tab, db, char_id, tmp_path,
    ):
        from src import gallery_store
        image = _make_image(tmp_path / 'extra.png')
        meta = gallery_store.import_gallery_image(char_id, image)
        db.add_gallery_image(char_id, meta['file_name'], meta['content_hash'])

        gallery_tab.set_selected_card(char_id)
        gallery_tab.refresh()

        assert gallery_tab._gallery_list.count() == 1
        item = gallery_tab._gallery_list.item(0)
        assert item.data(258) is not None          # ROLE_IMAGE_ID
        assert item.data(259) == meta['file_name']  # ROLE_FILE_NAME

    def test_reorder_persists_the_display_order(
        self, gallery_tab, db, char_id, tmp_path,
    ):
        from src import gallery_store
        ids = []
        for n in range(3):
            image = _make_image(tmp_path / f'g{n}.png', (10 * n, 5, 5))
            meta = gallery_store.import_gallery_image(char_id, image)
            ids.append(db.add_gallery_image(char_id, meta['file_name'], meta['content_hash']))

        gallery_tab.set_selected_card(char_id)
        gallery_tab.refresh()
        # Move the last row to the front, as InternalMove would.
        moved = gallery_tab._gallery_list.takeItem(2)
        gallery_tab._gallery_list.insertItem(0, moved)
        gallery_tab._gallery_list.reordered.emit()

        rows = db.list_gallery_images(char_id)
        assert [r['id'] for r in rows] == [ids[2], ids[0], ids[1]]

    def test_missing_expression_slots_are_shown(
        self, gallery_tab, db, char_id, monkeypatch, tmp_path,
    ):
        monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
        from src import gallery_store, settings_manager
        user_images = tmp_path / 'st' / 'user' / 'images'
        user_images.mkdir(parents=True)
        monkeypatch.setattr(
            settings_manager, 'load_st_user_images_path', lambda: str(user_images),
        )
        monkeypatch.setattr(
            settings_manager, 'load_st_characters_path', lambda: '',
        )
        exp_dir = user_images / 'Test Hero'
        exp_dir.mkdir()
        _make_image(exp_dir / 'happy.png', (5, 200, 5))

        gallery_tab.set_selected_card(char_id)
        gallery_tab.refresh()

        labels = [
            gallery_tab._expr_list.item(i).text()
            for i in range(gallery_tab._expr_list.count())
        ]
        assert 'happy' in labels
        assert any('(missing)' in label for label in labels)

    def test_assets_pane_lists_declared_v3_assets(
        self, gallery_tab, db, char_id, tmp_path, card_data_v2,
    ):
        from src.card_parser import write_chara_card_dual
        import copy
        data = copy.deepcopy(card_data_v2)
        data['assets'] = [
            {'type': 'gallery', 'uri': 'ccdefault', 'name': 'Default', 'ext': 'png'},
            {'type': 'gallery', 'uri': 'assets/missing.png',
             'name': 'Gone', 'ext': 'png'},
        ]
        png = tmp_path / 'asset_card.png'
        Image.new('RGBA', (4, 4), (30, 30, 30, 255)).save(png, 'PNG')
        write_chara_card_dual(png, png, data)
        new_id = db.import_card(png)

        gallery_tab.set_selected_card(new_id)
        gallery_tab.refresh()

        labels = [
            gallery_tab._assets_list.item(i).text()
            for i in range(gallery_tab._assets_list.count())
        ]
        assert len(labels) == 2
        assert any('not found' in label for label in labels)

    def test_set_as_card_image_replaces_the_portrait(
        self, gallery_tab, db, char_id, tmp_path, monkeypatch,
    ):
        from src import gallery_store
        image = _make_image(tmp_path / 'portrait.png', (9, 200, 9))
        meta = gallery_store.import_gallery_image(char_id, image)
        source = db.get_by_id(char_id)['source_path']
        before = Path(source).read_bytes()

        from PyQt6.QtWidgets import QMessageBox
        monkeypatch.setattr(
            QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Yes,
        )
        updated = []
        gallery_tab.card_updated.connect(lambda cid: updated.append(cid))
        gallery_tab.set_selected_card(char_id)
        gallery_tab.refresh()
        gallery_tab._set_as_card_image(
            str(gallery_store.gallery_image_path(char_id, meta['file_name'])),
        )

        assert updated == [char_id]
        assert Path(source).read_bytes() != before

    def test_cleanup_workers_without_worker(self, gallery_tab):
        assert gallery_tab.cleanup_workers(timeout_ms=10) is True


class TestDropHandling:
    def test_droppable_paths_filters_by_extension(self, gallery_tab):
        mime = MagicMock()
        url = MagicMock()
        url.toLocalFile.return_value = 'C:/x/photo.png'
        url2 = MagicMock()
        url2.toLocalFile.return_value = 'C:/x/notes.txt'
        mime.hasUrls.return_value = True
        mime.urls.return_value = [url, url2]
        assert gallery_tab._droppable_paths(mime) == ['C:/x/photo.png']

    def test_droppable_paths_rejects_plain_mime(self, gallery_tab):
        mime = MagicMock()
        mime.hasUrls.return_value = False
        assert gallery_tab._droppable_paths(mime) == []

    def test_gallery_list_drop_emits_reordered(self, qapp):
        from PyQt6.QtCore import QPoint, QPointF, Qt
        from PyQt6.QtGui import QDropEvent
        from PyQt6.QtWidgets import QListWidgetItem
        from src.ui.widgets.gallery_tab import GalleryList

        lst = GalleryList()
        for n in range(3):
            lst.addItem(QListWidgetItem(str(n)))
        model = lst.model()
        mime = model.mimeData([model.index(0, 0)])
        event = QDropEvent(
            QPointF(QPoint(1, 1)),
            Qt.DropAction.MoveAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        fired = []
        lst.reordered.connect(lambda: fired.append(True))
        lst.dropEvent(event)
        assert fired


class TestEditTabCurrentId:
    def test_current_id_mirrors_the_selection(self, qapp):
        from src.ui.edit_tab import EditTab
        tab = EditTab(MagicMock())
        assert tab.current_id() is None
        tab.set_selected_id(42)
        assert tab.current_id() == 42


class TestReviewFixesGallery:
    """Regression tests for the gallery crash fixes."""

    def test_thumb_callback_survives_cleared_items(self, gallery_tab, db, char_id, tmp_path):
        from src import gallery_store
        from src.ui.widgets.async_image import cache_key
        from src.ui.widgets.gallery_tab import ROLE_PATH

        gallery_tab.set_selected_card(char_id)
        meta = gallery_store.import_gallery_image(char_id, _make_image(tmp_path / 'img.png'))
        db.add_gallery_image(char_id, meta['file_name'], meta['content_hash'])
        gallery_tab._refresh_gallery()
        assert gallery_tab._gallery_list.count() == 1

        item = gallery_tab._gallery_list.item(0)
        path = item.data(ROLE_PATH)
        key = cache_key(path, 112)
        generation = gallery_tab._generation
        # Simulate the list being rebuilt (clear() deletes the C++ items)
        # while a thumbnail load is still in flight.
        gallery_tab._gallery_list.clear()
        assert not _item_alive_probe(item)

        # The late callback must not touch the dead item (RuntimeError would
        # abort a real Qt slot).
        from PyQt6.QtGui import QImage
        gallery_tab._on_thumb_loaded(QImage(), path, 112, (key, generation))
        # The dead registration was dropped and nothing else broke.
        assert key not in gallery_tab._thumb_paths

    def test_import_in_flight_blocks_second_import(self, gallery_tab, char_id):
        gallery_tab.set_selected_card(char_id)
        live = MagicMock()
        live.isRunning.return_value = True
        gallery_tab._worker = live
        gallery_tab._import_paths(['C:/x/a.png'])
        # The live worker was not replaced and no progress dialog was opened.
        assert gallery_tab._worker is live
        assert gallery_tab._progress is None

    def test_import_finished_ignores_superseded_worker(self, gallery_tab, char_id):
        gallery_tab.set_selected_card(char_id)
        live = MagicMock()
        stale = MagicMock()
        gallery_tab._worker = live
        gallery_tab._on_import_finished(stale)
        # The superseded worker's trailing signal must not clear live state.
        assert gallery_tab._worker is live
        stale.deleteLater.assert_called_once()

        gallery_tab._on_import_finished(live)
        assert gallery_tab._worker is None
        live.deleteLater.assert_called_once()

    def test_forget_thumbs_drops_list_registrations(self, gallery_tab, db, char_id, tmp_path):
        from src import gallery_store
        from src.ui.widgets.async_image import cache_key

        gallery_tab.set_selected_card(char_id)
        meta = gallery_store.import_gallery_image(char_id, _make_image(tmp_path / 'img.png'))
        row_id = db.add_gallery_image(char_id, meta['file_name'], meta['content_hash'])
        gallery_tab._refresh_gallery()
        item = gallery_tab._gallery_list.item(0)
        key = cache_key(item.data(256), 112)  # ROLE_PATH
        assert key in gallery_tab._thumb_paths

        # Remove the row and rebuild: the stale registration must be dropped
        # so a late callback finds nothing instead of a deleted item.
        db.delete_gallery_image(row_id)
        gallery_tab._refresh_gallery()
        assert gallery_tab._gallery_list.count() == 0
        assert key not in gallery_tab._thumb_paths

    def test_thumb_callback_sets_an_icon(self, gallery_tab, db, char_id, tmp_path):
        """A loaded thumbnail must set a QIcon, never raise inside the slot.

        Regression: the callback passed a QPixmap to ``QListWidgetItem.
        setIcon`` (TypeError), which - inside a Qt slot - aborted the whole
        process the moment the first import finished.
        """
        from src import gallery_store
        from src.ui.widgets.async_image import cache_key
        from src.ui.widgets.gallery_tab import ROLE_PATH

        gallery_tab.set_selected_card(char_id)
        meta = gallery_store.import_gallery_image(char_id, _make_image(tmp_path / 'img.png'))
        db.add_gallery_image(char_id, meta['file_name'], meta['content_hash'])
        gallery_tab._refresh_gallery()

        item = gallery_tab._gallery_list.item(0)
        path = item.data(ROLE_PATH)
        key = cache_key(path, 112)
        generation = gallery_tab._generation

        from PyQt6.QtGui import QImage
        image = QImage(4, 4, QImage.Format.Format_RGBA8888)
        image.fill(0)
        gallery_tab._on_thumb_loaded(image, path, 112, (key, generation))

        assert not item.icon().isNull()


def _item_alive_probe(item) -> bool:
    from src.ui.widgets.gallery_tab import _item_alive
    return _item_alive(item)


def _png_data() -> bytes:
    import io
    buf = io.BytesIO()
    Image.new('RGBA', (8, 8), (10, 20, 30, 255)).save(buf, 'PNG')
    return buf.getvalue()


class TestBackdropPane:
    """The global Backdrops pane: shared store, usable with no selection."""

    def _add_backdrops(self, db, names):
        from src import gallery_store
        ids = []
        for name in names:
            meta = gallery_store.import_backdrop_bytes(_png_data(), name)
            ids.append(db.add_backdrop_image(meta['file_name'], meta['content_hash']))
        return ids

    def test_pane_lists_global_backdrops_without_a_card(self, gallery_tab, db):
        self._add_backdrops(db, ['one.png', 'two.png'])
        gallery_tab.refresh()
        assert gallery_tab._panes.tabText(gallery_tab._panes.count() - 1) == 'Backdrops'
        assert gallery_tab._backdrop_list.count() == 2

    def test_card_gallery_is_the_first_tab(self, gallery_tab):
        gallery_tab.refresh()
        assert gallery_tab._panes.tabText(0) == 'Gallery'
        assert [gallery_tab._panes.tabText(i) for i in range(gallery_tab._panes.count())] == [
            'Gallery', 'Expressions', 'Card Assets', 'Backdrops',
        ]

    def test_show_event_opens_on_the_card_gallery(self, gallery_tab):
        gallery_tab.refresh()
        gallery_tab.show()
        gallery_tab.hide()
        # Leave the tab parked on Backdrops...
        gallery_tab.show()
        gallery_tab._panes.setCurrentWidget(gallery_tab._backdrop_pane)
        assert gallery_tab._active_pane() == 'backdrops'
        gallery_tab.hide()
        # ...re-entering lands on the card gallery again.
        gallery_tab.show()
        assert gallery_tab._active_pane() == 'gallery'
        gallery_tab.hide()

    def test_add_actions_enabled_on_the_backdrop_pane_without_a_card(self, gallery_tab):
        gallery_tab.refresh()
        gallery_tab._panes.setCurrentWidget(gallery_tab._backdrop_pane)
        assert gallery_tab._active_pane() == 'backdrops'
        assert gallery_tab._add_btn.isEnabled()
        assert gallery_tab._folder_btn.isEnabled()

    def test_gallery_pane_actions_disabled_without_a_card(self, gallery_tab):
        gallery_tab.refresh()
        gallery_tab._panes.setCurrentWidget(gallery_tab._gallery_pane)
        assert gallery_tab._active_pane() == 'gallery'
        assert not gallery_tab._add_btn.isEnabled()

    def test_backdrop_reorder_persists(self, gallery_tab, db):
        self._add_backdrops(db, ['a.png', 'b.png', 'c.png'])
        gallery_tab.refresh()
        # Simulate a drag-reorder: move the last thumbnail to the front.
        lst = gallery_tab._backdrop_list
        last = lst.takeItem(lst.count() - 1)
        lst.insertItem(0, last)
        gallery_tab._on_rows_moved(lst)
        rows = db.list_backdrop_images()
        assert [r['file_name'] for r in rows] == ['c.png', 'a.png', 'b.png']

    def test_delete_backdrops_removes_rows_and_files(self, gallery_tab, db):
        from src import gallery_store
        from PyQt6.QtWidgets import QMessageBox
        self._add_backdrops(db, ['a.png', 'b.png'])
        gallery_tab.refresh()
        names = [r['file_name'] for r in db.list_backdrop_images()]
        for i in range(gallery_tab._backdrop_list.count()):
            gallery_tab._backdrop_list.item(i).setSelected(True)
        with patch.object(QMessageBox, 'question',
                          return_value=QMessageBox.StandardButton.Yes):
            gallery_tab._delete_backdrop_items()
        assert db.list_backdrop_images() == []
        for name in names:
            assert not gallery_store.backdrop_image_path(name).is_file()

    def test_edit_keywords_persists(self, gallery_tab, db):
        from PyQt6.QtWidgets import QInputDialog
        ids = self._add_backdrops(db, ['a.png'])
        gallery_tab.refresh()
        item = gallery_tab._backdrop_list.item(0)
        with patch.object(QInputDialog, 'getText',
                          return_value=('beach, sunset', True)):
            gallery_tab._edit_keywords(item, True)
        assert db.get_backdrop_image(ids[0])['keywords'] == 'beach, sunset'
        assert item.data(260) == 'beach, sunset'

    def test_gallery_items_carry_keywords(self, gallery_tab, db, char_id, tmp_path):
        from src import gallery_store
        from src.ui.widgets.gallery_tab import ROLE_KEYWORDS, ROLE_PATH
        gallery_tab.set_selected_card(char_id)
        meta = gallery_store.import_gallery_image(char_id, _make_image(tmp_path / 'g.png'))
        db.add_gallery_image(char_id, meta['file_name'], meta['content_hash'],
                             keywords='forest')
        gallery_tab._refresh_gallery()
        item = gallery_tab._gallery_list.item(0)
        assert item.data(ROLE_KEYWORDS) == 'forest'
        assert item.data(ROLE_PATH)
        assert 'Keywords: forest' in item.toolTip()
