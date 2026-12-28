from __future__ import annotations

import json

import pytest

from src.card_models import BookEntry, CharacterBook
from src import lorebook_store


@pytest.fixture(autouse=True)
def lorebook_home(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    return tmp_path / 'lorebooks'


def make_entry(name='Dragon', keys=None, content='A great red wyrm.') -> BookEntry:
    return BookEntry(
        name=name,
        keys=keys or ['dragon'],
        content=content,
        enabled=True,
        insertion_order=100,
        depth=4,
        position='before_char',
    )


class TestStorage:
    def test_save_and_load_round_trip(self):
        book = CharacterBook(
            name='My Book', description='Testing', scan_depth=3,
            token_budget=512, recursive_scanning=True,
            entries=[make_entry()],
        )
        filename = lorebook_store.save_lorebook('my_book.json', book)
        loaded = lorebook_store.load_lorebook(filename)
        assert loaded is not None
        assert loaded.name == 'My Book'
        assert loaded.description == 'Testing'
        assert loaded.scan_depth == 3
        assert loaded.token_budget == 512
        assert loaded.recursive_scanning is True
        assert len(loaded.entries) == 1
        assert loaded.entries[0].keys == ['dragon']
        assert loaded.entries[0].content == 'A great red wyrm.'

    def test_load_missing_returns_none(self):
        assert lorebook_store.load_lorebook('nope.json') is None

    def test_load_corrupted_returns_none(self):
        (lorebook_store.get_lorebooks_dir() / 'bad.json').write_text('{oops', encoding='utf-8')
        assert lorebook_store.load_lorebook('bad.json') is None

    def test_list_reports_names_and_counts_sorted(self):
        b = CharacterBook(name='Zeta', entries=[make_entry(), make_entry()])
        lorebook_store.save_lorebook('zeta.json', b)
        a = CharacterBook(name='Alpha', entries=[make_entry()])
        lorebook_store.save_lorebook('alpha.json', a)
        items = lorebook_store.list_lorebooks()
        names = [i['name'] for i in items]
        assert names == sorted(names)
        counts = {i['name']: i['entries'] for i in items}
        assert counts['Zeta'] == 2
        assert counts['Alpha'] == 1

    def test_unique_filename_avoids_collisions(self):
        lorebook_store.save_lorebook('Castle.json', CharacterBook(name='Castle'))
        first = lorebook_store.unique_filename('Castle')
        assert first == 'Castle_1.json'
        lorebook_store.save_lorebook(first, CharacterBook(name='Castle'))
        second = lorebook_store.unique_filename('Castle')
        assert second == 'Castle_2.json'

    def test_unique_filename_sanitizes_invalid_chars(self):
        name = lorebook_store.unique_filename('a<b:c')
        assert name.endswith('.json')
        assert '<' not in name and ':' not in name

    def test_sanitize_book_filename(self):
        assert lorebook_store.sanitize_book_filename('a<b>c:"d') == 'a_b_c__d'
        assert lorebook_store.sanitize_book_filename('  ') == 'untitled'

    def test_delete_removes_file(self):
        fn = lorebook_store.save_lorebook('gone.json', CharacterBook(name='Gone'))
        assert lorebook_store.delete_lorebook(fn) is True
        assert lorebook_store.load_lorebook(fn) is None


class TestStWorldInfoConversion:
    ST_ENTRY = {
        'uid': 0,
        'key': ['dragon', 'wyrm'],
        'keysecondary': ['fire'],
        'comment': 'Red Dragon',
        'content': 'A huge red dragon.',
        'constant': False,
        'order': 100,
        'position': 0,
        'disable': False,
        'depth': 4,
        'caseSensitive': True,
        'matchWholeWords': True,
        'probability': 100,
        'customFutureField': {'x': 1},
    }

    def test_st_to_book(self):
        raw = {'entries': {'0': dict(self.ST_ENTRY)}}
        book = lorebook_store.st_world_info_to_book(raw)
        assert len(book.entries) == 1
        e = book.entries[0]
        assert e.name == 'Red Dragon'
        assert e.keys == ['dragon', 'wyrm']
        assert e.content == 'A huge red dragon.'
        assert e.enabled is True
        assert e.insertion_order == 100
        assert e.position == 'before_char'
        assert e.case_sensitive is True
        assert e.match_whole_words is True
        # Unknown fields preserved.
        assert e.extensions['customFutureField'] == {'x': 1}
        assert e.extensions['uid'] == 0
        assert e.extensions['keysecondary'] == ['fire']

    def test_st_disable_flag(self):
        raw = {'entries': {'0': {**self.ST_ENTRY, 'disable': True}}}
        book = lorebook_store.st_world_info_to_book(raw)
        assert book.entries[0].enabled is False

    def test_st_position_after_char(self):
        raw = {'entries': {'0': {**self.ST_ENTRY, 'position': 1}}}
        book = lorebook_store.st_world_info_to_book(raw)
        assert book.entries[0].position == 'after_char'

    def test_entries_ordered_by_uid(self):
        raw = {
            'entries': {
                '7': {**self.ST_ENTRY, 'uid': 7, 'comment': 'B'},
                '2': {**self.ST_ENTRY, 'uid': 2, 'comment': 'A'},
            },
        }
        book = lorebook_store.st_world_info_to_book(raw)
        assert [e.name for e in book.entries] == ['A', 'B']

    def test_book_to_st_round_trip(self):
        original = lorebook_store.st_world_info_to_book(
            {'entries': {'0': dict(self.ST_ENTRY)}},
        )
        st = lorebook_store.book_to_st_world_info(original)
        again = lorebook_store.st_world_info_to_book(st)
        e = again.entries[0]
        assert e.name == 'Red Dragon'
        assert e.keys == ['dragon', 'wyrm']
        assert e.content == 'A huge red dragon.'
        assert e.insertion_order == 100
        assert e.case_sensitive is True
        assert e.match_whole_words is True
        assert e.extensions['customFutureField'] == {'x': 1}

    def test_export_shape(self):
        book = CharacterBook(name='N', entries=[make_entry()])
        st = lorebook_store.book_to_st_world_info(book)
        assert set(st['entries'].keys()) == {'0'}
        entry = st['entries']['0']
        assert entry['comment'] == 'Dragon'
        assert entry['key'] == ['dragon']
        assert entry['disable'] is False
        assert entry['position'] == 0


class TestParseBookJson:
    def test_v2_format_detected(self):
        book = CharacterBook(name='V2', entries=[make_entry()])
        parsed = lorebook_store.parse_book_json(json.loads(json.dumps(book.to_dict())))
        assert parsed.name == 'V2'
        assert parsed.entries[0].keys == ['dragon']

    def test_st_format_detected(self):
        raw = {'entries': {'0': dict(TestStWorldInfoConversion.ST_ENTRY)}}
        parsed = lorebook_store.parse_book_json(raw)
        assert parsed.entries[0].name == 'Red Dragon'

    def test_v2_entries_keyed_by_uid_parsed(self):
        """Regression: V2-shaped entries stored as a mapping used to be dropped."""
        raw = {'name': 'Keyed', 'entries': {
            '1': {'name': 'B', 'keys': ['bee'], 'content': 'B content'},
            '0': {'name': 'A', 'keys': ['ay'], 'content': 'A content'},
        }}
        book = lorebook_store.parse_book_json(raw)
        assert len(book.entries) == 2
        # Sorted by numeric key, not lexicographically.
        assert [e.name for e in book.entries] == ['A', 'B']
        assert book.entries[0].keys == ['ay']

    def test_st_entries_as_list_keep_keys(self):
        """Regression: ST exports with a list-shaped entries value lost keys."""
        raw = {'entries': [
            {'uid': 1, 'key': ['wolf'], 'comment': 'Wolf',
             'content': 'Howls.', 'disable': False, 'order': 100},
            {'uid': 0, 'key': ['cat'], 'comment': 'Cat',
             'content': 'Meow.', 'disable': False, 'order': 100},
        ]}
        book = lorebook_store.parse_book_json(raw)
        assert len(book.entries) == 2
        assert [e.name for e in book.entries] == ['Cat', 'Wolf']
        assert book.entries[0].keys == ['cat']
        assert book.entries[1].keys == ['wolf']

    def test_string_valued_key_is_not_split_into_characters(self):
        """Regression: "key": "dragon" iterated as the string's characters,
        so the entry matched almost any text and never fired its keyword."""
        raw = {'entries': [
            {'uid': 1, 'key': 'dragon', 'comment': 'D',
             'content': 'Roar.', 'disable': False, 'order': 100},
        ]}
        book = lorebook_store.parse_book_json(raw)
        assert book.entries[0].keys == ['dragon']

    def test_string_valued_secondary_and_nai_keys(self):
        raw = {'entries': [
            {'uid': 1, 'key': ['a'], 'keysecondary': 'second',
             'comment': 'C', 'content': 'x', 'disable': False, 'order': 100},
        ]}
        book = lorebook_store.parse_book_json(raw)
        assert book.entries[0].extensions.get('keysecondary') == ['second']

        nai = {
            'lorebookVersion': 3, 'entryDisplayMode': 1, 'categories': [],
            'entries': {
                'k': {'text': 't', 'displayName': 'N', 'keys': 'solo',
                      'enabled': True, 'id': 1},
            },
        }
        book2 = lorebook_store.parse_book_json(nai)
        assert book2.entries[0].keys == ['solo']

    def test_nai_lorebook_parsed(self):
        raw = {
            'lorebookVersion': 3,
            'entryDisplayMode': 1,
            'categories': [],
            'entries': {
                'abc': {'text': 'Alice stuff', 'displayName': 'Alice',
                        'keys': ['alice'], 'enabled': True, 'id': 7},
                'def': {'text': '', 'displayName': 'Empty',
                        'keys': [], 'enabled': True, 'id': 8},
            },
        }
        assert lorebook_store.looks_like_nai_lorebook(raw) is True
        book = lorebook_store.parse_book_json(raw)
        assert len(book.entries) == 2
        alice = book.entries[0]
        assert alice.name == 'Alice'
        assert alice.keys == ['alice']
        assert alice.content == 'Alice stuff'
        assert alice.enabled is True

    def test_card_with_embedded_character_book_parsed(self):
        raw = {
            'spec': 'chara_card_v2',
            'data': {
                'name': 'Alice',
                'character_book': {
                    'name': '',
                    'entries': [{'name': 'A', 'keys': ['x'], 'content': 'stuff'}],
                },
            },
        }
        book = lorebook_store.parse_book_json(raw)
        assert len(book.entries) == 1
        assert book.entries[0].keys == ['x']
        assert book.name == 'Alice'

    def test_from_dict_mixed_and_non_dict_values_ignored(self):
        from src.card_models import CharacterBook as CB
        b = CB.from_dict({'entries': {'0': {'keys': ['k'], 'content': 'c'},
                                      'junk': 'nope'}})
        assert len(b.entries) == 1


class TestParseGeneratedBook:
    def test_plain_json_object(self):
        text = json.dumps({
            'name': 'Castles',
            'description': 'Fortresses',
            'entries': [
                {'name': 'Keep', 'keys': ['keep', 'fortress'],
                 'content': 'The central tower.', 'insertion_order': 100},
            ],
        })
        book = lorebook_store.parse_generated_book(text)
        assert book is not None
        assert book.name == 'Castles'
        assert len(book.entries) == 1
        assert book.entries[0].keys == ['keep', 'fortress']

    def test_markdown_fenced_json(self):
        inner = json.dumps({'entries': [{'name': 'X', 'keys': 'a, b', 'content': 'C'}]})
        text = f'Here you go!\n```json\n{inner}\n```\nDone.'
        book = lorebook_store.parse_generated_book(text)
        assert book is not None
        assert book.entries[0].keys == ['a', 'b']

    def test_bare_array_accepted(self):
        text = json.dumps([{'name': 'Y', 'keys': ['k'], 'content': 'v'}])
        book = lorebook_store.parse_generated_book(text)
        assert book is not None
        assert len(book.entries) == 1

    def test_string_keys_split_on_commas_and_deduped(self):
        text = json.dumps({'entries': [{'name': 'K', 'keys': 'sword, Shield , sword',
                                        'content': 'metal'}]})
        book = lorebook_store.parse_generated_book(text)
        assert book.entries[0].keys == ['sword', 'Shield']

    def test_entries_without_content_skipped(self):
        text = json.dumps({'entries': [
            {'name': 'empty', 'keys': [], 'content': ''},
            {'name': 'ok', 'keys': ['k'], 'content': 'fine'},
        ]})
        book = lorebook_store.parse_generated_book(text)
        assert [e.name for e in book.entries] == ['ok']

    def test_garbage_returns_none(self):
        assert lorebook_store.parse_generated_book('no json here at all') is None
        assert lorebook_store.parse_generated_book('{"entries": "notalist"}') is None
        assert lorebook_store.parse_generated_book('') is None


class TestCleanGeneratedText:
    def test_strip_fences(self):
        assert lorebook_store.clean_generated_text('```text\nhello\n```') == 'hello'

    def test_strip_matching_quotes(self):
        assert lorebook_store.clean_generated_text('"quoted"') == 'quoted'

    def test_plain_text_passthrough(self):
        assert lorebook_store.clean_generated_text('plain words') == 'plain words'
