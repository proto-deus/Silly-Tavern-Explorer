"""Tests for the extended search modes and the portable config file."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.card_models import CharacterCard
from src.database import LibraryDatabase


@pytest.fixture()
def library(tmp_path, monkeypatch):
    """A small library with two cards."""
    from PIL import Image

    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    home = Path(tmp_path)
    db = LibraryDatabase()
    (home / 'library').mkdir(parents=True, exist_ok=True)

    def _add(name: str, description: str, creator: str, tags: list[str]) -> int:
        source = home / 'library' / f'{name}.png'
        Image.new('RGBA', (8, 8), (10, 20, 30, 255)).save(source, 'PNG')
        return db.add_card(CharacterCard(
            name=name, description=description, creator=creator, tags=tags,
            source_path=str(source),
        ))

    # A description longer than the 500-character preview, with a word that
    # only appears past the preview: only the full-text search can find it.
    long_description = ('An ordinary opening. ' + ('filler ' * 80)
                        + 'The password is xyzzy-plugh.')
    _add('Aria', 'A cartographer of impossible places.', 'Marta',
         ['dark fantasy', 'maps'])
    _add('Borin', long_description, 'Marta', ['fantasy', 'forge'])
    return db


def test_the_plain_search_does_not_see_the_whole_body(library):
    """The short search only looks at the preview, as before."""
    from src.ui.library_tab import _search_page
    rows, _total = _search_page(library, query='xyzzy-plugh')
    assert rows == [], 'the plain search must not match the body'


def test_the_full_text_search_finds_the_body(library):
    from src.ui.library_tab import _search_page
    rows, total = _search_page(library, query='xyzzy-plugh', full_text=True)
    assert total == 1
    assert rows[0]['name'] == 'Borin'


def test_the_fuzzy_search_matches_the_words_in_any_order(library):
    """Every word of the query must appear in ONE of the searched fields."""
    from src.ui.library_tab import _search_page
    # Both words are in the creator.
    rows, total = _search_page(library, query='marta fantasy', fuzzy=True)
    assert total == 0, 'the words are in different fields, so they do not match'
    rows, total = _search_page(library, query='marta borin', fuzzy=True)
    assert total == 0
    # Both words are in one tag.
    rows, total = _search_page(library, query='fantasy dark', fuzzy=True)
    assert total == 1
    assert rows[0]['name'] == 'Aria'
    # A single word.
    rows, total = _search_page(library, query='borin', fuzzy=True)
    assert total == 1
    assert rows[0]['name'] == 'Borin'


def test_the_full_text_search_still_finds_the_name(library):
    from src.ui.library_tab import _search_page
    rows, total = _search_page(library, query='Aria', full_text=True)
    assert total == 1
    assert rows[0]['name'] == 'Aria'


def test_the_search_page_is_bounded(library):
    from src.ui.library_tab import _search_page
    rows, total = _search_page(library, limit=1)
    assert len(rows) == 1
    assert total == 2


def test_the_library_tab_exposes_the_search_modes(qapp):
    from src.ui.library_tab import LibraryTab
    tab = LibraryTab(LibraryDatabase())
    try:
        assert tab._full_text_cb is not None
        assert tab._fuzzy_cb is not None
        tab._full_text_cb.setChecked(True)
        tab._fuzzy_cb.setChecked(True)
        assert tab._filter_args['full_text'] is True
        assert tab._filter_args['fuzzy'] is True
    finally:
        tab.deleteLater()


# --------------------------------------------------------------------------
# The portable config
# --------------------------------------------------------------------------

def test_the_portable_config_overrides_the_font_size(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    from src.portable_config import set_value
    from src.settings_manager import load_font_size, save_font_size
    set_value('ui.font_size', 21)
    assert load_font_size() == 21
    # The UI writes both stores, so they never disagree.
    save_font_size(17)
    assert load_font_size() == 17
    from src.portable_config import get
    assert get('ui.font_size') == 17


def test_the_portable_config_overrides_the_theme(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    from src.portable_config import set_value
    from src.settings_manager import load_theme
    set_value('ui.theme', 'light')
    assert load_theme() == 'light'


def test_a_corrupt_portable_config_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    from src.portable_config import config_path, load_config
    config_path().write_text('this is not = valid = toml [[[', encoding='utf-8')
    assert load_config() == {}


def test_the_portable_config_sets_the_page_size(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    from src.portable_config import set_value
    from src.ui.library_tab import _configured_page_size
    set_value('library.page_size', 250)
    assert _configured_page_size() == 250
    set_value('library.page_size', 5)
    assert _configured_page_size() == 10, 'the page size must stay usable'


def test_the_portable_config_round_trips(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    from src.portable_config import get, load_config, save_config, set_value
    save_config({'ui': {'font_size': 15, 'theme': 'light'}, 'backup': {'keep': 3}})
    assert load_config()['ui']['font_size'] == 15
    assert get('ui.theme') == 'light'
    assert get('backup.keep') == 3
    set_value('backup.keep', 9)
    assert get('backup.keep') == 9
    assert get('ui.font_size') == 15, 'set_value must not drop the other keys'
