"""Tests for the audited data-layer fixes.

Covers the SillyTavern sync fixes (case-only rename, favourite flag), the
database fixes (schema version, gallery order, duplicate scan, tombstone
cleanup), the chat-session coercion fixes and the two new search modes
(full text and fuzzy).
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from src.card_models import CharacterCard
from src.card_parser import write_chara_card_dual
from src.chat_sessions import normalize_attributes, normalize_memories
from src.database import LibraryDatabase, fuzzy_match
from src import lorebook_store
from src.lorebook_sync import (
    list_explorer_lorebooks,
    list_st_lorebooks,
    pull_lorebook,
    push_lorebook,
)
from src.sillytavern_sync import (
    StCardEntry,
    pull_card_from_st,
    push_card_to_st,
    resolve_st_filename,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    db_path = tmp_path / 'test_library.db'
    with patch('src.database._get_data_dir', return_value=tmp_path), \
         patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
         patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        yield LibraryDatabase(db_path)


def _open_db(db_path: Path, tmp_path: Path) -> LibraryDatabase:
    """Open (or reopen) a library database in *tmp_path*."""
    with patch('src.database._get_data_dir', return_value=tmp_path), \
         patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
         patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        return LibraryDatabase(db_path)


def _card_png(path: Path, data: dict) -> Path:
    """Write a PNG with embedded card data and return its path."""
    Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(path, 'PNG')
    write_chara_card_dual(path, path, data)
    return path


def _without_favourite(data: dict) -> dict:
    """Return a copy of *data* whose favourite flag is off."""
    out = dict(data)
    out['extensions'] = {**data.get('extensions', {}), 'fav': False}
    out['data'] = {
        **data.get('data', {}),
        'extensions': {**data.get('data', {}).get('extensions', {}), 'fav': False},
    }
    return out


# ---------------------------------------------------------------------------
# 1. Case-only rename must not create a duplicate in SillyTavern
# ---------------------------------------------------------------------------

class TestCaseOnlyRename:

    def test_resolver_reuses_the_file_with_its_own_spelling(self):
        # The link says 'Hero.png', the file on disk is 'hero.png': the
        # same file, so it is reused (with the spelling it really has).
        assert resolve_st_filename('Hero.png', {'hero.png'}, linked_name='Hero.png') == 'hero.png'

    def test_exact_match_behaviour_is_unchanged(self):
        assert resolve_st_filename('Hero.png', {'Hero.png'}, linked_name='Hero.png') == 'Hero.png'
        assert resolve_st_filename('Hero.png', set(), linked_name='Custom.png') == 'Custom.png'

    def test_unlinked_collision_still_gets_a_suffix(self):
        assert resolve_st_filename('Hero.png', {'hero.png'}) == 'Hero_1.png'

    def test_push_updates_the_existing_file(self, db: LibraryDatabase, tmp_path: Path,
                                            card_data_v2: dict):
        st_dir = tmp_path / 'characters'
        st_dir.mkdir()
        st_file = _card_png(st_dir / 'hero.png', card_data_v2)

        source = _card_png(tmp_path / 'source.png', card_data_v2)
        char_id = db.import_card(source)
        # The link still carries the old spelling.
        db.link_to_st(char_id, 'Hero.png')

        from src.card_parser import read_card_data
        raw = read_card_data(source)
        result = push_card_to_st(
            {'id': char_id, 'source_path': str(source)},
            raw, st_dir, {'hero.png'}, linked_name='Hero.png',
        )
        assert result.avatar_url == 'hero.png'
        # Only one character file is left in ST: the original was updated
        # instead of a second one being created next to it.
        assert sorted(p.name for p in st_dir.glob('*.png')) == ['hero.png']
        assert st_file.exists()

    def test_pull_after_a_case_only_rename_updates_the_same_card(
        self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict,
    ):
        st_dir = tmp_path / 'characters'
        st_dir.mkdir()
        st_file = _card_png(st_dir / 'hero.png', card_data_v2)

        source = _card_png(tmp_path / 'source.png', card_data_v2)
        char_id = db.import_card(source)
        db.link_to_st(char_id, 'Hero.png')

        entry = StCardEntry(
            filename='hero.png', path=st_file, name='Test Hero',
            creator='TestSuite', card_hash='h', mtime=0.0,
        )
        result = pull_card_from_st(entry, db)
        assert result.succeeded
        assert result.char_id == char_id
        # No second card was imported.
        assert len(db.get_all()) == 1


# ---------------------------------------------------------------------------
# 2. Pulling from ST must not clear the local favourite flag
# ---------------------------------------------------------------------------

class TestFavouriteSurvivesPull:

    def _linked_card(self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict):
        st_dir = tmp_path / 'characters'
        st_dir.mkdir()
        st_file = _card_png(st_dir / 'Hero.png', _without_favourite(card_data_v2))
        source = _card_png(tmp_path / 'source.png', card_data_v2)
        char_id = db.import_card(source)
        db.link_to_st(char_id, 'Hero.png')
        entry = StCardEntry(
            filename='Hero.png', path=st_file, name='Test Hero',
            creator='TestSuite', card_hash='h', mtime=0.0,
        )
        return char_id, entry

    def test_a_local_favourite_stays_a_favourite(
        self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict,
    ):
        char_id, entry = self._linked_card(db, tmp_path, card_data_v2)
        db.set_favorite(char_id, True)

        assert pull_card_from_st(entry, db).succeeded
        assert db.get_by_id(char_id)['is_favorite'] == 1

    def test_a_local_non_favourite_is_not_promoted(
        self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict,
    ):
        # The ST card carries the favourite flag; the local card does not.
        st_dir = tmp_path / 'characters'
        st_dir.mkdir()
        st_file = _card_png(st_dir / 'Hero.png', card_data_v2)
        source = _card_png(tmp_path / 'source.png', card_data_v2)
        char_id = db.import_card(source)
        db.link_to_st(char_id, 'Hero.png')
        db.set_favorite(char_id, False)

        entry = StCardEntry(
            filename='Hero.png', path=st_file, name='Test Hero',
            creator='TestSuite', card_hash='h', mtime=0.0,
        )
        assert pull_card_from_st(entry, db).succeeded
        assert db.get_by_id(char_id)['is_favorite'] == 0

    def test_the_explicit_toggle_still_works(
        self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict,
    ):
        char_id, _entry = self._linked_card(db, tmp_path, card_data_v2)
        db.set_favorite(char_id, False)
        assert db.toggle_favorite(char_id) is True
        assert db.get_by_id(char_id)['is_favorite'] == 1


# ---------------------------------------------------------------------------
# 3. PRAGMA user_version is only ever raised
# ---------------------------------------------------------------------------

class TestSchemaVersion:

    def _reopen(self, db_path: Path, tmp_path: Path) -> LibraryDatabase:
        return _open_db(db_path, tmp_path)

    def test_a_newer_database_is_not_downgraded(self, db: LibraryDatabase, tmp_path: Path):
        with db._conn() as conn:
            conn.execute('PRAGMA user_version = 99')
            conn.commit()

        reopened = self._reopen(Path(db.db_path), tmp_path)
        with reopened._conn() as conn:
            row = conn.execute('PRAGMA user_version').fetchone()
        # A database written by a newer build keeps its version, so the
        # migrations are not re-run on every launch.
        assert row[0] == 99

    def test_an_older_database_is_raised(self, db: LibraryDatabase, tmp_path: Path):
        with db._conn() as conn:
            conn.execute('PRAGMA user_version = 1')
            conn.commit()

        reopened = self._reopen(Path(db.db_path), tmp_path)
        with reopened._conn() as conn:
            row = conn.execute('PRAGMA user_version').fetchone()
        assert row[0] >= 3

    def test_the_legacy_tag_encoding_is_fixed_for_an_old_database(
        self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict,
    ):
        source = _card_png(tmp_path / 'source.png', card_data_v2)
        char_id = db.import_card(source)
        with db._conn() as conn:
            conn.execute('PRAGMA user_version = 1')
            conn.execute(
                'UPDATE characters SET tags = ? WHERE id = ?',
                ('["\\u00e9cole"]', char_id),
            )
            # Pretend the migration never ran on this database.
            conn.execute("DELETE FROM schema_migrations WHERE name = 'tag_encoding'")
            conn.commit()

        reopened = self._reopen(Path(db.db_path), tmp_path)
        with reopened._conn() as conn:
            row = conn.execute(
                'SELECT tags FROM characters WHERE id = ?', (char_id,),
            ).fetchone()
        assert '\\u' not in row[0]
        assert json.loads(row[0]) == ['école']

    def test_the_migration_is_idempotent(self, db: LibraryDatabase, tmp_path: Path,
                                        card_data_v2: dict):
        source = _card_png(tmp_path / 'source.png', card_data_v2)
        char_id = db.import_card(source)
        with db._conn() as conn:
            conn.execute(
                'UPDATE characters SET tags = ? WHERE id = ?',
                ('["\\u00e9cole"]', char_id),
            )
            conn.execute("DELETE FROM schema_migrations WHERE name = 'tag_encoding'")
            conn.commit()

        for _ in range(3):
            reopened = self._reopen(Path(db.db_path), tmp_path)
            with reopened._conn() as conn:
                row = conn.execute(
                    'SELECT tags FROM characters WHERE id = ?', (char_id,),
                ).fetchone()
            assert json.loads(row[0]) == ['école']


# ---------------------------------------------------------------------------
# 4. set_gallery_order must not create ties
# ---------------------------------------------------------------------------

class TestGalleryOrder:

    def test_missing_ids_are_placed_after_the_listed_ones(
        self, db: LibraryDatabase,
    ):
        ids = [db.add_gallery_image(1, f'{n}.png') for n in range(4)]
        db.set_gallery_order(1, [ids[2], ids[0]])

        rows = db.list_gallery_images(1)
        assert [r['id'] for r in rows] == [ids[2], ids[0], ids[1], ids[3]]

    def test_no_two_rows_share_a_sort_order(self, db: LibraryDatabase):
        ids = [db.add_gallery_image(1, f'{n}.png') for n in range(5)]
        db.set_gallery_order(1, [ids[3]])

        rows = db.list_gallery_images(1)
        orders = [r['sort_order'] for r in rows]
        assert len(set(orders)) == len(orders)
        assert sorted(orders) == [0, 1, 2, 3, 4]

    def test_other_characters_are_ignored(self, db: LibraryDatabase):
        mine = db.add_gallery_image(1, 'a.png')
        other = db.add_gallery_image(2, 'b.png')
        db.set_gallery_order(1, [other, mine])
        rows = db.list_gallery_images(1)
        assert [r['id'] for r in rows] == [mine]
        assert [r['sort_order'] for r in rows] == [0]


# ---------------------------------------------------------------------------
# 5. Coercion of the session data
# ---------------------------------------------------------------------------

class TestCoercion:

    @pytest.mark.parametrize('raw, expected', [
        ('false', False), ('False', False), ('FALSE', False),
        ('0', False), ('no', False), ('off', False),
        ('true', True), ('True', True), ('1', True),
        ('yes', True), ('on', True),
        (False, False), (True, True), (0, False), (1, True),
    ])
    def test_string_booleans(self, raw, expected):
        attrs = normalize_attributes({'attributes': [{'name': 'X', 'enabled': raw}]})
        assert attrs[0]['enabled'] is expected

    def test_a_missing_enabled_flag_defaults_to_true(self):
        attrs = normalize_attributes({'attributes': [{'name': 'X'}]})
        assert attrs[0]['enabled'] is True

    def test_a_missing_memory_source_is_manual(self):
        memories = normalize_memories({'memories': [
            {'content': 'a', 'source': None},
            {'content': 'b'},
            {'content': 'c', 'source': 'auto'},
        ]})
        assert [m['source'] for m in memories] == ['manual', 'manual', 'auto']


# ---------------------------------------------------------------------------
# 6. The fuzzy matcher
# ---------------------------------------------------------------------------

class TestFuzzyMatch:

    def test_exact_and_case_insensitive_matches(self):
        assert fuzzy_match('hero', 'hero')
        assert fuzzy_match('hero', 'Hero')
        assert fuzzy_match('HERO', 'hero')

    def test_every_word_may_appear_in_any_order(self):
        assert fuzzy_match('hero knight', 'The Brave Hero Knight')
        assert fuzzy_match('knight hero', 'The Brave Hero Knight')

    def test_a_missing_word_does_not_match(self):
        assert not fuzzy_match('hero dragon', 'The Brave Hero Knight')
        assert not fuzzy_match('dragon', 'hero')

    def test_an_empty_query_never_matches(self):
        assert not fuzzy_match('', 'hero')
        assert not fuzzy_match('   ', 'hero')

    def test_a_missing_candidate_never_matches(self):
        assert not fuzzy_match('hero', None)
        assert not fuzzy_match('hero', '')


# ---------------------------------------------------------------------------
# 7. The two new search modes
# ---------------------------------------------------------------------------

class TestSearchModes:

    def test_fuzzy_search_ignores_the_word_order(
        self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict,
    ):
        source = _card_png(tmp_path / 'source.png', card_data_v2)
        db.import_card(source)

        # The plain search needs the words in the given order.
        assert db.search(query='hero test') == []
        results = db.search(query='hero test', fuzzy=True)
        assert [r['name'] for r in results] == ['Test Hero']

    def test_fuzzy_search_matches_a_tag(
        self, db: LibraryDatabase, tmp_path: Path,
    ):
        data = {
            'spec': 'chara_card_v2', 'spec_version': '2.0',
            'name': 'Tagged Hero', 'description': 'Nothing to see here.',
            'tags': ['dark fantasy', 'École'],
            'data': {
                'name': 'Tagged Hero', 'description': 'Nothing to see here.',
                'tags': ['dark fantasy', 'École'],
            },
        }
        source = _card_png(tmp_path / 'source.png', data)
        db.import_card(source)

        # The words of the query live in one tag, but not in that order.
        assert db.search(query='fantasy dark') == []
        assert len(db.search(query='fantasy dark', fuzzy=True)) == 1
        # Unicode case folding: the tags are compared as decoded values, so
        # the plain search matches them too (SQLite's LIKE is ASCII-only).
        assert len(db.search(query='école')) == 1
        assert len(db.search(query='école', fuzzy=True)) == 1

    def test_fuzzy_search_without_a_query_returns_everything(
        self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict,
    ):
        source = _card_png(tmp_path / 'source.png', card_data_v2)
        db.import_card(source)
        assert len(db.search(query='', fuzzy=True)) == 1

    def test_search_matches_a_tag_containing_a_quote(
        self, db: LibraryDatabase, tmp_path: Path,
    ):
        """A tag with a quote must be findable by its own text.

        The tags are stored as a JSON blob, so a quote inside a tag is
        escaped in the stored text: matching the raw blob could never find
        it.
        """
        data = {
            'spec': 'chara_card_v2', 'spec_version': '2.0',
            'name': 'Quoter', 'description': 'Nothing.',
            'tags': ['say "hi"'],
            'data': {
                'name': 'Quoter', 'description': 'Nothing.',
                'tags': ['say "hi"'],
            },
        }
        source = _card_png(tmp_path / 'source.png', data)
        db.import_card(source)

        assert len(db.search(query='say "hi"')) == 1
        assert len(db.search(query='say "hi"', tags=['say "hi"'])) == 1

    def test_full_text_search_matches_the_whole_description(
        self, db: LibraryDatabase, tmp_path: Path,
    ):
        description = ('An ordinary opening. ' + ('filler ' * 80)
                       + 'The password is xyzzy-plugh.')
        data = {
            'spec': 'chara_card_v2', 'spec_version': '2.0',
            'name': 'Long Hero', 'description': description,
            'data': {'name': 'Long Hero', 'description': description},
        }
        source = _card_png(tmp_path / 'source.png', data)
        db.import_card(source)

        # Beyond the 500 character preview, so the plain search misses it.
        assert db.search(query='xyzzy-plugh') == []
        results = db.search(query='xyzzy-plugh', full_text=True)
        assert [r['name'] for r in results] == ['Long Hero']

    def test_full_text_search_matches_the_character_book(
        self, db: LibraryDatabase, tmp_path: Path,
    ):
        data = {
            'spec': 'chara_card_v2', 'spec_version': '2.0',
            'name': 'Book Hero', 'description': 'Short description.',
            'character_book': {
                'name': 'Book', 'entries': [
                    {'name': 'Quokka entry', 'content': 'A quokka likes potatoes.',
                     'keys': ['quokka', 'potato']},
                ],
            },
            'data': {
                'name': 'Book Hero', 'description': 'Short description.',
                'character_book': {
                    'name': 'Book', 'entries': [
                        {'name': 'Quokka entry', 'content': 'A quokka likes potatoes.',
                         'keys': ['quokka', 'potato']},
                    ],
                },
            },
        }
        source = _card_png(tmp_path / 'source.png', data)
        db.import_card(source)

        assert db.search(query='quokka') == []
        assert len(db.search(query='quokka', full_text=True)) == 1
        assert len(db.search(query='potato', full_text=True)) == 1

    def test_the_default_search_is_unchanged(
        self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict,
    ):
        source = _card_png(tmp_path / 'source.png', card_data_v2)
        db.import_card(source)
        assert len(db.search(query='Test Hero')) == 1
        assert len(db.search(query='fantasy', tags=['fantasy'])) == 1
        assert db.search(query='nothing here') == []

    def test_a_legacy_card_gets_its_body_filled(
        self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict,
    ):
        source = _card_png(tmp_path / 'source.png', card_data_v2)
        char_id = db.import_card(source)
        with db._conn() as conn:
            # Pretend the card was stored before the body column existed.
            conn.execute(
                "UPDATE characters SET body_text = '' WHERE id = ?", (char_id,),
            )
            conn.execute("DELETE FROM schema_migrations WHERE name LIKE 'body_text%'")
            conn.commit()

        reopened = _open_db(Path(db.db_path), tmp_path)
        with reopened._conn() as conn:
            row = conn.execute(
                'SELECT body_text FROM characters WHERE id = ?', (char_id,),
            ).fetchone()
        assert 'brave warrior' in row[0]
        assert len(reopened.search(query='brave warrior', full_text=True)) == 1


# ---------------------------------------------------------------------------
# 8. The remaining data-layer fixes
# ---------------------------------------------------------------------------

class TestOtherFixes:

    def test_a_tombstone_can_be_cleared(self, db: LibraryDatabase):
        db.record_deleted_st_card('Hero.png')
        assert len(db.get_deleted_st_cards()) == 1
        db.clear_deleted_st_card('Hero.png')
        assert db.get_deleted_st_cards() == []

    def test_linking_clears_the_tombstone(self, db: LibraryDatabase, tmp_path: Path,
                                         card_data_v2: dict):
        source = _card_png(tmp_path / 'source.png', card_data_v2)
        char_id = db.import_card(source)
        db.record_deleted_st_card('Hero.png')
        db.link_to_st(char_id, 'Hero.png')
        assert db.get_deleted_st_cards() == []

    def test_near_duplicate_images_are_still_grouped(
        self, db: LibraryDatabase, tmp_path: Path, monkeypatch,
    ):
        from src import database as database_mod
        hashes = iter(['0000000000000000', '0000000000000001', 'ffffffffffffffff'])
        monkeypatch.setattr(database_mod, 'perceptual_hash', lambda *a, **k: next(hashes))
        for name in ('a', 'b', 'c'):
            p = tmp_path / f'{name}.png'
            p.write_bytes(b'x')
            db.add_card(CharacterCard(name=name, source_path=str(p)))
        groups = db.find_image_duplicates()
        assert len(groups) == 1
        assert len(groups[0]) == 2

    def test_the_duplicate_scan_is_not_quadratic(
        self, db: LibraryDatabase, tmp_path: Path, monkeypatch,
    ):
        from src import database as database_mod
        calls: list[tuple[str, str]] = []
        original = database_mod.hash_hamming_distance

        def counting(a: str, b: str) -> int:
            calls.append((a, b))
            return original(a, b)

        monkeypatch.setattr(database_mod, 'hash_hamming_distance', counting)
        count = 100
        spread = [
            format((i * 0x9E3779B97F4A7C15) & ((1 << 64) - 1), '016x')
            for i in range(count)
        ]
        hashes = iter(spread)
        monkeypatch.setattr(database_mod, 'perceptual_hash', lambda *a, **k: next(hashes))
        for index in range(count):
            p = tmp_path / f'img{index}.png'
            p.write_bytes(b'x')
            db.add_card(CharacterCard(name=f'card{index}', source_path=str(p)))

        assert db.find_image_duplicates() == []
        # The pairwise scan compared every hash with every group: ~5000
        # comparisons for 100 cards. The bucketed scan stays linear.
        assert len(calls) < count * 10


# ---------------------------------------------------------------------------
# 9. The lorebook spelling fixes
# ---------------------------------------------------------------------------

def _make_book(name: str):
    from src.card_models import BookEntry, CharacterBook
    return CharacterBook(
        name=name,
        description=f'{name} description',
        entries=[
            BookEntry(
                name=f'{name} entry', keys=[name.lower()],
                content=f'Content of {name}.', insertion_order=100, depth=2,
            ),
        ],
    )


def _write_st_book(worlds_dir: Path, filename: str, book) -> Path:
    payload = lorebook_store.book_to_st_world_info(book)
    target = worlds_dir / filename
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return target


class TestLorebookSpelling:

    def test_a_pull_does_not_create_a_second_book_file(self, tmp_path: Path):
        worlds = tmp_path / 'st' / 'worlds'
        worlds.mkdir(parents=True)
        lorebook_store.save_lorebook('MyWorld.json', _make_book('Mine'))
        _write_st_book(worlds, 'myworld.json', _make_book('Theirs'))

        st_entry = list_st_lorebooks(worlds)[0]
        assert pull_lorebook(st_entry) is None

        files = sorted(p.name for p in lorebook_store.get_lorebooks_dir().glob('*.json'))
        assert len(files) == 1
        # The pulled book is the ST one.
        assert lorebook_store.load_lorebook(files[0]).name == 'Theirs'

    def test_a_push_writes_to_the_existing_world_file(self, tmp_path: Path):
        worlds = tmp_path / 'st' / 'worlds'
        worlds.mkdir(parents=True)
        lorebook_store.save_lorebook('MyWorld.json', _make_book('Mine'))
        _write_st_book(worlds, 'myworld.json', _make_book('Theirs'))

        entry = list_explorer_lorebooks()[0]
        assert push_lorebook(entry, worlds) is None

        files = sorted(p.name for p in worlds.glob('*.json'))
        assert len(files) == 1
        assert files[0] == 'myworld.json'

    def test_the_pull_reads_through_the_vault(self, tmp_path: Path, monkeypatch):
        from src import vault

        worlds = tmp_path / 'st' / 'worlds'
        worlds.mkdir(parents=True)
        _write_st_book(worlds, 'vaulted.json', _make_book('Vaulted'))
        st_entry = list_st_lorebooks(worlds)[0]

        seen: list[Path] = []
        original = vault.read_bytes

        def spy(path):
            seen.append(Path(path))
            return original(path)

        monkeypatch.setattr(vault, 'read_bytes', spy)
        seen.clear()
        assert pull_lorebook(st_entry) is None
        # The pull goes through the vault-aware read, like the scan does.
        assert any(p.name == 'vaulted.json' for p in seen)
