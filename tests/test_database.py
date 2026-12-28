from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from src.card_models import CharacterCard
from src.database import LibraryDatabase


@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    db_path = tmp_path / 'test_library.db'
    with patch('src.database._get_data_dir', return_value=tmp_path), \
         patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
         patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        yield LibraryDatabase(db_path)


@pytest.fixture
def png_with_card_local(tmp_path: Path, card_data_v2: dict) -> Path:
    """Create a PNG with card data in tmp_path (for DB import tests)."""
    from PIL import Image
    from src.card_parser import write_chara_card_dual
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    png_path = tmp_path / 'source_card.png'
    img.save(png_path, 'PNG')
    write_chara_card_dual(png_path, png_path, card_data_v2)
    return png_path


class TestAddAndGet:
    def test_add_and_get_all(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        assert char_id is not None
        all_cards = db.get_all()
        assert len(all_cards) == 1
        assert all_cards[0]['name'] == 'Test Hero'

    def test_get_by_id(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(char_id)
        assert entry is not None
        assert entry['name'] == 'Test Hero'
        assert entry['creator'] == 'TestSuite'

    def test_get_by_id_not_found(self, db: LibraryDatabase):
        assert db.get_by_id(99999) is None


class TestUpdate:
    def test_update_preserves_favorite(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.set_favorite(char_id, True)
        entry = db.get_by_id(char_id)
        assert entry['is_favorite'] == 1

        card = CharacterCard.from_spec_dict(
            {'name': 'Test Hero', 'description': 'Updated desc'},
            source_path=entry['source_path'],
        )
        card.fav = True
        db.update_card(char_id, card)
        entry = db.get_by_id(char_id)
        assert entry['is_favorite'] == 1
        assert entry['name'] == 'Test Hero'

    def test_update_card_not_found(self, db: LibraryDatabase):
        card = CharacterCard(name='Ghost')
        with pytest.raises(ValueError):
            db.update_card(99999, card)


class TestRenameOnNameChange:
    """update_card(rename_file_on_name_change=True) renames the library
    file and thumbnail when the character name changes, keeping the DB id
    (and therefore sessions and the ST link) stable."""

    @staticmethod
    def _card_with_name(entry: dict, name: str) -> CharacterCard:
        return CharacterCard.from_spec_dict(
            {'name': name, 'description': 'Updated desc'},
            source_path=entry['source_path'],
        )

    def test_rename_updates_file_and_db(self, db: LibraryDatabase, png_with_card_local: Path):
        from src.card_parser import read_card_data

        char_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(char_id)
        old_path = Path(entry['source_path'])
        old_thumb = Path(entry['thumbnail_path'])

        card = self._card_with_name(entry, 'Renamed Hero')
        db.update_card(char_id, card, rename_file_on_name_change=True)

        updated = db.get_by_id(char_id)
        assert updated['id'] == char_id
        assert updated['name'] == 'Renamed Hero'

        new_path = Path(updated['source_path'])
        assert new_path != old_path
        assert not old_path.exists()
        assert new_path.exists()
        assert new_path.stem.startswith('Renamed Hero_')
        assert new_path.parent == old_path.parent

        # Embedded card data travels with the renamed file.
        raw = read_card_data(new_path)
        assert raw is not None
        assert (raw.get('data') or raw)['name'] == 'Renamed Hero'

        # Thumbnail follows the same rename.
        new_thumb = Path(updated['thumbnail_path'])
        assert new_thumb != old_thumb
        assert not old_thumb.exists()
        assert new_thumb.exists()
        assert new_thumb.name.startswith(new_path.stem)

    def test_same_name_keeps_file(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(char_id)
        card = self._card_with_name(entry, 'Test Hero')
        db.update_card(char_id, card, rename_file_on_name_change=True)
        updated = db.get_by_id(char_id)
        assert Path(updated['source_path']) == Path(entry['source_path'])
        assert Path(entry['source_path']).exists()

    def test_default_flag_does_not_rename(self, db: LibraryDatabase, png_with_card_local: Path):
        # The ST pull path relies on update_card never touching the file name.
        char_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(char_id)
        old_path = Path(entry['source_path'])
        card = self._card_with_name(entry, 'Renamed Hero')
        db.update_card(char_id, card)
        updated = db.get_by_id(char_id)
        assert updated['name'] == 'Renamed Hero'
        assert Path(updated['source_path']) == old_path
        assert old_path.exists()

    def test_rename_preserves_id_and_st_link(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.link_to_st(char_id, 'Test Hero.png')
        entry = db.get_by_id(char_id)
        card = self._card_with_name(entry, 'Renamed Hero')
        db.update_card(char_id, card, rename_file_on_name_change=True)
        updated = db.get_by_id(char_id)
        assert updated['id'] == char_id
        assert updated['st_avatar_url'] == 'Test Hero.png'
        linked = db.find_by_st_avatar_url('Test Hero.png')
        assert linked is not None and linked['id'] == char_id

    def test_rename_with_missing_source_still_saves(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(char_id)
        Path(entry['source_path']).unlink()
        card = self._card_with_name(entry, 'Renamed Hero')
        db.update_card(char_id, card, rename_file_on_name_change=True)
        updated = db.get_by_id(char_id)
        assert updated['name'] == 'Renamed Hero'
        assert updated['source_path'] == entry['source_path']


class TestRemove:
    def test_remove_card(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.remove_card(char_id, delete_files=True)
        assert db.get_by_id(char_id) is None

    def test_remove_nonexistent(self, db: LibraryDatabase):
        db.remove_card(99999)

    def test_remove_with_null_thumbnail(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        with patch.object(
            db, 'get_by_id',
            return_value={'id': char_id, 'source_path': str(png_with_card_local),
                          'thumbnail_path': None},
        ):
            db.remove_card(char_id, delete_files=True)


class TestSearch:
    def test_search_by_name(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        results = db.search(query='Test Hero')
        assert len(results) == 1

    def test_search_by_tag(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        results = db.search(tags=['fantasy'])
        assert len(results) == 1

    def test_search_no_match(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        results = db.search(query='Nonexistent')
        assert len(results) == 0


class TestFavorites:
    def test_toggle_favorite(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        # Card data has fav=True, so is_favorite starts at 1
        first_toggle = db.toggle_favorite(char_id)
        second_toggle = db.toggle_favorite(char_id)
        assert first_toggle != second_toggle
        assert isinstance(first_toggle, bool)
        assert isinstance(second_toggle, bool)

    def test_set_favorite(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.set_favorite(char_id, True)
        entry = db.get_by_id(char_id)
        assert entry['is_favorite'] == 1


class TestTags:
    def test_get_all_tags(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        tags = db.get_all_tags()
        assert 'fantasy' in tags
        assert 'warrior' in tags
        assert 'test' in tags


class TestLibraryStats:
    def test_stats_empty(self, db: LibraryDatabase):
        stats = db.get_library_stats()
        assert stats['count'] == 0
        assert stats['tokens'] == 0
        assert stats['favorites'] == 0

    def test_stats_after_import(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        # Card data has fav=True so is_favorite starts at 1
        stats = db.get_library_stats()
        assert stats['count'] == 1
        assert stats['tokens'] > 0
        assert stats['favorites'] == 1

    def test_stats_reflects_favorite_toggle(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.set_favorite(char_id, False)
        stats = db.get_library_stats()
        assert stats['favorites'] == 0
        db.set_favorite(char_id, True)
        stats = db.get_library_stats()
        assert stats['favorites'] == 1


class TestDuplicateDetection:
    def test_find_duplicate_found(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        card = CharacterCard(name='Test Hero', creator='TestSuite')
        dup = db.find_duplicate(card)
        assert dup is not None
        assert dup['name'] == 'Test Hero'

    def test_find_duplicate_not_found(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        card = CharacterCard(name='Different Name', creator='TestSuite')
        dup = db.find_duplicate(card)
        assert dup is None

    def test_find_duplicate_no_creator(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        card = CharacterCard(name='Test Hero', creator='')
        dup = db.find_duplicate(card)
        assert dup is None

    def test_find_duplicate_case_insensitive_name(self, db: LibraryDatabase, png_with_card_local: Path):
        """Duplicate detection should be case-insensitive on name."""
        db.import_card(png_with_card_local)
        card = CharacterCard(name='TEST HERO', creator='TestSuite')
        dup = db.find_duplicate(card)
        assert dup is not None

    def test_find_duplicate_case_insensitive_creator(self, db: LibraryDatabase, png_with_card_local: Path):
        """Duplicate detection should be case-insensitive on creator."""
        db.import_card(png_with_card_local)
        card = CharacterCard(name='Test Hero', creator='TESTSUITE')
        dup = db.find_duplicate(card)
        assert dup is not None


class TestSorting:
    def test_sort_by_name(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        results = db.get_all(sort_by='name')
        assert len(results) == 1

    def test_invalid_sort_falls_back(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        results = db.get_all(sort_by='invalid_column')
        assert len(results) == 1

    def test_search_with_sort_by_date_added(self, db: LibraryDatabase, png_with_card_local: Path, tmp_path: Path):
        """search() should honour sort_by, returning results ordered by the requested column."""
        from PIL import Image
        from src.card_parser import write_chara_card_dual

        db.import_card(png_with_card_local)
        # Add a second card with a slightly different name so ordering is observable
        card_data = {
            'spec': 'chara_card_v2', 'spec_version': '2.0',
            'name': 'Aaa Hero', 'description': 'Comes first alphabetically.',
            'data': {'name': 'Aaa Hero', 'description': 'Comes first alphabetically.'},
        }
        png2 = tmp_path / 'second_card.png'
        Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(png2, 'PNG')
        write_chara_card_dual(png2, png2, card_data)
        db.import_card(png2)

        # By date_added DESC the most recently added card (Aaa Hero) is first.
        results = db.search(query='Hero', sort_by='date_added')
        assert len(results) == 2
        assert results[0]['name'] == 'Aaa Hero'

    def test_search_invalid_sort_falls_back(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        results = db.search(query='Test', sort_by='invalid_column')
        assert len(results) == 1


class TestFavoritesOnly:
    def test_get_all_favorites_only(self, db: LibraryDatabase, png_with_card_local: Path):
        """get_all with favorites_only should return only favorited cards."""
        char_id = db.import_card(png_with_card_local)
        # Card data has fav=True so is_favorite starts at 1
        assert len(db.get_all(favorites_only=True)) == 1
        db.set_favorite(char_id, False)
        assert len(db.get_all(favorites_only=True)) == 0

    def test_search_favorites_only(self, db: LibraryDatabase, png_with_card_local: Path, tmp_path: Path):
        """search with favorites_only should filter to favorites within results."""
        from PIL import Image
        from src.card_parser import write_chara_card_dual

        db.import_card(png_with_card_local)
        # Card data has fav=True -> is_favorite starts at 1 for first card
        # Add a second non-favorite card
        card_data = {
            'spec': 'chara_card_v2', 'spec_version': '2.0',
            'name': 'Second Hero', 'description': 'Another hero.',
            'extensions': {'fav': False},
            'data': {'name': 'Second Hero', 'description': 'Another hero.',
                     'extensions': {'fav': False}},
        }
        png2 = tmp_path / 'second_card.png'
        Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(png2, 'PNG')
        write_chara_card_dual(png2, png2, card_data)
        db.import_card(png2)

        # Both match the query
        assert len(db.search(query='Hero')) == 2
        # Only the first card is a favorite
        results = db.search(query='Hero', favorites_only=True)
        assert len(results) == 1
        assert results[0]['name'] == 'Test Hero'

    def test_search_favorites_only_with_tags(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        # Card is favorite and has 'fantasy' tag
        results = db.search(tags=['fantasy'], favorites_only=True)
        assert len(results) == 1


class TestThumbnailFailure:
    def test_add_card_handles_thumbnail_failure(self, db: LibraryDatabase, png_with_card_local: Path):
        """When save_thumbnail fails, the card should still be added with a null thumbnail path."""
        with patch('src.database.save_thumbnail', return_value=False):
            char_id = db.import_card(png_with_card_local)
        assert char_id is not None
        entry = db.get_by_id(char_id)
        assert entry is not None
        assert entry['thumbnail_path'] is None

    def test_update_card_survives_thumbnail_failure_after_rename(
        self, db: LibraryDatabase, png_with_card_local: Path,
    ):
        """A failing thumbnail regen must not abort the UPDATE after a rename.

        Otherwise the row keeps the old source_path while the file on disk has
        the new name, and the card is broken from then on.
        """
        char_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(char_id)
        card = CharacterCard.from_spec_dict(
            {'name': 'Renamed Hero', 'description': 'Updated'},
            source_path=entry['source_path'],
        )
        with patch('src.database.save_thumbnail', side_effect=OSError('disk full')):
            db.update_card(
                char_id, card,
                regen_thumbnail=True, rename_file_on_name_change=True,
            )
        updated = db.get_by_id(char_id)
        assert updated['name'] == 'Renamed Hero'
        # The DB paths point at the renamed files that actually exist.
        assert Path(updated['source_path']).exists()
        assert Path(updated['source_path']) != Path(entry['source_path'])
        assert updated['source_path'] != entry['source_path']


class TestBatchImport:
    def test_import_cards_multiple(self, db: LibraryDatabase, png_with_card_local: Path, tmp_path: Path):
        """import_cards should add multiple cards and return per-file results."""
        from PIL import Image
        from src.card_parser import write_chara_card_dual
        # Create a second card
        card_data = {
            'spec': 'chara_card_v2', 'spec_version': '2.0',
            'name': 'Second Hero', 'description': 'Another hero.',
            'data': {'name': 'Second Hero', 'description': 'Another hero.'},
        }
        png2 = tmp_path / 'second_card.png'
        Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(png2, 'PNG')
        write_chara_card_dual(png2, png2, card_data)

        results = db.import_cards([png_with_card_local, png2])
        assert len(results) == 2
        assert all(err is None for _, _, err in results)
        assert all(cid is not None for _, cid, _ in results)
        assert len(db.get_all()) == 2

    def test_import_cards_handles_missing_data(self, db: LibraryDatabase, tmp_png: Path):
        """import_cards should report an error for files without card data."""
        results = db.import_cards([tmp_png])
        assert len(results) == 1
        _, cid, err = results[0]
        assert cid is None
        assert err is not None


class TestJsonImport:
    def test_import_json_card(self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict):
        """import_card should accept a JSON file."""
        json_path = tmp_path / 'card.json'
        json_path.write_text(json.dumps(card_data_v2), encoding='utf-8')
        char_id = db.import_card(json_path)
        assert char_id is not None
        entry = db.get_by_id(char_id)
        assert entry is not None
        assert entry['name'] == 'Test Hero'

    def test_import_cards_json(self, db: LibraryDatabase, tmp_path: Path, card_data_v2: dict):
        """import_cards should accept JSON files."""
        json_path = tmp_path / 'card.json'
        json_path.write_text(json.dumps(card_data_v2), encoding='utf-8')
        results = db.import_cards([json_path])
        assert len(results) == 1
        _, cid, err = results[0]
        assert cid is not None
        assert err is None

    def test_import_json_invalid_returns_none(self, db: LibraryDatabase, tmp_path: Path):
        """import_card should return None for invalid JSON."""
        json_path = tmp_path / 'card.json'
        json_path.write_text('{not valid}', encoding='utf-8')
        result = db.import_card(json_path)
        assert result is None


class TestDuplicateCard:
    def test_duplicate_has_different_id(self, db: LibraryDatabase, png_with_card_local: Path):
        """A duplicated card should have a different ID from the original."""
        original_id = db.import_card(png_with_card_local)
        assert original_id is not None

        from src.card_models import build_duplicate_card
        from src.token_counter import count_card_tokens

        entry = db.get_by_id(original_id)
        source = entry['source_path']
        from src.card_parser import read_card_data
        raw = read_card_data(source)
        base = CharacterCard.from_spec_dict(raw, source)

        clone = build_duplicate_card(base)
        clone.token_count = count_card_tokens(clone)

        import shutil
        import uuid
        from src.database import _get_library_dir
        lib_dir = _get_library_dir()
        ext = Path(source).suffix
        dest_path = lib_dir / f"{clone.name[:60]}_{uuid.uuid4().hex[:8]}{ext}"
        shutil.copy2(source, str(dest_path))
        clone.source_path = str(dest_path)

        clone_id = db.add_card(clone)
        assert clone_id != original_id

    def test_duplicate_has_copy_suffix(self, db: LibraryDatabase, png_with_card_local: Path):
        """A duplicated card should have the '(copy)' suffix in its name."""
        from src.card_models import build_duplicate_card
        from src.card_parser import read_card_data

        original_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(original_id)
        source = entry['source_path']
        raw = read_card_data(source)
        base = CharacterCard.from_spec_dict(raw, source)

        clone = build_duplicate_card(base)
        assert clone.name == 'Test Hero (copy)'

    def test_duplicate_clears_favorite(self, db: LibraryDatabase, png_with_card_local: Path):
        """A duplicated card should have fav=False even if the original was a favorite."""
        from src.card_models import build_duplicate_card
        from src.card_parser import read_card_data

        original_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(original_id)
        source = entry['source_path']
        raw = read_card_data(source)
        base = CharacterCard.from_spec_dict(raw, source)
        assert base.fav is True  # Original has fav=True from card_data_v2

        clone = build_duplicate_card(base)
        assert clone.fav is False

    def test_duplicate_preserves_fields(self, db: LibraryDatabase, png_with_card_local: Path):
        """A duplicated card should preserve all content fields from the original."""
        from src.card_models import build_duplicate_card
        from src.card_parser import read_card_data

        original_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(original_id)
        source = entry['source_path']
        raw = read_card_data(source)
        base = CharacterCard.from_spec_dict(raw, source)

        clone = build_duplicate_card(base)
        assert clone.description == base.description
        assert clone.personality == base.personality
        assert clone.scenario == base.scenario
        assert clone.first_mes == base.first_mes
        assert clone.tags == base.tags
        assert clone.creator == base.creator
        assert clone.alternate_greetings == base.alternate_greetings

    def test_duplicate_does_not_mutate_original(self, db: LibraryDatabase, png_with_card_local: Path):
        """build_duplicate_card should not mutate the original card."""
        from src.card_models import build_duplicate_card
        from src.card_parser import read_card_data

        original_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(original_id)
        source = entry['source_path']
        raw = read_card_data(source)
        base = CharacterCard.from_spec_dict(raw, source)

        original_name = base.name
        original_fav = base.fav
        build_duplicate_card(base)
        assert base.name == original_name
        assert base.fav == original_fav


class TestStLinking:
    """Tests for the SillyTavern linking and sync-baseline methods."""

    def test_link_to_st(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.link_to_st(char_id, 'Test Hero.png')
        entry = db.get_by_id(char_id)
        assert entry['st_avatar_url'] == 'Test Hero.png'

    def test_unlink_from_st(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.link_to_st(char_id, 'Test Hero.png')
        db.mark_st_synced(char_id, 'somehash')
        db.unlink_from_st(char_id)
        entry = db.get_by_id(char_id)
        assert entry['st_avatar_url'] is None
        assert entry['st_sync_hash'] is None

    def test_mark_st_synced(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.mark_st_synced(char_id, 'abc123')
        entry = db.get_by_id(char_id)
        assert entry['st_sync_hash'] == 'abc123'

    def test_get_linked_cards(self, db: LibraryDatabase, png_with_card_local: Path):
        id1 = db.import_card(png_with_card_local)
        db.import_card(png_with_card_local)
        db.link_to_st(id1, 'Hero1.png')
        linked = db.get_linked_cards()
        assert len(linked) == 1
        assert linked[0]['id'] == id1
        assert linked[0]['st_avatar_url'] == 'Hero1.png'

    def test_get_linked_cards_empty(self, db: LibraryDatabase, png_with_card_local: Path):
        db.import_card(png_with_card_local)
        assert db.get_linked_cards() == []

    def test_find_by_st_avatar_url(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.link_to_st(char_id, 'Test Hero.png')
        entry = db.find_by_st_avatar_url('Test Hero.png')
        assert entry is not None
        assert entry['id'] == char_id

    def test_find_by_st_avatar_url_not_found(self, db: LibraryDatabase):
        assert db.find_by_st_avatar_url('nonexistent.png') is None

    def test_st_columns_default_null(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(char_id)
        assert entry['st_avatar_url'] is None
        assert entry['st_sync_hash'] is None

    def test_relink_updates_avatar_url(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.link_to_st(char_id, 'old.png')
        db.link_to_st(char_id, 'new.png')
        entry = db.get_by_id(char_id)
        assert entry['st_avatar_url'] == 'new.png'

    def test_mark_st_synced_overwrites(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.mark_st_synced(char_id, 'hash1')
        db.mark_st_synced(char_id, 'hash2')
        entry = db.get_by_id(char_id)
        assert entry['st_sync_hash'] == 'hash2'
