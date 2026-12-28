"""Global VN backdrops: filesystem store, DB rows, keyword parsing/matching."""
from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from src import gallery_store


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


def _png_bytes(color=(10, 20, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new('RGBA', (8, 8), (*color, 255)).save(buf, 'PNG')
    return buf.getvalue()


def _png_file(path: Path, color=(10, 20, 30)) -> Path:
    Image.new('RGBA', (8, 8), (*color, 255)).save(path, 'PNG')
    return path


class TestBackdropStore:
    def test_import_and_path_roundtrip(self, tmp_path):
        meta = gallery_store.import_backdrop_bytes(_png_bytes(), 'beach.png')
        assert meta['file_name'] == 'beach.png'
        path = gallery_store.backdrop_image_path('beach.png')
        assert path.is_file()
        assert path.parent == gallery_store.get_backdrops_dir()

    def test_import_image_from_file(self, tmp_path):
        src = _png_file(tmp_path / 'scene.jpg.png')
        meta = gallery_store.import_backdrop_image(src)
        assert gallery_store.backdrop_image_path(meta['file_name']).is_file()

    def test_rejects_non_images(self, tmp_path):
        with pytest.raises(ValueError):
            gallery_store.import_backdrop_image(tmp_path / 'notes.txt')
        with pytest.raises(ValueError):
            gallery_store.import_backdrop_bytes(b'', 'x.png')

    def test_unique_names_on_collision(self):
        first = gallery_store.import_backdrop_bytes(_png_bytes(), 'dup.png')
        second = gallery_store.import_backdrop_bytes(_png_bytes((1, 1, 1)), 'dup.png')
        assert first['file_name'] != second['file_name']

    def test_path_never_escapes_the_backdrops_folder(self):
        path = gallery_store.backdrop_image_path('../evil.png')
        assert path.parent == gallery_store.get_backdrops_dir()

    def test_delete_and_export(self, tmp_path):
        meta = gallery_store.import_backdrop_bytes(_png_bytes(), 'gone.png')
        out = tmp_path / 'out.png'
        assert gallery_store.export_backdrop_file(meta['file_name'], out)
        assert out.is_file()
        assert gallery_store.delete_backdrop_file(meta['file_name'])
        assert not gallery_store.backdrop_image_path(meta['file_name']).is_file()
        assert not gallery_store.delete_backdrop_file(meta['file_name'])


class TestBackdropDb:
    def test_add_list_delete(self, db):
        image_id = db.add_backdrop_image('a.png', 'hash-a')
        rows = db.list_backdrop_images()
        assert len(rows) == 1
        assert rows[0]['id'] == image_id
        assert rows[0]['file_name'] == 'a.png'
        assert rows[0]['keywords'] == ''
        assert db.delete_backdrop_image(image_id) == {'id': image_id, 'file_name': 'a.png'}
        assert db.list_backdrop_images() == []

    def test_caption_and_keywords_roundtrip(self, db):
        image_id = db.add_backdrop_image('a.png', 'h', caption='Beach')
        db.set_backdrop_keywords(image_id, 'beach, sunset')
        row = db.get_backdrop_image(image_id)
        assert row['caption'] == 'Beach'
        assert row['keywords'] == 'beach, sunset'

    def test_order_persists_and_appends_new_rows_last(self, db):
        first = db.add_backdrop_image('a.png')
        second = db.add_backdrop_image('b.png')
        third = db.add_backdrop_image('c.png')
        db.set_backdrop_order([third, first, second])
        assert [r['id'] for r in db.list_backdrop_images()] == [third, first, second]
        fourth = db.add_backdrop_image('d.png')
        assert db.list_backdrop_images()[-1]['id'] == fourth

    def test_find_by_hash_dedupes(self, db):
        db.add_backdrop_image('a.png', 'same-hash')
        assert db.find_backdrop_by_hash('same-hash') is not None
        assert db.find_backdrop_by_hash('other') is None
        assert db.find_backdrop_by_hash('') is None

    def test_gallery_rows_carry_keywords(self, db, tmp_path):
        from src.card_parser import write_chara_card_dual
        png_path = tmp_path / 'card.png'
        _png_file(png_path)
        write_chara_card_dual(png_path, png_path, {
            'spec': 'chara_card_v2', 'spec_version': '2.0', 'name': 'Hero',
            'description': 'd', 'personality': 'p', 'scenario': 's',
            'first_mes': 'hi', 'mes_example': '', 'creator_notes': '',
            'system_prompt': '', 'post_history_instructions': '',
            'alternate_greetings': [], 'tags': [], 'creator': '',
            'character_version': '1.0', 'extensions': {},
        })
        char_id = db.import_card(png_path)
        image_id = db.add_gallery_image(char_id, 'g.png', 'hash', keywords='forest, night')
        rows = db.list_gallery_images(char_id)
        assert rows[0]['keywords'] == 'forest, night'
        db.set_gallery_keywords(image_id, 'cave')
        assert db.get_gallery_image(image_id)['keywords'] == 'cave'


class TestKeywordParsing:
    def test_parse_splits_and_normalizes(self):
        from src.expression_detect import parse_keywords
        assert parse_keywords(' beach ,  sunset\nbeach ') == ['beach', 'sunset']
        assert parse_keywords('') == []
        assert parse_keywords(None) == []

    def test_format_roundtrips(self):
        from src.expression_detect import format_keywords, parse_keywords
        text = format_keywords(['beach', 'sunset', 'beach'])
        assert text == 'beach, sunset'
        assert parse_keywords(text) == ['beach', 'sunset']


class TestKeywordMatching:
    def test_best_match_wins(self):
        from src.expression_detect import detect_keyword_match
        mapping = {'beach.png': 'beach, waves', 'fire.png': 'fire, flames'}
        assert detect_keyword_match('the waves crash on the beach', mapping) == 'beach.png'
        assert detect_keyword_match('the fire roars', mapping) == 'fire.png'

    def test_no_match_returns_empty(self):
        from src.expression_detect import detect_keyword_match
        assert detect_keyword_match('nothing relevant', {'a.png': 'beach'}) == ''
        assert detect_keyword_match('beach', {}) == ''

    def test_distinct_hits_beat_repeats(self):
        from src.expression_detect import detect_keyword_match
        mapping = {'a.png': 'happy, smile, joy', 'b.png': 'sad'}
        # "sad" once vs three distinct happy words -> a.png wins.
        assert detect_keyword_match('sad happy smile joy', mapping) == 'a.png'

    def test_whole_word_only(self):
        from src.expression_detect import detect_keyword_match
        mapping = {'a.png': 'mad'}
        assert detect_keyword_match('made it home', mapping) == ''

    def test_tie_prefers_the_shorter_list(self):
        from src.expression_detect import detect_keyword_match
        mapping = {'specific.png': 'storm', 'sprawling.png': 'storm, rain, wind'}
        assert detect_keyword_match('a storm', mapping) == 'specific.png'

    def test_accepts_comma_separated_strings(self):
        from src.expression_detect import detect_keyword_match
        assert detect_keyword_match('sunset', {'a.png': 'beach, sunset'}) == 'a.png'
