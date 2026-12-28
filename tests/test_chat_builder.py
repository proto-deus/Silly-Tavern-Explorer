from __future__ import annotations

from src.chat_builder import (
    apply_attributes,
    apply_memory,
    apply_memories,
    history_for_api,
    make_message,
)


class TestMakeMessage:
    def test_basic(self):
        msg = make_message('user', 'hi')
        assert msg['role'] == 'user'
        assert msg['content'] == 'hi'
        # Messages carry a creation-time stamp (rendering must not invent one).
        assert msg.get('ts')

    def test_empty_content(self):
        msg = make_message('assistant', '')
        assert msg['role'] == 'assistant'
        assert msg['content'] == ''

    def test_with_attachments(self):
        msg = make_message('user', 'hi', [{'kind': 'text', 'name': 'a.txt', 'data': 'x'}])
        assert msg['content'] == 'hi'
        assert msg['attachments'] == [{'kind': 'text', 'name': 'a.txt', 'data': 'x'}]

    def test_no_attachments_key_when_none(self):
        assert 'attachments' not in make_message('user', 'hi')


class TestHistoryForApi:
    def test_plain_messages_copied(self):
        messages = [{'role': 'user', 'content': 'hi'}]
        result = history_for_api(messages)
        assert result == messages
        assert result is not messages

    def test_strips_internal_keys(self):
        messages = [
            {'role': 'user', 'content': 'hi', 'id': 'x', 'attachments': [], 'ts': 'now'},
        ]
        result = history_for_api(messages)
        assert result == [{'role': 'user', 'content': 'hi'}]

    def test_text_attachment_prepended(self):
        messages = [
            {'role': 'user', 'content': 'question', 'attachments': [
                {'kind': 'text', 'name': 'notes.txt', 'data': 'file body'},
            ]},
        ]
        result = history_for_api(messages)
        content = result[0]['content']
        assert isinstance(content, str)
        assert '[Attached file: notes.txt]' in content
        assert 'file body' in content
        assert content.endswith('question')

    def test_multiple_text_attachments(self):
        messages = [
            {'role': 'user', 'content': 'q', 'attachments': [
                {'kind': 'text', 'name': 'a.txt', 'data': 'A'},
                {'kind': 'text', 'name': 'b.txt', 'data': 'B'},
            ]},
        ]
        result = history_for_api(messages)
        content = result[0]['content']
        assert 'a.txt' in content and 'b.txt' in content

    def test_image_attachment_multimodal(self):
        messages = [
            {'role': 'user', 'content': 'what is this?', 'attachments': [
                {'kind': 'image', 'name': 'p.png', 'data': 'QUJD', 'mime': 'image/jpeg'},
            ]},
        ]
        result = history_for_api(messages)
        content = result[0]['content']
        assert isinstance(content, list)
        assert content[0] == {'type': 'text', 'text': 'what is this?'}
        assert content[1]['type'] == 'image_url'
        assert content[1]['image_url']['url'] == 'data:image/jpeg;base64,QUJD'

    def test_image_with_text_attachment(self):
        messages = [
            {'role': 'user', 'content': 'q', 'attachments': [
                {'kind': 'text', 'name': 'a.txt', 'data': 'A'},
                {'kind': 'image', 'name': 'p.png', 'data': 'QUJD', 'mime': 'image/png'},
            ]},
        ]
        result = history_for_api(messages)
        content = result[0]['content']
        assert isinstance(content, list)
        assert 'a.txt' in content[0]['text']
        assert content[1]['type'] == 'image_url'

    def test_empty(self):
        assert history_for_api([]) == []


class TestApplyMemory:
    def test_blank_memory_returns_system(self):
        assert apply_memory('You are Aria.', '') == 'You are Aria.'
        assert apply_memory('You are Aria.', '   ') == 'You are Aria.'

    def test_appends_memory_block(self):
        result = apply_memory('You are Aria.', 'Met Bob at the tavern.')
        assert result.startswith('You are Aria.')
        assert '[Chat memory]' in result
        assert 'Met Bob at the tavern.' in result

    def test_no_system(self):
        result = apply_memory('', 'Remember this.')
        assert result == '[Chat memory]\nRemember this.'


class TestApplyMemories:
    def test_empty_memories(self):
        assert apply_memories('sys', []) == 'sys'

    def test_appends_entries(self):
        result = apply_memories(
            'sys',
            [{'content': 'Met Bob.'}, {'content': 'Found key.'}],
        )
        assert result.startswith('sys')
        assert '[Chat memory]' in result
        assert '- Met Bob.' in result
        assert '- Found key.' in result

    def test_limit(self):
        mems = [{'content': str(i)} for i in range(30)]
        result = apply_memories('sys', mems, limit=3)
        assert '- 27' in result
        assert '- 28' in result
        assert '- 29' in result
        assert '- 0' not in result

    def test_skips_empty_content(self):
        mems = [{'content': ''}, {'content': '  '}, {'content': 'valid'}]
        result = apply_memories('sys', mems)
        assert result.count('\n- ') == 1
        assert '- valid' in result


