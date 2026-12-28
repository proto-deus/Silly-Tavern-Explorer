from __future__ import annotations



from src.card_models import CharacterCard, build_duplicate_card


class TestFromSpecDict:
    def test_v2_round_trip(self, card_data_v2: dict):
        card = CharacterCard.from_spec_dict(card_data_v2, source_path='/fake/path.png')
        assert card.name == 'Test Hero'
        assert card.description == 'A brave warrior for testing.'
        assert card.personality == 'Bold and curious'
        assert card.scenario == 'In a test dungeon'
        assert card.first_mes == 'Hello, I am Test Hero.'
        assert card.alternate_greetings == ['Greetings, traveler.', 'Line one\nLine two']
        assert card.tags == ['fantasy', 'warrior', 'test']
        assert card.creator == 'TestSuite'
        assert card.talkativeness == 0.7
        assert card.fav is True
        assert card.spec == 'chara_card_v2'
        assert card.spec_version == '2.0'
        assert card.source_path == '/fake/path.png'

    def test_v1_fallback(self):
        raw = {
            'name': 'Simple',
            'description': 'A simple card.',
            'personality': 'Nice',
        }
        card = CharacterCard.from_spec_dict(raw)
        assert card.name == 'Simple'
        assert card.spec == 'chara_card_v1'
        assert card.spec_version == '1.0'

    def test_null_fields_coerced(self):
        raw = {
            'spec': 'chara_card_v2',
            'spec_version': '2.0',
            'name': 'Null Card',
            'data': {
                'name': 'Null Card',
                'description': None,
                'personality': None,
                'scenario': None,
                'first_mes': None,
                'alternate_greetings': None,
                'tags': None,
                'extensions': None,
            },
        }
        card = CharacterCard.from_spec_dict(raw)
        assert card.description == ''
        assert card.personality == ''
        assert card.scenario == ''
        assert card.first_mes == ''
        assert card.alternate_greetings == []
        assert card.tags == []
        assert card.extensions == {}

    def test_non_dict_input(self):
        card = CharacterCard.from_spec_dict('not a dict')  # type: ignore
        assert card.name == ''

    def test_data_not_dict(self):
        raw = {'spec': 'chara_card_v2', 'spec_version': '2.0', 'data': 'broken'}
        card = CharacterCard.from_spec_dict(raw)
        assert card.name == ''

    def test_create_date_auto_set(self):
        card = CharacterCard(name='Test')
        assert card.create_date  # not empty


class TestToSpecDict:
    def test_round_trip_preserves_fields(self):
        card = CharacterCard(
            name='Round Trip',
            description='Testing round trips.',
            personality='Thorough',
            alternate_greetings=['Hello\nWorld'],
            tags=['test'],
            creator='Tester',
            talkativeness=0.3,
            fav=True,
            spec='chara_card_v2',
            spec_version='2.0',
        )
        d = card.to_spec_dict()
        assert d['spec'] == 'chara_card_v2'
        assert d['name'] == 'Round Trip'
        assert d['data']['name'] == 'Round Trip'
        assert d['data']['alternate_greetings'] == ['Hello\nWorld']
        assert d['data']['extensions']['talkativeness'] == 0.3
        assert d['data']['extensions']['fav'] is True

    def test_extensions_override_talkativeness(self):
        card = CharacterCard(
            name='Ext Test',
            talkativeness=0.9,
            extensions={'talkativeness': 0.1, 'custom': 'value'},
        )
        d = card.to_spec_dict()
        assert d['data']['extensions']['talkativeness'] == 0.9
        assert d['data']['extensions']['custom'] == 'value'

    def test_fav_override(self):
        card = CharacterCard(
            name='Fav Test',
            fav=True,
            extensions={'fav': False},
        )
        d = card.to_spec_dict()
        assert d['data']['extensions']['fav'] is True
        assert d['fav'] is True

    def test_create_date_in_data_object(self):
        # The V2 spec places create_date inside the data object.
        card = CharacterCard(name='Date Test', create_date='2024-01-15')
        d = card.to_spec_dict()
        assert d['create_date'] == '2024-01-15'
        assert d['data']['create_date'] == '2024-01-15'


class TestNullSafety:
    def test_full_text_for_tokens_null_safe(self):
        card = CharacterCard()
        card.description = None  # type: ignore
        card.personality = None  # type: ignore
        text = card.full_text_for_tokens()
        assert isinstance(text, str)

    def test_summary_text_null_safe(self):
        card = CharacterCard()
        card.description = None  # type: ignore
        card.personality = None  # type: ignore
        card.scenario = None  # type: ignore
        text = card.summary_text()
        assert isinstance(text, str)


class TestBuildDuplicateCard:
    def _make_card(self) -> CharacterCard:
        return CharacterCard(
            name='Original',
            description='A brave hero.',
            personality='Bold',
            scenario='A dungeon',
            first_mes='Hello!',
            mes_example='Example',
            creator_notes='Notes',
            system_prompt='System',
            post_history_instructions='PHI',
            alternate_greetings=['Hi', 'Yo'],
            tags=['fantasy', 'hero'],
            creator='Tester',
            character_version='1.0',
            talkativeness=0.7,
            fav=True,
            extensions={'custom': 'val', 'talkativeness': 0.7, 'fav': True},
            spec='chara_card_v2',
            spec_version='2.0',
            create_date='2024-01-01',
        )

    def test_name_has_copy_suffix(self):
        clone = build_duplicate_card(self._make_card())
        assert clone.name == 'Original (copy)'

    def test_fav_cleared(self):
        clone = build_duplicate_card(self._make_card())
        assert clone.fav is False

    def test_create_date_reset(self):
        clone = build_duplicate_card(self._make_card())
        assert clone.create_date != '2024-01-01'
        assert clone.create_date  # auto-set to today

    def test_preserves_content_fields(self):
        base = self._make_card()
        clone = build_duplicate_card(base)
        assert clone.description == base.description
        assert clone.personality == base.personality
        assert clone.scenario == base.scenario
        assert clone.first_mes == base.first_mes
        assert clone.mes_example == base.mes_example
        assert clone.creator_notes == base.creator_notes
        assert clone.system_prompt == base.system_prompt
        assert clone.post_history_instructions == base.post_history_instructions

    def test_preserves_lists(self):
        base = self._make_card()
        clone = build_duplicate_card(base)
        assert clone.tags == base.tags
        assert clone.alternate_greetings == base.alternate_greetings

    def test_preserves_meta_fields(self):
        base = self._make_card()
        clone = build_duplicate_card(base)
        assert clone.creator == base.creator
        assert clone.character_version == base.character_version
        assert clone.talkativeness == base.talkativeness
        assert clone.spec == base.spec
        assert clone.spec_version == base.spec_version

    def test_preserves_extensions(self):
        base = self._make_card()
        clone = build_duplicate_card(base)
        assert clone.extensions == base.extensions

    def test_does_not_mutate_original(self):
        base = self._make_card()
        original_name = base.name
        original_fav = base.fav
        build_duplicate_card(base)
        assert base.name == original_name
        assert base.fav == original_fav

    def test_lists_are_copies(self):
        base = self._make_card()
        clone = build_duplicate_card(base)
        clone.tags.append('new_tag')
        clone.alternate_greetings.append('new_greeting')
        assert 'new_tag' not in base.tags
        assert 'new_greeting' not in base.alternate_greetings

    def test_extensions_are_copies(self):
        base = self._make_card()
        clone = build_duplicate_card(base)
        clone.extensions['new_key'] = 'val'
        assert 'new_key' not in base.extensions
