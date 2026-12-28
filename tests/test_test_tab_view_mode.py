"""Visual-novel view mode: layout switching, backdrop resolution, per-char overrides."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from tests.test_settings_manager import _FakeSettings


@pytest.fixture
def fake_settings(monkeypatch) -> _FakeSettings:
    fake = _FakeSettings()
    monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
    return fake


@pytest.fixture
def db(tmp_path, fake_settings):
    from unittest.mock import patch

    from src.database import LibraryDatabase
    with patch('src.database._get_data_dir', return_value=tmp_path), \
         patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
         patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        yield LibraryDatabase(tmp_path / 'lib.db')


@pytest.fixture
def char_id(db, tmp_path, card_data_v2) -> int:
    from src.card_parser import write_chara_card_dual
    png_path = tmp_path / 'source_card.png'
    Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(png_path, 'PNG')
    write_chara_card_dual(png_path, png_path, card_data_v2)
    new_id = db.import_card(png_path)
    assert new_id is not None
    return new_id


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new('RGBA', (8, 8), (10, 20, 30, 255)).save(buf, 'PNG')
    return buf.getvalue()


def _add_gallery_images(db, char_id: int, names: list[str]) -> None:
    from src import gallery_store
    for name in names:
        meta = gallery_store.import_gallery_bytes(char_id, _png_bytes(), name)
        db.add_gallery_image(char_id, meta['file_name'], meta['content_hash'])


@pytest.fixture
def tab(qapp, db, fake_settings):
    from src.ui.test_tab import TestTab
    t = TestTab(db)
    yield t
    t.cleanup_workers(timeout_ms=2000)
    t.deleteLater()


class TestViewModeSwitching:
    def test_defaults_to_chat(self, tab):
        assert tab._view_mode == 'chat'
        assert tab._view_combo.currentData() == 'chat'
        assert not tab._vn_backdrop._image_label.isVisibleTo(tab._vn_backdrop)

    def test_quick_switch_applies_and_persists(self, tab, fake_settings):
        tab._view_combo.setCurrentIndex(1)
        assert tab._view_mode == 'visual_novel'
        assert fake_settings.values['test/settings'].find('visual_novel') >= 0
        assert tab._vn_backdrop._image_label.isVisibleTo(tab._vn_backdrop)

    def test_quick_switch_back_to_chat(self, tab):
        tab._view_combo.setCurrentIndex(1)
        tab._view_combo.setCurrentIndex(0)
        assert tab._view_mode == 'chat'
        assert not tab._vn_backdrop._image_label.isVisibleTo(tab._vn_backdrop)

    def test_reload_preset_reads_the_saved_mode(self, tab, fake_settings):
        from src.settings_manager import save_test_settings
        save_test_settings({'view_mode': 'visual_novel'})
        tab.reload_preset()
        assert tab._view_mode == 'visual_novel'
        assert tab._view_combo.currentData() == 'visual_novel'

    def test_vn_view_always_stacks_the_chat_below_the_image(self, tab, fake_settings):
        from src.settings_manager import save_test_settings
        from src.ui.widgets.vn_backdrop import MODE_STACKED
        save_test_settings({'view_mode': 'visual_novel'})
        tab.reload_preset()
        assert tab._vn_backdrop._mode == MODE_STACKED

    def test_invalid_view_mode_falls_back_to_chat(self, tab, fake_settings):
        from src.settings_manager import save_test_settings
        save_test_settings({'view_mode': 'quantum'})
        tab.reload_preset()
        assert tab._view_mode == 'chat'


class TestBackdropResolution:
    def test_empty_gallery_falls_back_to_portrait(self, tab, char_id):
        tab.select_card(char_id)
        paths = tab._vn_backdrop.paths()
        assert len(paths) == 1  # the card thumbnail
        assert tab._vn_backdrop._image_label._placeholder != ''

    def test_placeholder_when_no_images_at_all(self, tab, char_id, fake_settings):
        from src.settings_manager import save_test_settings
        save_test_settings({'vn_use_portrait_fallback': False})
        tab.select_card(char_id)
        assert tab._vn_backdrop.paths() == []
        assert tab._vn_backdrop._image_label._placeholder != ''

    def test_gallery_images_become_backdrops(self, tab, db, char_id):
        _add_gallery_images(db, char_id, ['one', 'two'])
        tab.select_card(char_id)
        paths = tab._vn_backdrop.paths()
        assert len(paths) == 2
        assert all(Path(p).is_file() for p in paths)

    def test_first_source_picks_the_first_image(self, tab, db, char_id):
        _add_gallery_images(db, char_id, ['one', 'two'])
        tab.select_card(char_id)
        assert tab._vn_backdrop.current_index() == 0

    def test_latest_source_picks_the_newest_row(self, tab, db, char_id, fake_settings):
        from src.settings_manager import save_test_settings
        _add_gallery_images(db, char_id, ['one', 'two', 'three'])
        save_test_settings({'vn_image_source': 'latest'})
        tab.select_card(char_id)
        assert tab._vn_backdrop.current_index() == 2

    def test_per_chat_file_restores_the_index(self, tab, db, char_id):
        _add_gallery_images(db, char_id, ['one', 'two'])
        rows = db.list_gallery_images(char_id)
        tab.select_card(char_id)
        tab._vn_backdrop_file = rows[1]['file_name']
        tab._vn_refresh_backdrop()
        assert tab._vn_backdrop.current_index() == 1
        assert tab._vn_backdrop_file == rows[1]['file_name']

    def test_pinned_file_beats_the_source(self, tab, db, char_id):
        _add_gallery_images(db, char_id, ['one', 'two'])
        rows = db.list_gallery_images(char_id)
        db.set_card_settings(char_id, {
            'backdrop_file': rows[1]['file_name'],
            'vn_image_source': 'first',
        })
        tab.select_card(char_id)
        assert tab._vn_backdrop.current_index() == 1

    def test_per_chat_file_beats_the_pin(self, tab, db, char_id):
        _add_gallery_images(db, char_id, ['one', 'two'])
        rows = db.list_gallery_images(char_id)
        db.set_card_settings(char_id, {'backdrop_file': rows[1]['file_name']})
        tab.select_card(char_id)
        tab._vn_backdrop_file = rows[0]['file_name']
        tab._vn_refresh_backdrop()
        assert tab._vn_backdrop.current_index() == 0

    def test_nav_updates_the_tracked_file(self, tab, db, char_id):
        _add_gallery_images(db, char_id, ['one', 'two'])
        tab.select_card(char_id)
        tab._vn_backdrop.next_image()
        rows = db.list_gallery_images(char_id)
        assert tab._vn_backdrop_file == rows[1]['file_name']


class TestPerCharacterSettings:
    def test_vn_effective_merges_overrides(self, tab, db, char_id):
        db.set_card_settings(char_id, {'vn_image_fit': 'cover'})
        tab._current_id = char_id
        eff = tab._vn_effective()
        assert eff['vn_image_fit'] == 'cover'
        assert eff['vn_advance_on_reply'] is False  # global default

    def test_settings_dialog_collects_overrides(self, tab, db, char_id):
        from src.ui.widgets.vn_settings_dialog import VNSettingsDialog
        rows = db.list_gallery_images(char_id)
        dlg = VNSettingsDialog('Hero', rows, {'vn_advance_on_reply': True})
        assert dlg.values() == {'vn_advance_on_reply': True}
        dlg.deleteLater()

    def test_apply_view_mode_uses_the_override(self, tab, db, char_id):
        from src.settings_manager import save_test_settings
        save_test_settings({'view_mode': 'visual_novel', 'vn_image_fit': 'contain'})
        db.set_card_settings(char_id, {'vn_image_fit': 'cover'})
        tab._current_id = char_id
        tab.reload_preset()
        assert tab._vn_backdrop._fit_mode == 'cover'


class TestLightboxReuse:
    """Clicking the backdrop must not stack a new window on every click."""

    def test_repeated_clicks_reuse_one_window(self, tab, db, char_id):
        _add_gallery_images(db, char_id, ['one', 'two'])
        tab.select_card(char_id)
        tab._on_backdrop_clicked()
        first = tab._vn_lightbox
        assert first is not None
        tab._on_backdrop_clicked()
        tab._on_backdrop_clicked()
        assert tab._vn_lightbox is first

    def test_reused_lightbox_follows_the_stage(self, tab, db, char_id):
        _add_gallery_images(db, char_id, ['one', 'two'])
        tab.select_card(char_id)
        tab._on_backdrop_clicked()
        tab._vn_backdrop.next_image()
        tab._on_backdrop_clicked()
        assert tab._vn_lightbox.current_index() == 1

    def test_reused_lightbox_picks_up_pool_changes(self, tab, db, char_id):
        _add_gallery_images(db, char_id, ['one', 'two'])
        tab.select_card(char_id)
        tab._on_backdrop_clicked()
        _add_gallery_images(db, char_id, ['three'])
        tab._vn_refresh_backdrop()
        tab._on_backdrop_clicked()
        assert tab._vn_lightbox.paths() == tab._vn_backdrop.paths()


class TestSessionBackdropState:
    def test_backdrop_file_is_persisted(self, tab, db, char_id):
        from src.chat_sessions import ChatSessionStore
        _add_gallery_images(db, char_id, ['one', 'two'])
        tab.select_card(char_id)
        tab._vn_backdrop.next_image()
        tab._save_current_session()
        store = ChatSessionStore()
        data = store.load_session(char_id, tab._session_id)
        assert data is not None
        rows = db.list_gallery_images(char_id)
        assert data['vn_backdrop'] == rows[1]['file_name']

    def test_session_load_restores_the_backdrop(self, tab, db, char_id):
        from src.chat_sessions import ChatSessionStore
        _add_gallery_images(db, char_id, ['one', 'two'])
        rows = db.list_gallery_images(char_id)
        tab.select_card(char_id)
        store = ChatSessionStore()
        store.save_session(
            char_id, tab._session_id, 'T', tab._messages,
            vn_backdrop=rows[1]['file_name'],
        )
        tab._load_session_data(char_id, tab._session_id)
        assert tab._vn_backdrop.current_index() == 1


def _add_backdrops(db, names: list[str]) -> list[int]:
    from src import gallery_store
    ids = []
    for name in names:
        meta = gallery_store.import_backdrop_bytes(_png_bytes(), name)
        ids.append(db.add_backdrop_image(meta['file_name'], meta['content_hash']))
    return ids


def _add_backdrop_keywords(db, file_name: str, keywords: str) -> None:
    for row in db.list_backdrop_images():
        if row['file_name'] == file_name:
            db.set_backdrop_keywords(row['id'], keywords)
            return
    raise AssertionError(f'no backdrop row named {file_name}')


def _stamp(db, table: str, image_id: int, created_at: str) -> None:
    """Give a row an explicit timestamp (SQLite's is second-granular)."""
    with db._conn() as conn:
        conn.execute(
            f'UPDATE {table} SET created_at = ? WHERE id = ?',
            (created_at, image_id),
        )
        conn.commit()


class TestBackdropPool:
    def test_default_pool_includes_shared_backdrops_first(self, tab, db, char_id):
        _add_backdrops(db, ['global'])
        _add_gallery_images(db, char_id, ['mine'])
        tab.select_card(char_id)
        paths = tab._vn_backdrop.paths()
        assert len(paths) == 2
        assert 'global' in Path(paths[0]).name
        assert 'mine' in Path(paths[1]).name

    def test_global_pool_hides_the_gallery(self, tab, db, char_id, fake_settings):
        from src.settings_manager import save_test_settings
        _add_backdrops(db, ['global'])
        _add_gallery_images(db, char_id, ['mine'])
        save_test_settings({'vn_backdrop_pool': 'global'})
        tab.select_card(char_id)
        paths = tab._vn_backdrop.paths()
        assert len(paths) == 1
        assert 'global' in Path(paths[0]).name

    def test_gallery_pool_hides_the_shared_backdrops(
        self, tab, db, char_id, fake_settings,
    ):
        from src.settings_manager import save_test_settings
        _add_backdrops(db, ['global'])
        _add_gallery_images(db, char_id, ['mine'])
        save_test_settings({'vn_backdrop_pool': 'gallery'})
        tab.select_card(char_id)
        paths = tab._vn_backdrop.paths()
        assert len(paths) == 1
        assert 'mine' in Path(paths[0]).name

    def test_pin_resolves_a_shared_backdrop(self, tab, db, char_id):
        _add_backdrops(db, ['first', 'second'])
        rows = db.list_backdrop_images()
        db.set_card_settings(char_id, {'backdrop_file': rows[1]['file_name']})
        tab.select_card(char_id)
        assert tab._vn_backdrop.current_index() == 1

    def test_latest_spans_both_stores(self, tab, db, char_id, fake_settings):
        from src.settings_manager import save_test_settings
        _add_gallery_images(db, char_id, ['old'])
        _add_backdrops(db, ['new'])
        gallery_row = db.list_gallery_images(char_id)[0]
        backdrop_row = db.list_backdrop_images()[0]
        _stamp(db, 'gallery_images', gallery_row['id'], '2020-01-01 00:00:00')
        _stamp(db, 'backdrop_images', backdrop_row['id'], '2030-01-01 00:00:00')
        save_test_settings({'vn_image_source': 'latest'})
        tab.select_card(char_id)
        assert 'new' in Path(tab._vn_backdrop.current_path()).name


class TestKeywordBackdropSwitching:
    """Keyword maps drive VN backdrop switching (opt-in per setting)."""

    def _setup(self, tab, db, char_id) -> None:
        # Three backdrops so 'keyword hit' and 'blind advance' land on
        # different images (beach at 0, fire at 1, forest at 2).
        _add_backdrops(db, ['beach', 'fire', 'forest'])
        _add_backdrop_keywords(db, 'beach.png', 'beach, waves')
        tab.select_card(char_id)
        tab._view_mode = 'visual_novel'
        # Leave the chat on 'fire' so a switch is observable.
        tab._vn_backdrop_file = 'fire.png'
        tab._vn_refresh_backdrop()
        assert 'fire' in Path(tab._vn_backdrop.current_path()).name

    def test_off_by_default_keeps_the_image(self, tab, db, char_id):
        self._setup(tab, db, char_id)
        assert tab._maybe_switch_backdrop('the waves hit the beach') is False
        assert 'fire' in Path(tab._vn_backdrop.current_path()).name

    def test_keyword_match_switches_the_backdrop(self, tab, db, char_id, fake_settings):
        from src.settings_manager import save_test_settings
        save_test_settings({'vn_backdrop_keywords': True})
        self._setup(tab, db, char_id)
        assert tab._maybe_switch_backdrop('the waves hit the beach') is True
        assert 'beach' in Path(tab._vn_backdrop.current_path()).name

    def test_no_match_changes_nothing(self, tab, db, char_id, fake_settings):
        from src.settings_manager import save_test_settings
        save_test_settings({'vn_backdrop_keywords': True})
        self._setup(tab, db, char_id)
        assert tab._maybe_switch_backdrop('nothing relevant here') is False
        assert 'fire' in Path(tab._vn_backdrop.current_path()).name

    def test_keyword_switch_beats_the_blind_advance(
        self, tab, db, char_id, fake_settings,
    ):
        from src.settings_manager import save_test_settings
        save_test_settings({
            'vn_backdrop_keywords': True, 'vn_advance_on_reply': True,
        })
        self._setup(tab, db, char_id)
        tab._after_assistant_text('the waves hit the beach')
        # A blind advance would have landed on 'forest'.
        assert 'beach' in Path(tab._vn_backdrop.current_path()).name

    def test_advance_still_runs_without_a_match(self, tab, db, char_id, fake_settings):
        from src.settings_manager import save_test_settings
        save_test_settings({'vn_advance_on_reply': True})
        self._setup(tab, db, char_id)
        tab._after_assistant_text('nothing relevant here')
        assert 'forest' in Path(tab._vn_backdrop.current_path()).name
