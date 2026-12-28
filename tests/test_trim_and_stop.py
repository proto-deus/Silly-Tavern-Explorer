from __future__ import annotations

from unittest.mock import MagicMock, patch

from src.ai_client import (
    AIClient,
    APIPreset,
    _parse_stop_sequences,
    preset_from_saved,
    split_for_context,
    trim_messages,
)


class TestTrimNormalization:
    def test_orphan_assistant_at_front_dropped(self):
        """An assistant reply whose user turn was evicted leaves with it."""
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'old question!'},
            {'role': 'assistant', 'content': 'old answer'},
            {'role': 'user', 'content': 'recent'},
        ]
        kept, dropped = split_for_context(messages, 30, 0, token_fn=len)
        # 'old question!' does not fit with the rest; its reply must not
        # survive as an orphan at the front of the kept history.
        assert [m['content'] for m in dropped] == ['old question!', 'old answer']
        assert [m['content'] for m in kept] == ['sys', 'recent']

    def test_greeting_kept_when_nothing_dropped(self):
        messages = [
            {'role': 'assistant', 'content': 'hello'},
            {'role': 'user', 'content': 'hi'},
        ]
        kept, dropped = split_for_context(messages, 100, 0, token_fn=len)
        assert kept == messages
        assert dropped == []

    def test_newest_message_always_survives(self):
        messages = [
            {'role': 'assistant', 'content': 'a' * 50},
            {'role': 'assistant', 'content': 'b' * 50},
        ]
        kept, dropped = split_for_context(messages, 5, 0, token_fn=len)
        assert kept == [messages[-1]]

    def test_dropped_plus_kept_still_covers_all(self):
        messages = [
            {'role': 'user', 'content': 'q1'},
            {'role': 'assistant', 'content': 'a1'},
            {'role': 'user', 'content': 'q2'},
            {'role': 'assistant', 'content': 'a2'},
            {'role': 'user', 'content': 'q3'},
        ]
        kept, dropped = split_for_context(messages, 8, 0, token_fn=len)
        assert dropped
        contents = sorted(m['content'] for m in dropped + kept)
        assert contents == ['a1', 'a2', 'q1', 'q2', 'q3']

    def test_split_matches_trim(self):
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'one'},
            {'role': 'assistant', 'content': 'two'},
            {'role': 'user', 'content': 'three'},
        ]
        kept, _ = split_for_context(messages, 12, 0, token_fn=len)
        assert kept == trim_messages(messages, 12, 0, token_fn=len)


class TestTrimReserve:
    def test_reserve_shrinks_budget(self):
        messages = [
            {'role': 'user', 'content': 'aaaa'},
            {'role': 'user', 'content': 'bbbb'},
            {'role': 'user', 'content': 'cccc'},
        ]
        kept, dropped = split_for_context(messages, 10, 0, token_fn=len, reserve=6)
        assert len(kept) < 3
        assert dropped

    def test_zero_reserve_unchanged(self):
        messages = [{'role': 'user', 'content': 'abc'}]
        kept, _ = split_for_context(messages, 100, 0, token_fn=len, reserve=0)
        assert kept == messages


class TestStopSequences:
    def test_parse_list(self):
        assert _parse_stop_sequences(['a', 'b']) == ['a', 'b']

    def test_parse_string(self):
        assert _parse_stop_sequences('a, b;c\nd') == ['a', 'b', 'c', 'd']

    def test_deduplicates_and_strips(self):
        assert _parse_stop_sequences(' a , a ,b ') == ['a', 'b']

    def test_empty(self):
        assert _parse_stop_sequences('') == []
        assert _parse_stop_sequences(None) == []

    def test_preset_from_saved_parses_stop(self):
        preset = preset_from_saved({'preset_name': 'Custom', 'stop': 'END, STOP'})
        assert preset.stop == ['END', 'STOP']

    def test_payload_includes_stop_when_set(self):
        preset = APIPreset(
            name='T', base_url='http://localhost', api_key='', model='m',
            stop=['<|end|>'],
        )
        client = AIClient(preset)
        payload = client._build_payload([{'role': 'user', 'content': 'x'}], stream=False)
        assert payload['stop'] == ['<|end|>']

    def test_payload_omits_stop_when_empty(self):
        preset = APIPreset(name='T', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        payload = client._build_payload([{'role': 'user', 'content': 'x'}], stream=False)
        assert 'stop' not in payload

    def test_stop_sent_on_the_wire(self):
        preset = APIPreset(
            name='T', base_url='http://localhost', api_key='', model='m',
            stop=['###'],
        )
        client = AIClient(preset)
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.iter_lines = MagicMock(return_value=[b'data: [DONE]'])
        mock_session = MagicMock()
        mock_session.post.return_value = resp
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat([{'role': 'user', 'content': 'x'}], 's', stream=True))
        assert mock_session.post.call_args.kwargs['json']['stop'] == ['###']
