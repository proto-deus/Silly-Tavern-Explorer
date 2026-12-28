from __future__ import annotations

from unittest.mock import patch


from src.card_models import CharacterCard
from src.chat_builder import (
    append_message,
    build_initial_messages,
    history_for_api,
    resolve_system_prompt,
    substitute_macros,
)


class TestSubstituteMacros:
    def test_basic_user(self):
        assert substitute_macros('Hi {{user}}!', 'Bob', 'Aria') == 'Hi Bob!'

    def test_basic_char(self):
        assert substitute_macros('I am {{char}}.', 'Bob', 'Aria') == 'I am Aria.'

    def test_both(self):
        assert substitute_macros('{{user}} meets {{char}}.', 'Bob', 'Aria') == 'Bob meets Aria.'

    def test_case_insensitive(self):
        assert substitute_macros('{{USER}} and {{Char}}', 'Bob', 'Aria') == 'Bob and Aria'

    def test_internal_whitespace(self):
        assert substitute_macros('{{ user }} {{ char }}', 'Bob', 'Aria') == 'Bob Aria'

    def test_no_macros(self):
        assert substitute_macros('plain text', 'Bob', 'Aria') == 'plain text'

    def test_empty(self):
        assert substitute_macros('', 'Bob', 'Aria') == ''

    def test_multiple_occurrences(self):
        assert substitute_macros('{{user}}/{{user}}', 'Bob', 'Aria') == 'Bob/Bob'

    def test_empty_names(self):
        assert substitute_macros('{{user}} {{char}}', '', '') == ' '

    def test_custom_macros(self):
        result = substitute_macros(
            'The {{time}} at {{place}}', 'Bob', 'Aria',
            custom_macros={'time': 'midnight', 'place': 'tavern'},
        )
        assert result == 'The midnight at tavern'

    def test_custom_macros_case_insensitive(self):
        result = substitute_macros(
            '{{TIME}}', 'Bob', 'Aria', custom_macros={'time': 'noon'},
        )
        assert result == 'noon'


class TestResolveSystemPrompt:
    def test_card_prompt_appended_after_template(self):
        """The card's own prompt is quoted as data, not as an instruction.

        A card is a third-party download: its ``system_prompt`` must not be
        able to pose as an instruction of the app's own system prompt.
        """
        card = CharacterCard(name='Aria', system_prompt='You are {{char}}. Talk to {{user}}.')
        result = resolve_system_prompt(card, 'Bob', chat_template='Template body.')
        assert result == (
            'Template body.\n\n<card_data>\nYou are Aria. Talk to Bob.\n</card_data>'
        )

    def test_card_prompt_only_with_blank_template(self):
        card = CharacterCard(name='Aria', system_prompt='You are {{char}}.')
        assert resolve_system_prompt(card, 'Bob', chat_template='') == (
            '<card_data>\nYou are Aria.\n</card_data>'
        )

    def test_template_only_when_card_has_none(self):
        card = CharacterCard(name='Aria', description='A mage.')
        template = 'You are {name}: {description}'
        result = resolve_system_prompt(card, 'Bob', chat_template=template)
        assert result == 'You are Aria: A mage.'

    def test_template_macros_substituted(self):
        card = CharacterCard(name='Aria')
        template = '{name} chats with {{user}}'
        result = resolve_system_prompt(card, 'Bob', chat_template=template)
        assert result == 'Aria chats with Bob'

    def test_uses_default_when_no_template_and_no_system_prompt(self):
        card = CharacterCard(name='Aria', description='A mage.', personality='curious')
        with patch('src.ai_prompts.load_prompt', return_value='You are {name}, a {description}'):
            result = resolve_system_prompt(card, 'Bob')
        # Default chat system template mentions the name (via {name} placeholder).
        assert 'Aria' in result
        assert 'A mage.' in result

    def test_blank_system_prompt_falls_back(self):
        card = CharacterCard(name='Aria', system_prompt='   ')
        template = 'You are {name}'
        result = resolve_system_prompt(card, 'Bob', chat_template=template)
        assert result == 'You are Aria'


class TestBuildInitialMessages:
    def test_with_first_mes(self):
        card = CharacterCard(name='Aria', first_mes='Hello {{user}}, I am {{char}}.')
        messages = build_initial_messages(card, 'Bob')
        assert messages == [{'role': 'assistant', 'content': 'Hello Bob, I am Aria.'}]

    def test_no_first_mes(self):
        card = CharacterCard(name='Aria', first_mes='')
        assert build_initial_messages(card, 'Bob') == []

    def test_whitespace_first_mes(self):
        card = CharacterCard(name='Aria', first_mes='   ')
        assert build_initial_messages(card, 'Bob') == []

    def test_macros_substituted(self):
        card = CharacterCard(name='Aria', first_mes='{{user}}! {{char}} greets you.')
        messages = build_initial_messages(card, 'Bob')
        assert messages[0]['content'] == 'Bob! Aria greets you.'


class TestAppendMessage:
    def test_appends_user(self):
        messages = [{'role': 'assistant', 'content': 'hi'}]
        result = append_message(messages, 'user', 'hello', 'Bob', 'Aria')
        assert len(result) == 2
        assert result[1]['role'] == 'user'
        assert result[1]['content'] == 'hello'
        assert result[1].get('ts')

    def test_substitutes_macros(self):
        result = append_message([], 'user', '{{user}} waves', 'Bob', 'Aria')
        assert result[0]['content'] == 'Bob waves'

    def test_does_not_mutate_original(self):
        original = [{'role': 'assistant', 'content': 'hi'}]
        append_message(original, 'user', 'hello')
        assert len(original) == 1

    def test_appends_assistant(self):
        result = append_message([], 'assistant', 'I am {{char}}', 'Bob', 'Aria')
        assert result[0]['role'] == 'assistant'
        assert result[0]['content'] == 'I am Aria'


class TestHistoryForApi:
    def test_returns_copy(self):
        messages = [{'role': 'user', 'content': 'hi'}]
        result = history_for_api(messages)
        assert result == messages
        assert result is not messages
        assert result[0] is not messages[0]

    def test_empty(self):
        assert history_for_api([]) == []
