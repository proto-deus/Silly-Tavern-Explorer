"""Tests for the async thumbnail loader.

Regression coverage for a bug that only showed up at runtime: ``submit()`` was
indented to module level instead of into the class, so the very first
``CardThumbnail`` raised ``AttributeError: 'AsyncImageLoader' object has no
attribute 'submit'`` and the app could not start. Unit tests that never built a
real thumbnail missed it, so these exercise the real widget and the real
thread pool.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture
def pump(qapp):
    """Run the event loop briefly so queued work can complete."""
    from PyQt6.QtCore import QEventLoop, QTimer

    def _pump(ms: int = 500) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()
    return _pump


@pytest.fixture
def thumb_png(tmp_path: Path) -> Path:
    path = tmp_path / 'thumb.png'
    Image.new('RGB', (64, 64), (200, 40, 40)).save(path, 'PNG')
    return path


# ---------------------------------------------------------------------------
# The loader API the thumbnail widget depends on
# ---------------------------------------------------------------------------

def test_loader_exposes_submit():
    """The regression: submit must be a method of AsyncImageLoader."""
    from src.ui.widgets.async_image import AsyncImageLoader

    assert hasattr(AsyncImageLoader, 'submit'), (
        'AsyncImageLoader.submit must be a method; CardThumbnail calls it on '
        'every construction and the app cannot start without it'
    )


def test_loader_accepts_an_owner():
    from src.ui.widgets.async_image import AsyncImageLoader, THUMBNAIL_LOADER_OWNER

    loader = AsyncImageLoader('x.png', 64)
    assert loader.owner == THUMBNAIL_LOADER_OWNER
    assert AsyncImageLoader('x.png', 64, owner='mine').owner == 'mine'


def test_a_load_registers_and_then_drains_from_the_registry(thumb_png, pump):
    from src.ui.widgets.async_image import _PENDING_LOADERS, AsyncImageLoader

    owner = 'test-register'
    loader = AsyncImageLoader(str(thumb_png), 64, owner=owner)
    assert owner not in _PENDING_LOADERS

    loader.submit()
    assert owner in _PENDING_LOADERS

    pump()
    assert loader._finished, 'the load must complete'
    # A finished runnable can never be cancelled, so it must not be retained.
    assert _PENDING_LOADERS.get(owner) == []


def test_a_load_of_a_missing_file_completes_without_hanging(tmp_path, pump):
    from src.ui.widgets.async_image import AsyncImageLoader

    loader = AsyncImageLoader(str(tmp_path / 'nope.png'), 64, owner='test-missing')
    loader.submit()
    pump(300)
    assert loader._finished


def test_cancelling_one_owner_leaves_another_alone(thumb_png, pump):
    from src.ui.widgets.async_image import (
        _PENDING_LOADERS, AsyncImageLoader, cancel_pending_image_loads,
    )

    a = AsyncImageLoader(str(thumb_png), 64, owner='ownerA')
    b = AsyncImageLoader(str(thumb_png), 64, owner='ownerB')
    a.submit()
    b.submit()

    cancel_pending_image_loads('ownerA')
    pump()

    # Whatever was or wasn't still queued, both must terminate and neither
    # registry may retain a finished runnable.
    assert a._finished and b._finished
    assert _PENDING_LOADERS.get('ownerA') == []
    assert _PENDING_LOADERS.get('ownerB') == []


def test_cancelling_an_unknown_owner_is_harmless():
    from src.ui.widgets.async_image import cancel_pending_image_loads
    assert cancel_pending_image_loads('nobody-uses-this') == 0


# ---------------------------------------------------------------------------
# The widget path that actually broke
# ---------------------------------------------------------------------------

def test_building_a_thumbnail_does_not_raise(qapp, thumb_png):
    """The exact traceback the user hit, driven through the real widget."""
    from src.ui.widgets.card_thumbnail import CardThumbnail

    thumb = CardThumbnail(char_id=1, name='X', thumb_path=str(thumb_png))
    assert thumb.char_id == 1
    thumb.deleteLater()


def test_building_a_thumbnail_with_no_image_path_is_safe(qapp):
    from src.ui.widgets.card_thumbnail import CardThumbnail

    thumb = CardThumbnail(char_id=2, name='No image', thumb_path='')
    assert thumb.char_id == 2
    thumb.deleteLater()


def test_the_library_grid_builds_real_thumbnails(qapp, tmp_path, pump):
    """End-to-end: a library with real PNGs must render a real grid."""
    from src.card_models import CharacterCard
    from src.card_parser import write_chara_card_dual
    from src.database import LibraryDatabase
    from src.ui.library_tab import LibraryTab

    db = LibraryDatabase(db_path=str(tmp_path / 'library.db'))
    for i in range(3):
        src = tmp_path / f'seed{i}.png'
        Image.new('RGB', (32, 32), (30, 60, 90)).save(src, 'PNG')
        card = CharacterCard(name=f'Card {i}', creator='me')
        card.source_path = str(src)
        write_chara_card_dual(src, src, card.to_spec_dict())
        db.add_card(card)

    tab = LibraryTab(db)
    tab.load_cards()
    assert len(tab._thumbnails) == 3

    pump()
    loaded = [
        t for t in tab._thumbnails
        if t._image_label.pixmap() is not None and not t._image_label.pixmap().isNull()
    ]
    assert loaded, 'the async loader must actually deliver pixmaps'
    tab.close()


def test_rebuilding_the_grid_does_not_raise_or_leave_loaders(qapp, tmp_path, pump):
    """Grid rebuilds are where the unbounded queue used to accumulate."""
    from src.card_models import CharacterCard
    from src.card_parser import write_chara_card_dual
    from src.database import LibraryDatabase
    from src.ui.library_tab import LibraryTab
    from src.ui.widgets.async_image import _PENDING_LOADERS, THUMBNAIL_LOADER_OWNER

    db = LibraryDatabase(db_path=str(tmp_path / 'library.db'))
    src = tmp_path / 'seed.png'
    Image.new('RGB', (32, 32), (30, 60, 90)).save(src, 'PNG')
    card = CharacterCard(name='Card', creator='me')
    card.source_path = str(src)
    write_chara_card_dual(src, src, card.to_spec_dict())
    db.add_card(card)

    tab = LibraryTab(db)
    for _ in range(5):
        tab.load_cards()
    pump()
    assert len(tab._thumbnails) == 1
    assert _PENDING_LOADERS.get(THUMBNAIL_LOADER_OWNER, []) == []
    tab.close()