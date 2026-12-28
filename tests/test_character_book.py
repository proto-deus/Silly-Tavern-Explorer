from __future__ import annotations



from src.card_models import BookEntry, CharacterBook, CharacterCard, parse_character_book


class TestBookEntry:
    def test_default_values(self):
        e = BookEntry()
        assert e.name == ''
        assert e.keys == []
        assert e.content == ''
        assert e.enabled is True
        assert e.insertion_order == 0
        assert e.case_sensitive is False
        assert e.match_whole_words is False
        assert e.depth == 4
        assert e.position == 'before_char'

    def test_round_trip(self):
        e = BookEntry(
            name='Lore',
            keys=['sword', 'blade'],
            content='A legendary sword.',
            enabled=False,
            insertion_order=5,
            case_sensitive=True,
            match_whole_words=True,
            depth=2,
            position='after_char',
        )
        d = e.to_dict()
        assert d['name'] == 'Lore'
        assert d['keys'] == ['sword', 'blade']
        assert d['content'] == 'A legendary sword.'
        assert d['enabled'] is False
        assert d['insertion_order'] == 5
        assert d['case_sensitive'] is True
        assert d['match_whole_words'] is True
        assert d['depth'] == 2
        assert d['position'] == 'after_char'

        restored = BookEntry.from_dict(d)
        assert restored.name == 'Lore'
        assert restored.keys == ['sword', 'blade']
        assert restored.enabled is False
        assert restored.case_sensitive is True
        assert restored.depth == 2

    def test_from_dict_null_safe(self):
        e = BookEntry.from_dict({})
        assert e.name == ''
        assert e.keys == []
        assert e.enabled is True
        assert e.depth == 4

    def test_from_dict_non_dict(self):
        e = BookEntry.from_dict('not a dict')  # type: ignore
        assert e.name == ''

    def test_preserves_extensions(self):
        raw = {
            'name': 'Entry',
            'keys': ['key1'],
            'content': 'Content',
            'extensions': {'custom_field': 'value', 'num': 42},
        }
        e = BookEntry.from_dict(raw)
        assert e.extensions == {'custom_field': 'value', 'num': 42}
        d = e.to_dict()
        assert d['extensions'] == {'custom_field': 'value', 'num': 42}

    def test_coerces_bad_types(self):
        raw = {
            'name': 123,
            'keys': 'not_a_list',
            'enabled': 'yes',
            'insertion_order': '5',
            'depth': None,
            'extensions': 'not_a_dict',
        }
        e = BookEntry.from_dict(raw)
        assert e.name == '123'
        assert e.keys == []
        assert e.enabled is True  # non-bool 'yes' -> default True
        # Numeric strings are coerced, matching _float's long-standing
        # behaviour (ST exports order/depth as strings often enough).
        assert e.insertion_order == 5
        assert e.depth == 4  # None -> default
        assert e.extensions == {}

    def test_non_finite_numbers_do_not_raise(self):
        """Regression: json accepts bare NaN/Infinity, which int()/float()
        then choked on. Such a card must degrade to the default, not crash."""
        e = BookEntry.from_dict({
            'insertion_order': float('nan'),
            'depth': float('inf'),
        })
        assert e.insertion_order == 0
        assert e.depth == 4


class TestCharacterBook:
    def test_default_values(self):
        b = CharacterBook()
        assert b.name == ''
        assert b.description == ''
        assert b.scan_depth is None
        assert b.token_budget is None
        assert b.recursive_scanning is False
        assert b.entries == []

    def test_round_trip(self):
        b = CharacterBook(
            name='My Lorebook',
            description='A test lorebook.',
            scan_depth=10,
            token_budget=500,
            recursive_scanning=True,
            extensions={'author': 'me'},
            entries=[
                BookEntry(name='Entry 1', keys=['a'], content='Content A'),
                BookEntry(name='Entry 2', keys=['b'], content='Content B', enabled=False),
            ],
        )
        d = b.to_dict()
        assert d['name'] == 'My Lorebook'
        assert d['description'] == 'A test lorebook.'
        assert d['scan_depth'] == 10
        assert d['token_budget'] == 500
        assert d['recursive_scanning'] is True
        assert d['extensions'] == {'author': 'me'}
        assert len(d['entries']) == 2
        assert d['entries'][0]['name'] == 'Entry 1'

        restored = CharacterBook.from_dict(d)
        assert restored.name == 'My Lorebook'
        assert restored.scan_depth == 10
        assert restored.token_budget == 500
        assert restored.recursive_scanning is True
        assert len(restored.entries) == 2
        assert restored.entries[0].name == 'Entry 1'
        assert restored.entries[1].enabled is False

    def test_round_trip_empty_book(self):
        b = CharacterBook()
        d = b.to_dict()
        assert 'entries' in d
        assert d['entries'] == []
        assert 'scan_depth' not in d
        assert 'token_budget' not in d
        assert 'recursive_scanning' not in d

    def test_from_dict_null_safe(self):
        b = CharacterBook.from_dict({})
        assert b.name == ''
        assert b.entries == []

    def test_from_dict_non_dict(self):
        b = CharacterBook.from_dict('not a dict')  # type: ignore
        assert b.name == ''
        assert b.entries == []

    def test_from_dict_entries_not_list(self):
        b = CharacterBook.from_dict({'entries': 'not_a_list'})
        assert b.entries == []

    def test_preserves_extensions(self):
        raw = {
            'name': 'Book',
            'extensions': {'depth_back': 3, 'custom': True},
            'entries': [],
        }
        b = CharacterBook.from_dict(raw)
        assert b.extensions == {'depth_back': 3, 'custom': True}

    def test_preserves_entry_extensions(self):
        raw = {
            'entries': [
                {'name': 'E1', 'keys': ['k'], 'extensions': {'role': 'system'}},
            ],
        }
        b = CharacterBook.from_dict(raw)
        assert b.entries[0].extensions == {'role': 'system'}
        d = b.to_dict()
        assert d['entries'][0]['extensions'] == {'role': 'system'}