class TestApplyAttributes:
    def test_blank_returns_system(self):
        assert apply_attributes('sys', None) == 'sys'
        assert apply_attributes('sys', []) == 'sys'
        assert apply_attributes('sys', [{'name': 'Setting', 'value': ''}]) == 'sys'

    def test_skips_nameless_entries(self):
        result = apply_attributes('sys', [{'value': 'orphan'}, {'name': 'Setting', 'value': 'x'}])
        assert result == 'sys\n\n[Persistent attributes]\nSetting: x'

    def test_appends_block(self):
        result = apply_attributes(
            'sys', [{'name': 'Setting', 'value': 'tavern'}, {'name': 'Char mood', 'value': 'smug'}],
        )
        assert result.startswith('sys')
        assert '[Persistent attributes]' in result
        assert 'Setting: tavern' in result
        assert 'Char mood: smug' in result

    def test_skips_disabled_entries(self):
        result = apply_attributes('sys', [
            {'name': 'Setting', 'value': 'x'},
            {'name': 'Char mood', 'value': 'y', 'enabled': False},
        ])
        assert result == 'sys\n\n[Persistent attributes]\nSetting: x'

    def test_disabled_only_returns_system(self):
        result = apply_attributes(
            'sys', [{'name': 'Char mood', 'value': 'y', 'enabled': False}],
        )
        assert result == 'sys'

    def test_no_system(self):
        result = apply_attributes('', [{'name': 'Char mood', 'value': 'smug'}])
        assert result == '[Persistent attributes]\nChar mood: smug'


class TestParseExampleMessages:
    def test_empty_input(self):
        from src.chat_builder import parse_example_messages
        assert parse_example_messages('', 'Bob', 'Aria') == []
        assert parse_example_messages(None, 'Bob', 'Aria') == []

    def test_start_blocks_split_roles(self):
        from src.chat_builder import parse_example_messages
        raw = (
            '<START>\n{{user}}: Hello there.\n{{char}}: Welcome, traveler.\n'
            '<START>\n{{user}}: Again?\n{{char}}: Always.'
        )
        result = parse_example_messages(raw, 'Bob', 'Aria')
        assert result == [
            {'role': 'user', 'content': 'Hello there.'},
            {'role': 'assistant', 'content': 'Welcome, traveler.'},
            {'role': 'user', 'content': 'Again?'},
            {'role': 'assistant', 'content': 'Always.'},
        ]

    def test_continuation_lines_join_previous_speaker(self):
        from src.chat_builder import parse_example_messages
        raw = '<START>\n{{char}}: *waves*\nHello!\n{{user}}: Hi.'
        result = parse_example_messages(raw, 'Bob', 'Aria')
        assert result[0] == {'role': 'assistant', 'content': '*waves*\nHello!'}
        assert result[1] == {'role': 'user', 'content': 'Hi.'}

    def test_macros_substituted(self):
        from src.chat_builder import parse_example_messages
        raw = '<START>\n{{char}}: Greetings, {{user}}!'
        result = parse_example_messages(raw, 'Bob', 'Aria')
        assert result == [
            {'role': 'assistant', 'content': 'Greetings, Bob!'},
        ]

    def test_case_insensitive_prefixes_and_whitespace(self):
        from src.chat_builder import parse_example_messages
        raw = '<START>\n  {{CHAR}} :  Hey.\n{{User}}:Yo'
        result = parse_example_messages(raw, 'Bob', 'Aria')
        assert result == [
            {'role': 'assistant', 'content': 'Hey.'},
            {'role': 'user', 'content': 'Yo'},
        ]

    def test_narration_only_block_defaults_assistant(self):
        from src.chat_builder import parse_example_messages
        raw = '<START>\n*The tavern falls silent.*'
        result = parse_example_messages(raw, 'Bob', 'Aria')
        assert result == [
            {'role': 'assistant', 'content': '*The tavern falls silent.*'},
        ]


class TestApplyPersona:
    def test_blank_persona_returns_system(self):
        from src.chat_builder import apply_persona
        assert apply_persona('You are Aria.', '') == 'You are Aria.'
        assert apply_persona('You are Aria.', '   ') == 'You are Aria.'

    def test_appends_persona_block(self):
        from src.chat_builder import apply_persona
        result = apply_persona('You are Aria.', 'A wandering knight.', 'Bob')
        assert result.startswith('You are Aria.')
        assert '[User persona]' in result
        assert 'Bob is: A wandering knight.' in result

    def test_empty_system(self):
        from src.chat_builder import apply_persona
        result = apply_persona('', 'A quiet scribe.', 'Ana')
        assert result == '[User persona]\nAna is: A quiet scribe.'
