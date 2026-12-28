"""Role normalisation for strict chat templates (Llama 3.x / Gemma).

These templates reject any request that is not: one optional system message,
then strictly user/assistant alternating starting with user.  The send path
legitimately produces other shapes (trailing post-history/jailbreak blocks,
system injections at depth, the greeting as a leading assistant turn,
consecutive same-role turns) - ``normalize_chat_roles`` repairs the wire
payload, ``AIClient`` applies it up front (strict mode) or on the fly after
the server rejects the layout (auto-retry).
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import requests

from src.ai_client import AIClient, APIPreset, is_chat_template_error, preset_from_saved
from src.chat_builder import CONVERSATION_START_HEADER, normalize_chat_roles


class TestNormalizeChatRoles:
    def test_empty(self):
        assert normalize_chat_roles([]) == []

    def test_legal_history_unchanged(self):
        msgs = [
            {'role': 'system', 'content': 'S'},
            {'role': 'user', 'content': 'a'},
            {'role': 'assistant', 'content': 'b'},
        ]
        assert normalize_chat_roles(msgs) == msgs

    def test_trailing_system_merges_into_last_user(self):
        """Post-history/jailbreak ride as an invisible user injection."""
        msgs = [
            {'role': 'system', 'content': 'S'},
            {'role': 'user', 'content': 'hi'},
            {'role': 'assistant', 'content': 'hello'},
            {'role': 'user', 'content': 'new'},
            {'role': 'system', 'content': 'PHI'},
        ]
        out = normalize_chat_roles(msgs)
        assert [m['role'] for m in out] == ['system', 'user', 'assistant', 'user']
        assert out[-1]['content'] == 'new\n\nPHI'

    def test_trailing_system_after_assistant_stays_its_own_turn(self):
        msgs = [
            {'role': 'user', 'content': 'hi'},
            {'role': 'assistant', 'content': 'hello'},
            {'role': 'system', 'content': 'JB'},
        ]
        out = normalize_chat_roles(msgs)
        assert [m['role'] for m in out] == ['user', 'assistant', 'user']
        assert out[-1]['content'] == 'JB'

    def test_mid_history_system_merges_into_user_turn(self):
        msgs = [
            {'role': 'system', 'content': 'S'},
            {'role': 'user', 'content': 'a'},
            {'role': 'system', 'content': 'AN'},
            {'role': 'assistant', 'content': 'b'},
        ]
        out = normalize_chat_roles(msgs)
        assert [m['role'] for m in out] == ['system', 'user', 'assistant']
        assert out[1]['content'] == 'a\n\nAN'

    def test_system_between_assistant_turns_becomes_own_user_turn(self):
        msgs = [
            {'role': 'assistant', 'content': 'one'},
            {'role': 'system', 'content': 'AN'},
            {'role': 'assistant', 'content': 'two'},
        ]
        out = normalize_chat_roles(msgs)
        assert [m['role'] for m in out] == ['system', 'user', 'assistant']
        assert out[0]['content'] == f'{CONVERSATION_START_HEADER}\none'
        assert out[1]['content'] == 'AN'
        assert out[2]['content'] == 'two'

    def test_greeting_folds_into_system(self):
        msgs = [
            {'role': 'system', 'content': 'S'},
            {'role': 'assistant', 'content': 'Greetings!'},
            {'role': 'user', 'content': 'hi'},
        ]
        out = normalize_chat_roles(msgs)
        assert [m['role'] for m in out] == ['system', 'user']
        assert out[0]['content'] == f'S\n\n{CONVERSATION_START_HEADER}\nGreetings!'
        assert out[1]['content'] == 'hi'

    def test_greeting_without_system_creates_one(self):
        msgs = [
            {'role': 'assistant', 'content': 'Greetings!'},
            {'role': 'user', 'content': 'hi'},
        ]
        out = normalize_chat_roles(msgs)
        assert [m['role'] for m in out] == ['system', 'user']
        assert out[0]['content'] == f'{CONVERSATION_START_HEADER}\nGreetings!'

    def test_greeting_only_becomes_system_only(self):
        out = normalize_chat_roles([{'role': 'assistant', 'content': 'Greetings!'}])
        assert out == [
            {'role': 'system', 'content': f'{CONVERSATION_START_HEADER}\nGreetings!'},
        ]

    def test_consecutive_user_turns_merge(self):
        """Impersonate, then Send: two user turns in a row."""
        out = normalize_chat_roles([
            {'role': 'user', 'content': 'a'},
            {'role': 'user', 'content': 'b'},
        ])
        assert out == [{'role': 'user', 'content': 'a\n\nb'}]

    def test_consecutive_assistant_turns_merge(self):
        out = normalize_chat_roles([
            {'role': 'user', 'content': 'q'},
            {'role': 'assistant', 'content': 'a'},
            {'role': 'assistant', 'content': 'b'},
        ])
        assert [m['role'] for m in out] == ['user', 'assistant']
        assert out[1]['content'] == 'a\n\nb'

    def test_double_system(self):
        out = normalize_chat_roles([
            {'role': 'system', 'content': 'S'},
            {'role': 'system', 'content': 'JB'},
        ])
        assert [m['role'] for m in out] == ['system', 'user']
        assert out[1]['content'] == 'JB'

    def test_multimodal_contents_concatenate(self):
        out = normalize_chat_roles([
            {'role': 'user', 'content': [
                {'type': 'text', 'text': 'see'},
                {'type': 'image_url', 'image_url': {'url': 'x'}},
            ]},
            {'role': 'user', 'content': 'and this'},
        ])
        assert len(out) == 1
        assert out[0]['content'] == [
            {'type': 'text', 'text': 'see'},
            {'type': 'image_url', 'image_url': {'url': 'x'}},
            {'type': 'text', 'text': 'and this'},
        ]

    def test_mixed_merge_keeps_part_list(self):
        out = normalize_chat_roles([
            {'role': 'user', 'content': 'plain'},
            {'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'x'}}]},
        ])
        assert out[0]['content'] == [
            {'type': 'text', 'text': 'plain'},
            {'type': 'image_url', 'image_url': {'url': 'x'}},
        ]

    def test_greeting_images_become_user_turn(self):
        msgs = [
            {'role': 'system', 'content': 'S'},
            {'role': 'assistant', 'content': [
                {'type': 'text', 'text': 'Look!'},
                {'type': 'image_url', 'image_url': {'url': 'x'}},
            ]},
            {'role': 'user', 'content': 'hi'},
        ]
        out = normalize_chat_roles(msgs)
        assert [m['role'] for m in out] == ['system', 'user']
        assert out[0]['content'] == f'S\n\n{CONVERSATION_START_HEADER}\nLook!'
        assert out[1]['content'] == [
            {'type': 'image_url', 'image_url': {'url': 'x'}},
            {'type': 'text', 'text': 'hi'},
        ]

    def test_result_is_strictly_alternating(self):
        """Whatever goes in, the roles after the system message alternate."""
        msgs = [
            {'role': 'assistant', 'content': 'greet'},
            {'role': 'system', 'content': 'PHI'},
            {'role': 'user', 'content': 'a'},
            {'role': 'user', 'content': 'b'},
            {'role': 'system', 'content': 'AN'},
            {'role': 'assistant', 'content': 'r'},
        ]
        out = normalize_chat_roles(msgs)
        roles = [m['role'] for m in out]
        assert roles[0] == 'system'
        rest = roles[1:]
        assert all(
            role == ('user' if i % 2 == 0 else 'assistant')
            for i, role in enumerate(rest)
        )

    def test_idempotent(self):
        msgs = [
            {'role': 'system', 'content': 'S'},
            {'role': 'assistant', 'content': 'greet'},
            {'role': 'user', 'content': 'a'},
            {'role': 'system', 'content': 'PHI'},
            {'role': 'user', 'content': 'b'},
            {'role': 'user', 'content': 'c'},
        ]
        once = normalize_chat_roles(msgs)
        assert normalize_chat_roles(once) == once

    def test_input_not_mutated(self):
        msgs = [{'role': 'system', 'content': 'S'}, {'role': 'user', 'content': 'a'}]
        normalize_chat_roles(msgs)
        assert msgs == [{'role': 'system', 'content': 'S'}, {'role': 'user', 'content': 'a'}]


class TestIsChatTemplateError:
    def test_matches_llama_alternation_error(self):
        msg = (
            'API stream error: Engine protocol predict request returned 400: '
            '{"error":{"code":400,"message":"Unable to generate parser for this '
            'template. ... After the optional system message, conversation roles '
            'must alternate user/assistant/user/assistant/…"}}'
        )
        assert is_chat_template_error(msg)

    def test_matches_jinja_exception(self):
        assert is_chat_template_error('Error: Jinja Exception: ...')

    def test_plain_errors_do_not_match(self):
        assert not is_chat_template_error('401 Client Error: Unauthorized')
        assert not is_chat_template_error('model not found')
        assert not is_chat_template_error(RuntimeError('Generation cancelled'))


def _sse_response(*lines: bytes) -> MagicMock:
    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.iter_lines = MagicMock(return_value=list(lines))
    return resp


def _done_response() -> MagicMock:
    return _sse_response(b'data: [DONE]')


def _template_error_response() -> MagicMock:
    return _sse_response(
        b'data: {"error": {"message": "After the optional system message, '
        b'conversation roles must alternate user/assistant/user/assistant"}}',
    )


def _template_http_error() -> requests.HTTPError:
    resp = MagicMock()
    resp.status_code = 400
    resp.text = json.dumps({
        'error': {
            'code': 400,
            'message': 'After the optional system message, conversation roles '
                       'must alternate user/assistant/user/assistant/…',
            'type': 'invalid_request_error',
        },
    })
    err = requests.HTTPError('400 Client Error')
    err.response = resp
    return err


def _plain_http_error() -> requests.HTTPError:
    resp = MagicMock()
    resp.status_code = 400
    resp.text = json.dumps({'error': {'message': 'model not found'}})
    err = requests.HTTPError('400 Client Error')
    err.response = resp
    return err


class TestGenerateChatStrictMode:
    """The per-provider ``strict_chat_template`` flag normalises up front."""

    def _client(self, **kwargs) -> AIClient:
        preset = APIPreset(
            name='T', base_url='http://localhost', api_key='', model='m', **kwargs,
        )
        return AIClient(preset)

    def test_trailing_blocks_merge_into_last_user(self):
        client = self._client(strict_chat_template=True)
        mock_session = MagicMock()
        mock_session.post.return_value = _done_response()
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                [{'role': 'user', 'content': 'hi'}], 'sys', stream=True,
                post_history='PHI', jailbreak='JB',
            ))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert [m['role'] for m in sent] == ['system', 'user']
        assert sent[1]['content'] == 'hi\n\nPHI\n\nJB'

    def test_greeting_folded_into_system(self):
        client = self._client(strict_chat_template=True)
        mock_session = MagicMock()
        mock_session.post.return_value = _done_response()
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                [
                    {'role': 'assistant', 'content': 'Hello!'},
                    {'role': 'user', 'content': 'hi'},
                ],
                'sys', stream=True,
            ))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert [m['role'] for m in sent] == ['system', 'user']
        assert sent[0]['content'] == f'sys\n\n{CONVERSATION_START_HEADER}\nHello!'
        assert sent[1]['content'] == 'hi'

    def test_no_auto_retry_when_strict(self):
        """Already-normalised payloads are not rebuilt on rejection."""
        client = self._client(strict_chat_template=True)
        mock_session = MagicMock()
        mock_session.post.return_value = _template_error_response()
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            try:
                list(client.generate_chat(
                    [{'role': 'user', 'content': 'hi'}], 'sys', stream=True,
                ))
            except RuntimeError as exc:
                assert 'must alternate' in str(exc)
            else:
                raise AssertionError('expected RuntimeError')
        assert mock_session.post.call_count == 1

    def test_sync_path_normalises(self):
        client = self._client(strict_chat_template=True)
        mock_session = MagicMock()
        mock_session.post.return_value = _sse_response(
            b'data: {"choices":[{"delta":{"content":"ok"}}]}',
            b'data: [DONE]',
        )
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            out = client.generate_chat(
                [
                    {'role': 'assistant', 'content': 'Hello!'},
                    {'role': 'user', 'content': 'hi'},
                ],
                'sys', stream=False,
            )
        assert out == 'ok'
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert [m['role'] for m in sent] == ['system', 'user']


class TestTemplateErrorAutoRetry:
    """Without strict mode, a template rejection triggers one normalised resend."""

    def _client(self) -> AIClient:
        return AIClient(APIPreset(
            name='T', base_url='http://localhost', api_key='', model='m',
        ))

    def _history(self) -> list[dict]:
        return [
            {'role': 'assistant', 'content': 'greet'},
            {'role': 'user', 'content': 'hi'},
        ]

    def test_resend_normalized_after_sse_error(self):
        client = self._client()
        mock_session = MagicMock()
        mock_session.post.side_effect = [_template_error_response(), _sse_response(
            b'data: {"choices":[{"delta":{"content":"ok"}}]}',
            b'data: [DONE]',
        )]
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            out = ''.join(client.generate_chat(
                self._history(), 'sys', stream=True, post_history='PHI',
            ))
        assert out == 'ok'
        assert mock_session.post.call_count == 2
        first = mock_session.post.call_args_list[0].kwargs['json']['messages']
        second = mock_session.post.call_args_list[1].kwargs['json']['messages']
        # First attempt: the layout the strict template rejects.
        assert [m['role'] for m in first] == ['system', 'assistant', 'user', 'system']
        # Resend: greeting folded into the system, PHI glued onto the user turn.
        assert [m['role'] for m in second] == ['system', 'user']
        assert second[0]['content'] == f'sys\n\n{CONVERSATION_START_HEADER}\ngreet'
        assert second[1]['content'] == 'hi\n\nPHI'

    def test_resend_normalized_after_http_400(self):
        client = self._client()
        mock_session = MagicMock()
        mock_session.post.side_effect = [_template_http_error(), _done_response()]
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                self._history(), 'sys', stream=True, post_history='PHI',
            ))
        assert mock_session.post.call_count == 2
        second = mock_session.post.call_args_list[1].kwargs['json']['messages']
        assert [m['role'] for m in second] == ['system', 'user']

    def test_template_retry_happens_at_most_once(self):
        client = self._client()
        mock_session = MagicMock()
        mock_session.post.return_value = _template_error_response()
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            try:
                list(client.generate_chat(
                    self._history(), 'sys', stream=True, post_history='PHI',
                ))
            except RuntimeError as exc:
                assert 'must alternate' in str(exc)
            else:
                raise AssertionError('expected RuntimeError')
        assert mock_session.post.call_count == 2

    def test_non_template_error_not_retried(self):
        client = self._client()
        mock_session = MagicMock()
        mock_session.post.side_effect = _plain_http_error()
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            try:
                list(client.generate_chat(self._history(), 'sys', stream=True))
            except requests.HTTPError as exc:
                assert 'model not found' in str(exc)
            else:
                raise AssertionError('expected HTTPError')
        assert mock_session.post.call_count == 1

    def test_no_resend_after_output_started(self):
        client = self._client()
        mock_session = MagicMock()
        mock_session.post.return_value = _sse_response(
            b'data: {"choices":[{"delta":{"content":"partial"}}]}',
            b'data: {"error": {"message": "roles must alternate user/assistant"}}',
        )
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            try:
                list(client.generate_chat(self._history(), 'sys', stream=True))
            except RuntimeError as exc:
                assert 'must alternate' in str(exc)
            else:
                raise AssertionError('expected RuntimeError')
        assert mock_session.post.call_count == 1


class TestStrictFlagPersistence:
    def test_flag_read_from_saved_settings(self):
        preset = preset_from_saved({'preset_name': 'X', 'strict_chat_template': True})
        assert preset.strict_chat_template is True

    def test_flag_defaults_off(self):
        preset = preset_from_saved({'preset_name': 'X'})
        assert preset.strict_chat_template is False

    def test_qsettings_string_false_is_false(self):
        preset = preset_from_saved({'preset_name': 'X', 'strict_chat_template': 'false'})
        assert preset.strict_chat_template is False

    def test_provider_round_trip(self):
        from tests.test_settings_manager import _FakeSettings

        from src.settings_manager import load_provider_settings, save_provider_settings
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_settings('RoundTrip', {'strict_chat_template': True})
            config = load_provider_settings('RoundTrip')
        assert config['strict_chat_template'] is True

    def test_provider_round_trip_false_string(self):
        """QSettings on Windows stores booleans as "true"/"false" strings."""
        from tests.test_settings_manager import _FakeSettings

        from src.settings_manager import load_provider_settings
        fake = _FakeSettings({'api/providers/RoundTrip/strict_chat_template': 'false'})
        with patch('src.settings_manager._get_settings', return_value=fake):
            config = load_provider_settings('RoundTrip')
        assert config['strict_chat_template'] is False