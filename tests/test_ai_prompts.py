from __future__ import annotations

from unittest.mock import patch


from src import ai_prompts
from src.ai_prompts import (
    DEFAULT_CHARACTER_SYSTEM,
    DEFAULT_MISSING_TAGS_SYSTEM,
    DEFAULT_SUMMARY_SYSTEM,
    DEFAULT_TAGS_SYSTEM,
    DEFAULT_TAGS_USER,
    build_attribute_update_prompts,
    build_character_prompts,
    build_chat_system,
    build_memory_summary_prompts,
    build_missing_tags_prompts,
    build_summary_prompts,
    build_tags_prompts,
    default_prompt,
    substitute,
    validate_placeholders,
)
from src.card_models import CharacterCard


def _sample_card() -> CharacterCard:
    return CharacterCard(
        name='Aria',
        description='An elven mage.',
        personality='Curious',
        scenario='The Academy',
        first_mes='Hello there!',
    )


class TestSubstitute:
    def test_basic(self):
        assert substitute('Hello {name}!', name='World') == 'Hello World!'

    def test_missing_placeholder_is_empty(self):
        assert substitute('Hello {name}! You are {role}.', name='Aria') == 'Hello Aria! You are .'

    def test_no_placeholders(self):
        assert substitute('plain text') == 'plain text'

    def test_empty_template(self):
        assert substitute('') == ''

    def test_none_value(self):
        assert substitute('Desc: {description}', description=None) == 'Desc: None'

    def test_multiple_placeholders(self):
        result = substitute('{a}+{b}={c}', a='1', b='2', c='3')
        assert result == '1+2=3'

    def test_escaped_braces_passthrough(self):
        # Literal braces are preserved as single braces after formatting.
        assert substitute('{{literal}} {x}', x='y') == '{literal} y'


class TestValidatePlaceholders:
    def test_finds_placeholders(self):
        assert validate_placeholders('{name} and {description}') == ['name', 'description']

    def test_dedupes(self):
        assert validate_placeholders('{name} {name}') == ['name']

    def test_preserves_order(self):
        assert validate_placeholders('{scenario} {name} {first_mes}') == ['scenario', 'name', 'first_mes']

    def test_no_placeholders(self):
        assert validate_placeholders('no placeholders here') == []

    def test_ignores_escaped_braces(self):
        assert validate_placeholders('{{literal}} {real}') == ['real']

    def test_underscore_and_digits(self):
        assert validate_placeholders('{first_mes} {tag1}') == ['first_mes', 'tag1']


class TestDefaultPrompt:
    def test_known_key(self):
        assert default_prompt('tags_system') == DEFAULT_TAGS_SYSTEM

    def test_unknown_key(self):
        assert default_prompt('nonexistent') == ''


class TestBuildTagsPrompts:
    def test_uses_defaults_when_no_templates(self):
        card = _sample_card()
        with patch('src.ai_prompts.load_prompt') as mock_load:
            mock_load.side_effect = lambda k: default_prompt(k)
            system, user = build_tags_prompts(card)
        # The template carries escaped literal braces (the JSON anchor in
        # the JSON-only rule), so the built prompt equals the *rendered*
        # default, exactly like the character prompt below.
        assert system == substitute(DEFAULT_TAGS_SYSTEM)
        assert 'Character: Aria' in user
        assert 'Description: An elven mage.' in user
        assert 'Personality: Curious' in user
        assert 'Scenario: The Academy' in user

    def test_uses_explicit_templates(self):
        card = _sample_card()
        templates = {
            'tags_system': 'SYS {name}',
            'tags_user': 'USER {description}',
        }
        system, user = build_tags_prompts(card, templates)
        # The untrusted-data guard is always part of the system prompt, even
        # when the user replaced the template.
        assert system.startswith('SYS Aria')
        assert ai_prompts.CARD_DATA_GUARD in system
        assert user == 'USER An elven mage.'

    def test_missing_field_is_empty(self):
        card = CharacterCard(name='X')
        templates = {'tags_system': '[{name}][{description}]', 'tags_user': 'u'}
        system, user = build_tags_prompts(card, templates)
        assert system.startswith('[X][]')
        assert user == 'u'