class TestParseCharacterBook:
    def test_parse_full_dict(self):
        raw = {
            'name': 'Parsed Book',
            'description': 'Parsed.',
            'scan_depth': 5,
            'token_budget': 100,
            'recursive_scanning': True,
            'entries': [
                {'name': 'Entry', 'keys': ['k1', 'k2'], 'content': 'Hello'},
            ],
        }
        book = parse_character_book(raw)
        assert book.name == 'Parsed Book'
        assert book.scan_depth == 5
        assert len(book.entries) == 1
        assert book.entries[0].keys == ['k1', 'k2']

    def test_parse_none(self):
        book = parse_character_book(None)
        assert book.name == ''
        assert book.entries == []

    def test_parse_non_dict(self):
        book = parse_character_book('not a dict')  # type: ignore
        assert book.name == ''


class TestCharacterBookInCard:
    def test_card_with_character_book(self):
        book_dict = {
            'name': 'Test Book',
            'entries': [{'name': 'E1', 'keys': ['k'], 'content': 'C'}],
        }
        raw = {
            'spec': 'chara_card_v2',
            'spec_version': '2.0',
            'name': 'Hero',
            'data': {
                'name': 'Hero',
                'character_book': book_dict,
            },
        }
        card = CharacterCard.from_spec_dict(raw)
        assert card.character_book is not None
        assert isinstance(card.character_book, dict)
        assert card.character_book['name'] == 'Test Book'

    def test_card_to_spec_preserves_character_book(self):
        book_dict = {
            'name': 'Serialize Book',
            'entries': [],
        }
        card = CharacterCard(name='Test', character_book=book_dict)
        d = card.to_spec_dict()
        assert 'character_book' in d['data']
        assert d['data']['character_book']['name'] == 'Serialize Book'

    def test_card_without_character_book_omits_key(self):
        card = CharacterCard(name='Test')
        d = card.to_spec_dict()
        assert 'character_book' not in d['data']

    def test_card_loads_character_book_through_parse(self):
        """Verify the character book can be parsed and round-tripped through the card."""
        book_dict = {
            'name': 'Round Trip',
            'scan_depth': 3,
            'entries': [
                {'name': 'E1', 'keys': ['a'], 'content': 'Content', 'enabled': True},
            ],
        }
        raw = {
            'spec': 'chara_card_v2',
            'spec_version': '2.0',
            'name': 'Hero',
            'data': {
                'name': 'Hero',
                'character_book': book_dict,
            },
        }
        card = CharacterCard.from_spec_dict(raw)
        book = parse_character_book(card.character_book)
        assert book.name == 'Round Trip'
        assert book.scan_depth == 3
        assert len(book.entries) == 1

        edited = book.to_dict()
        assert edited['name'] == 'Round Trip'
        assert edited['scan_depth'] == 3

        card.character_book = edited
        d = card.to_spec_dict()
        assert d['data']['character_book']['name'] == 'Round Trip'
        assert d['data']['character_book']['scan_depth'] == 3


class TestDeepCopySafety:
    def test_to_dict_does_not_mutate_original(self):
        b = CharacterBook(name='Original', entries=[BookEntry(name='E1')])
        d = b.to_dict()
        d['name'] = 'Changed'
        d['entries'][0]['name'] = 'Changed'
        assert b.name == 'Original'
        assert b.entries[0].name == 'E1'

    def test_extensions_not_shared(self):
        ext = {'key': 'val'}
        e = BookEntry(extensions=ext)
        d = e.to_dict()
        d['extensions']['key'] = 'modified'
        assert ext['key'] == 'val'
