from __future__ import annotations

import json

from src.st_chat_io import export_st_chat, import_st_chat


def _messages() -> list[dict]:
    return [
        {'role': 'assistant', 'content': 'Hello!', 'ts': '2026-10-09T10:00:00'},
        {'role': 'user', 'content': 'Hi there.', 'ts': '2026-10-09T10:01:00'},
        {'role': 'assistant', 'content': 'Welcome.', 'ts': '2026-10-09T10:02:00'},
    ]


class TestExportStChat:
    def test_header_first_line(self):
        text = export_st_chat(_messages(), 'Bob', 'Aria', chat_name='chat1')
        header = json.loads(text.splitlines()[0])
        assert header['user_name'] == 'Bob'
        assert header['character_name'] == 'Aria'
        assert header['chat'] == 'chat1'

    def test_message_lines(self):
        text = export_st_chat(_messages(), 'Bob', 'Aria')
        lines = [json.loads(line) for line in text.splitlines()[1:]]
        assert [m['mes'] for m in lines] == ['Hello!', 'Hi there.', 'Welcome.']
        assert [m['is_user'] for m in lines] == [False, True, False]
        assert [m['name'] for m in lines] == ['Aria', 'Bob', 'Aria']
        assert all(m['is_system'] is False for m in lines)

    def test_swipes_exported(self):
        messages = [{
            'role': 'assistant', 'content': 'try 2',
            'variants': ['try 1', 'try 2'], 'variant_pos': 1,
        }]
        entry = json.loads(export_st_chat(messages).splitlines()[1])
        assert entry['swipes'] == ['try 1', 'try 2']
        assert entry['swipe_id'] == 1

    def test_round_trip(self):
        original = _messages()
        restored = import_st_chat(export_st_chat(original, 'Bob', 'Aria'))
        assert [m['role'] for m in restored] == ['assistant', 'user', 'assistant']
        assert [m['content'] for m in restored] == ['Hello!', 'Hi there.', 'Welcome.']

    def test_swipe_round_trip(self):
        messages = [{
            'role': 'assistant', 'content': 'try 2',
            'variants': ['try 1', 'try 2'], 'variant_pos': 0,
        }]
        restored = import_st_chat(export_st_chat(messages))
        assert restored[0]['variants'] == ['try 1', 'try 2']
        assert restored[0]['variant_pos'] == 0


class TestImportStChat:
    def test_header_skipped(self):
        text = (
            '{"user_name": "Bob", "character_name": "Aria", "create_date": "x", "mes": ""}\n'
            '{"is_user": true, "name": "Bob", "send_date": "2026-10-09 @10h00m 00s 000ms", "mes": "hi"}\n'
        )
        messages = import_st_chat(text)
        assert len(messages) == 1
        assert messages[0]['role'] == 'user'
        assert messages[0]['content'] == 'hi'

    def test_system_lines_skipped(self):
        text = '{"is_user": false, "is_system": true, "mes": "note"}\n'
        assert import_st_chat(text) == []

    def test_malformed_lines_skipped(self):
        text = 'not json\n{"is_user": true, "mes": "ok"}\n{"broken": \n'
        messages = import_st_chat(text)
        assert [m['content'] for m in messages] == ['ok']

    def test_send_date_parsed(self):
        text = '{"is_user": true, "mes": "x", "send_date": "2026-10-09 @10h05m 06s 000ms"}\n'
        messages = import_st_chat(text)
        assert messages[0]['ts'].startswith('2026-10-09T10:05:06')

    def test_empty(self):
        assert import_st_chat('') == []