class TestBuildMissingTagsPrompts:
    def test_uses_defaults_when_no_templates(self):
        card = CharacterCard(
            name='Aria',
            description='An elven mage.',
            personality='Curious',
            scenario='The Academy',
            tags=['mage', 'elf'],
        )
        with patch('src.ai_prompts.load_prompt') as mock_load:
            mock_load.side_effect = lambda k: default_prompt(k)
            system, user = build_missing_tags_prompts(card)
        assert system == substitute(DEFAULT_MISSING_TAGS_SYSTEM)
        assert 'Character: Aria' in user
        assert 'Existing tags: mage, elf' in user

    def test_uses_explicit_templates(self):
        card = CharacterCard(name='Aria', tags=['mage'])
        templates = {
            'missing_tags_system': 'SYS {name}',
            'missing_tags_user': 'USER {existing_tags}',
        }
        system, user = build_missing_tags_prompts(card, templates)
        assert system.startswith('SYS Aria')
        assert ai_prompts.CARD_DATA_GUARD in system
        assert user == 'USER mage'

    def test_no_existing_tags_shows_none(self):
        card = CharacterCard(name='X')
        templates = {
            'missing_tags_system': 'S',
            'missing_tags_user': 'tags=[{existing_tags}]',
        }
        _system, user = build_missing_tags_prompts(card, templates)
        assert user == 'tags=[(none)]'


class TestBuildSummaryPrompts:
    def test_defaults_substitute_first_mes(self):
        card = _sample_card()
        with patch('src.ai_prompts.load_prompt') as mock_load:
            mock_load.side_effect = lambda k: default_prompt(k)
            system, user = build_summary_prompts(card)
        assert system == DEFAULT_SUMMARY_SYSTEM
        assert 'First Message: Hello there!' in user

    def test_explicit_templates(self):
        card = _sample_card()
        templates = {
            'summary_system': 'S',
            'summary_user': '{name}-{first_mes}',
        }
        system, user = build_summary_prompts(card, templates)
        assert system.startswith('S')
        assert ai_prompts.CARD_DATA_GUARD in system
        assert user == 'Aria-Hello there!'


class TestBuildCharacterPrompts:
    def test_defaults(self):
        with patch('src.ai_prompts.load_prompt') as mock_load:
            mock_load.side_effect = lambda k: default_prompt(k)
            system, user = build_character_prompts('a dwarf', 'shy')
        # The template is rendered, so the literal braces of the JSON shape
        # come out single while the SillyTavern macros stay doubled.
        assert system == substitute(
            DEFAULT_CHARACTER_SYSTEM, concept='a dwarf', extra='shy', length='',
        )
        assert '{{user}}: ' in system
        assert 'Concept: a dwarf' in user
        assert 'Additional instructions: shy' in user

    def test_explicit_templates(self):
        templates = {
            'character_system': 'SYS',
            'character_user': 'Concept: {concept} | Extra: {extra}',
        }
        system, user = build_character_prompts('dwarf', 'shy', templates)
        assert system == 'SYS'
        assert user == 'Concept: dwarf | Extra: shy'

    def test_empty_extra(self):
        templates = {
            'character_system': 'SYS',
            'character_user': 'C: {concept} E: {extra}',
        }
        system, user = build_character_prompts('dwarf', '', templates)
        assert user == 'C: dwarf E: '


class TestBuildChatSystem:
    def test_defaults(self):
        card = _sample_card()
        with patch('src.ai_prompts.load_prompt') as mock_load:
            mock_load.side_effect = lambda k: default_prompt(k)
            system = build_chat_system(card)
        assert 'roleplaying as Aria' in system
        # The character definition is injected as its own labelled blocks by
        # chat_builder.system_prompt_blocks; the default template no longer
        # inlines it (so cards with their own system_prompt still get it).
        assert 'An elven mage.' not in system

    def test_explicit_template(self):
        card = _sample_card()
        templates = {'chat_system': 'You are {name}: {description}'}
        assert build_chat_system(card, templates) == 'You are Aria: An elven mage.'


class TestBuildMemorySummaryPrompts:
    def test_defaults(self):
        with patch('src.ai_prompts.load_prompt') as mock_load:
            mock_load.side_effect = lambda k: default_prompt(k)
            system, user = build_memory_summary_prompts('User: hi\nAria: hello')
        assert system == ai_prompts.DEFAULT_MEMORY_SUMMARY_SYSTEM
        assert 'User: hi' in user
        assert 'Aria: hello' in user

    def test_explicit_templates(self):
        templates = {
            'memory_summary_system': 'SYS',
            'memory_summary_user': 'Conv: {conversation}',
        }
        system, user = build_memory_summary_prompts('hello', templates)
        assert system == 'SYS'
        assert user == 'Conv: hello'

    def test_empty_conversation(self):
        templates = {
            'memory_summary_system': 'SYS',
            'memory_summary_user': '[{conversation}]',
        }
        _system, user = build_memory_summary_prompts('', templates)
        assert user == '[]'


