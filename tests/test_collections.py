from __future__ import annotations

from unittest.mock import patch

import pytest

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


def add_card(db: LibraryDatabase, tmp_path, name: str) -> int:
    """Insert a minimal card directly (no PNG parsing)."""
    import json
    import uuid
    with db._conn() as conn:
        cursor = conn.execute(
            '''INSERT INTO characters (name, source_path, tags, user_notes)
               VALUES (?, ?, ?, '')''',
            (name, str(tmp_path / f'{uuid.uuid4().hex}.png'), json.dumps([])),
        )
        return cursor.lastrowid


class TestRatingAndNotes:
    def test_set_rating_clamps(self, db: LibraryDatabase, tmp_path):
        char_id = add_card(db, tmp_path, 'Hero')
        db.set_rating(char_id, 4)
        assert db.get_by_id(char_id)['rating'] == 4
        db.set_rating(char_id, 99)
        assert db.get_by_id(char_id)['rating'] == 5
        db.set_rating(char_id, -3)
        assert db.get_by_id(char_id)['rating'] == 0

    def test_set_user_notes(self, db: LibraryDatabase, tmp_path):
        char_id = add_card(db, tmp_path, 'Hero')
        db.set_user_notes(char_id, 'My private thoughts.')
        assert db.get_by_id(char_id)['user_notes'] == 'My private thoughts.'
        db.set_user_notes(char_id, '')
        assert db.get_by_id(char_id)['user_notes'] == ''


class TestCollectionCRUD:
    def test_create_and_list(self, db: LibraryDatabase):
        col_id = db.create_collection('  Adventurers  ')
        cols = db.list_collections()
        assert len(cols) == 1
        assert cols[0]['name'] == 'Adventurers'
        assert cols[0]['id'] == col_id
        assert cols[0]['card_count'] == 0

    def test_create_empty_name_raises(self, db: LibraryDatabase):
        with pytest.raises(ValueError):
            db.create_collection('   ')

    def test_rename(self, db: LibraryDatabase):
        col_id = db.create_collection('Old')
        db.rename_collection(col_id, 'New')
        assert db.list_collections()[0]['name'] == 'New'

    def test_delete_removes_membership(self, db: LibraryDatabase, tmp_path):
        col_id = db.create_collection('Temp')
        char_id = add_card(db, tmp_path, 'Hero')
        db.add_to_collection(char_id, col_id)
        db.delete_collection(col_id)
        assert db.list_collections() == []
        assert db.get_card_collection_ids(char_id) == []

    def test_case_insensitive_unique_names(self, db: LibraryDatabase):
        db.create_collection('Fantasy')
        import sqlite3
        with pytest.raises(sqlite3.IntegrityError):
            db.create_collection('fantasy')


class TestMembership:
    def test_add_remove(self, db: LibraryDatabase, tmp_path):
        c1 = db.create_collection('One')
        c2 = db.create_collection('Two')
        char_id = add_card(db, tmp_path, 'Hero')

        db.add_to_collection(char_id, c1)
        db.add_to_collection(char_id, c1)  # idempotent
        assert db.get_card_collection_ids(char_id) == [c1]

        counts = {c['id']: c['card_count'] for c in db.list_collections()}
        assert counts[c1] == 1 and counts[c2] == 0

        db.remove_from_collection(char_id, c1)
        assert db.get_card_collection_ids(char_id) == []

    def test_set_card_collections_replaces(self, db: LibraryDatabase, tmp_path):
        c1 = db.create_collection('One')
        c2 = db.create_collection('Two')
        c3 = db.create_collection('Three')
        char_id = add_card(db, tmp_path, 'Hero')

        db.set_card_collections(char_id, [c1, c2])
        assert set(db.get_card_collection_ids(char_id)) == {c1, c2}

        db.set_card_collections(char_id, [c3])
        assert db.get_card_collection_ids(char_id) == [c3]

        db.set_card_collections(char_id, [])
        assert db.get_card_collection_ids(char_id) == []

    def test_remove_card_cleans_membership(self, db: LibraryDatabase, tmp_path):
        col_id = db.create_collection('Keep')
        char_id = add_card(db, tmp_path, 'Gone')
        db.add_to_collection(char_id, col_id)
        db.remove_card(char_id, delete_files=False)
        counts = {c['id']: c['card_count'] for c in db.list_collections()}
        assert counts[col_id] == 0


