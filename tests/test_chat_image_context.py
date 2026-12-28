"""Right-click on chat images: gallery import, save-as, open, load actions."""
from __future__ import annotations

import base64
import io
from contextlib import contextmanager
from pathlib import Path

import pytest
from PIL import Image
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QLabel

from tests.test_settings_manager import _FakeSettings


@pytest.fixture
def qapp():
    import os

    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def image_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new('RGB', (8, 8), (12, 34, 56)).save(buf, 'PNG')
    return buf.getvalue()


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
def db(tmp_path: Path):
    from src.database import LibraryDatabase

    return LibraryDatabase(db_path=str(tmp_path / 'library.db'))


@pytest.fixture
def tab(qapp, db, fake_settings):
    from src.ui.test_tab import TestTab

    t = TestTab(db)
    yield t
    t._sampling_save_timer.stop()
    t.deleteLater()


@contextmanager
def _menu_picker(monkeypatch, choose: str | None = None):
    """Run ``QMenu.exec`` as if the user picked *choose*; record the labels."""
    labels: list[str] = []
    chosen: list[str] = []

    def fake_exec(self, *args, **kwargs):
        for action in self.actions():
            labels.append(action.text())
            if choose is not None and action.text() == choose:
                chosen.append(action.text())
                action.trigger()
        return None

    monkeypatch.setattr('PyQt6.QtWidgets.QMenu.exec', fake_exec)
    yield labels, chosen


def _make_bubble(text: str = 'hello', attachments=None):
    from src.ui.widgets.chat_bubble import MessageBubble

    return MessageBubble(
        index=0, role='user', name='Tester', text=text, attachments=attachments,
    )


def _seed_char(db, tmp_path: Path) -> int:
    from src.card_models import CharacterCard

    src = tmp_path / 'hero.png'
    Image.new('RGB', (4, 4), (9, 9, 9)).save(src, 'PNG')
    card = CharacterCard(name='Hero', creator='me')
    card.source_path = str(src)
    return db.add_card(card)


class TestAttachmentThumbs:
    def test_right_click_emits_bytes_name_and_no_loader(self, qapp, image_bytes):
        att = {
            'kind': 'image',
            'name': 'portrait.png',
            'data': base64.b64encode(image_bytes).decode('ascii'),
            'mime': 'image/png',
        }
        bubble = _make_bubble(attachments=[att])
        got = []
        bubble.image_context_requested.connect(
            lambda data, name, pos, loader: got.append((data, name, loader))
        )
        thumbs = [
            w for w in bubble.findChildren(QLabel)
            if w.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
        ]
        assert thumbs, 'attachment thumbnail not found'
        thumbs[0].customContextMenuRequested.emit(QPoint(2, 3))
        assert got == [(image_bytes, 'portrait.png', None)]


class TestUrlImages:
    def test_right_click_forwards_url_name_and_loader(self, qapp):
        from src.ui.widgets.chat_bubble import _image_name_from_url
        from src.ui.widgets.chat_image_loader import ClickableImageLabel

        bubble = _make_bubble(text='look ![a](http://example.com/pics/shot.png) now')
        got = []
        bubble.image_context_requested.connect(
            lambda data, name, pos, loader: got.append((data, name, loader))
        )
        labels = bubble.findChildren(ClickableImageLabel)
        assert labels, 'URL image label not found'
        labels[0].context_menu_requested.emit(
            'http://example.com/pics/shot.png', b'png-bytes', QPoint(0, 0),
        )
        assert len(got) == 1
        data, name, loader = got[0]
        assert data == b'png-bytes'
        assert name == 'shot.png'
        assert callable(loader)
        assert _image_name_from_url('http://example.com/a/b.jpeg') == 'b.jpeg'
        assert _image_name_from_url('http://example.com/') == 'image.png'


class TestImageMenu:
    def test_loaded_image_menu_offers_the_three_actions(
        self, tab, monkeypatch,
    ):
        with _menu_picker(monkeypatch) as (labels, _chosen):
            tab._on_image_context(b'png', 'x.png', QPoint(0, 0), None)
        assert labels == ['Add to Gallery', 'Save Image As...', 'Open Image']

    def test_unfetched_image_menu_only_offers_load(self, tab, monkeypatch):
        calls = []
        with _menu_picker(monkeypatch, 'Load Image') as (labels, chosen):
            tab._on_image_context(None, 'x.png', QPoint(0, 0), lambda: calls.append('load'))
        assert labels == ['Load Image']
        assert chosen == ['Load Image']
        assert calls == ['load']

    def test_unfetched_image_without_loader_shows_nothing(self, tab, monkeypatch):
        with _menu_picker(monkeypatch) as (labels, _chosen):
            tab._on_image_context(None, 'x.png', QPoint(0, 0), None)
        assert labels == []


class TestAddToGallery:
    def test_adds_the_image_to_the_gallery(self, tab, db, tmp_path, image_bytes):
        from src import gallery_store

        char_id = _seed_char(db, tmp_path)
        tab._current_id = char_id
        events = []
        tab.gallery_changed.connect(lambda: events.append('changed'))
        tab._on_add_image_to_gallery(image_bytes, 'chat.png')
        rows = db.list_gallery_images(char_id)
        assert len(rows) == 1
        stored = gallery_store.gallery_image_path(char_id, rows[0]['file_name'])
        assert stored.read_bytes() == image_bytes
        assert rows[0]['content_hash'] == gallery_store.content_hash(image_bytes)
        assert events == ['changed']

    def test_identical_image_is_not_stored_twice(self, tab, db, tmp_path, image_bytes):
        char_id = _seed_char(db, tmp_path)
        tab._current_id = char_id
        tab._on_add_image_to_gallery(image_bytes, 'chat.png')
        tab._on_add_image_to_gallery(image_bytes, 'chat.png')
        assert len(db.list_gallery_images(char_id)) == 1

    def test_requires_a_selected_character(self, tab, db, image_bytes):
        tab._current_id = None
        tab._on_add_image_to_gallery(image_bytes, 'chat.png')
        assert db.list_gallery_images(1) == []

    def test_name_without_extension_is_stored_as_png(
        self, tab, db, tmp_path, image_bytes,
    ):
        char_id = _seed_char(db, tmp_path)
        tab._current_id = char_id
        tab._on_add_image_to_gallery(image_bytes, 'screenshot')
        rows = db.list_gallery_images(char_id)
        assert rows[0]['file_name'] == 'screenshot.png'