class TestBuildAttributeUpdatePrompts:
    def test_defaults(self):
        with patch('src.ai_prompts.load_prompt') as mock_load:
            mock_load.side_effect = lambda k: default_prompt(k)
            system, user = build_attribute_update_prompts(
                [
                    {'name': 'Setting', 'value': 'the tavern',
                     'description': 'Where the scene takes place.'},
                    {'name': 'Char mood', 'value': ''},
                    {'name': 'Char clothing', 'value': 'traveling cloak'},
                ],
                'User: hi\nAria: hello',
            )
        assert system == ai_prompts.DEFAULT_ATTRIBUTE_UPDATE_SYSTEM
        assert 'Setting: the tavern' in user
        assert '  (What to watch for: Where the scene takes place.)' in user
        assert 'Char mood: (unset)' in user
        assert 'Char clothing: traveling cloak' in user
        assert 'User: hi' in user

    def test_description_note_only_when_set(self):
        templates = {
            'attribute_update_system': 'SYS',
            'attribute_update_user': '{attributes}',
        }
        _system, user = build_attribute_update_prompts(
            [{'name': 'Char mood', 'value': 'smug'}], 'hey', templates,
        )
        assert user == 'Char mood: smug'

    def test_disabled_attributes_skipped(self):
        templates = {
            'attribute_update_system': 'SYS',
            'attribute_update_user': '{attributes}',
        }
        _system, user = build_attribute_update_prompts(
            [
                {'name': 'Setting', 'value': 'docks'},
                {'name': 'Char mood', 'value': 'smug', 'enabled': False},
            ],
            'hey', templates,
        )
        assert user == 'Setting: docks'

    def test_explicit_templates(self):
        templates = {
            'attribute_update_system': 'SYS',
            'attribute_update_user': '{attributes} | {conversation}',
        }
        system, user = build_attribute_update_prompts(
            [{'name': 'Setting', 'value': 'docks'}], 'hey', templates,
        )
        assert system == 'SYS'
        assert user == 'Setting: docks | hey'

    def test_no_attributes(self):
        templates = {
            'attribute_update_system': 'SYS',
            'attribute_update_user': '[{attributes}]',
        }
        _system, user = build_attribute_update_prompts([], '', templates)
        assert user == '[(none)]'


class TestLoadSavePrompt:
    def test_load_returns_default_when_unset(self):
        with patch('src.settings_manager._get_settings') as mock_settings:
            mock = mock_settings.return_value
            mock.value.return_value = ''
            result = ai_prompts.load_prompt('tags_system')
        assert result == DEFAULT_TAGS_SYSTEM

    def test_load_returns_stored_value(self):
        with patch('src.settings_manager._get_settings') as mock_settings:
            mock = mock_settings.return_value
            mock.value.return_value = 'custom template'
            result = ai_prompts.load_prompt('tags_system')
        assert result == 'custom template'

    def test_save_persists_nondefault(self):
        with patch('src.settings_manager._get_settings') as mock_settings:
            mock = mock_settings.return_value
            ai_prompts.save_prompt('tags_system', 'my custom')
            mock.setValue.assert_called_once_with('ai/prompts/tags_system', 'my custom')

    def test_save_removes_when_equal_to_default(self):
        with patch('src.settings_manager._get_settings') as mock_settings:
            mock = mock_settings.return_value
            ai_prompts.save_prompt('tags_system', DEFAULT_TAGS_SYSTEM)
            mock.remove.assert_called_once_with('ai/prompts/tags_system')

    def test_save_removes_when_empty(self):
        with patch('src.settings_manager._get_settings') as mock_settings:
            mock = mock_settings.return_value
            ai_prompts.save_prompt('tags_system', '')
            mock.remove.assert_called_once_with('ai/prompts/tags_system')

    def test_reset_removes_and_returns_default(self):
        with patch('src.settings_manager._get_settings') as mock_settings:
            mock = mock_settings.return_value
            result = ai_prompts.reset_prompt('tags_user')
        mock.remove.assert_called_once_with('ai/prompts/tags_user')
        assert result == DEFAULT_TAGS_USER


class TestLoadAllPrompts:
    def test_returns_all_keys(self):
        with patch('src.ai_prompts.load_prompt') as mock_load:
            mock_load.side_effect = lambda k: f'custom-{k}'
            result = ai_prompts.load_all_prompts()
        assert set(result.keys()) == set(ai_prompts.PROMPT_KEYS)
        assert result['tags_system'] == 'custom-tags_system'