class TestSearchFilters:
    @pytest.fixture
    def populated(self, db: LibraryDatabase, tmp_path):
        ids = {
            'a': add_card(db, tmp_path, 'Alpha'),
            'b': add_card(db, tmp_path, 'Beta'),
            'c': add_card(db, tmp_path, 'Gamma'),
        }
        db.set_rating(ids['a'], 5)
        db.set_rating(ids['b'], 3)
        fantasy = db.create_collection('Fantasy')
        db.add_to_collection(ids['a'], fantasy)
        db.add_to_collection(ids['b'], fantasy)
        return ids, fantasy

    def test_min_rating(self, db: LibraryDatabase, populated):
        ids, _col = populated
        names = {r['name'] for r in db.search(min_rating=4)}
        assert names == {'Alpha'}

    def test_collection_filter(self, db: LibraryDatabase, populated):
        _ids, fantasy = populated
        names = {r['name'] for r in db.search(collection_id=fantasy)}
        assert names == {'Alpha', 'Beta'}

    def test_no_collection_sentinel(self, db: LibraryDatabase, populated):
        names = {r['name'] for r in db.search(collection_id=-1)}
        assert names == {'Gamma'}

    def test_all_cards_when_none(self, db: LibraryDatabase, populated):
        assert len(db.search()) == 3
        assert len(db.search(collection_id=None)) == 3

    def test_empty_list_is_the_same_as_no_filter(self, db: LibraryDatabase, populated):
        assert len(db.search(collection_id=[])) == 3

    def test_multiple_collections_match_any(self, db: LibraryDatabase, populated):
        ids, fantasy = populated
        sci_fi = db.create_collection('Sci-Fi')
        db.add_to_collection(ids['c'], sci_fi)
        names = {r['name'] for r in db.search(collection_id=[fantasy, sci_fi])}
        assert names == {'Alpha', 'Beta', 'Gamma'}

    def test_multiple_collections_drop_the_cards_in_neither(
        self, db: LibraryDatabase, populated,
    ):
        ids, fantasy = populated
        sci_fi = db.create_collection('Sci-Fi')
        db.add_to_collection(ids['c'], sci_fi)
        db.remove_from_collection(ids['b'], fantasy)
        names = {r['name'] for r in db.search(collection_id=[fantasy, sci_fi])}
        assert names == {'Alpha', 'Gamma'}

    def test_sentinel_mixes_with_real_collections(self, db: LibraryDatabase, populated):
        ids, fantasy = populated
        # Fantasy = {Alpha, Beta}, Gamma is in nothing: the pair keeps all.
        names = {r['name'] for r in db.search(collection_id=[fantasy, -1])}
        assert names == {'Alpha', 'Beta', 'Gamma'}
        # Once Gamma joins Fantasy nobody is uncollected any more.
        db.add_to_collection(ids['c'], fantasy)
        names = {r['name'] for r in db.search(collection_id=[fantasy, -1])}
        assert names == {'Alpha', 'Beta', 'Gamma'}
        names = {r['name'] for r in db.search(collection_id=[-1])}
        assert names == set()

    def test_sort_by_rating(self, db: LibraryDatabase, populated):
        rows = db.search(sort_by='rating')
        ratings = [r['rating'] for r in rows]
        assert ratings == sorted(ratings, reverse=True)

    def test_sort_by_random(self, db: LibraryDatabase, populated):
        rows = db.search(sort_by='random')
        assert len(rows) == 3
        # Random order is still a permutation of the full set.
        assert {r['name'] for r in rows} == {'Alpha', 'Beta', 'Gamma'}


from pathlib import Path
