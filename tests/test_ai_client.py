from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.ai_client import (
    AIClient,
    APIPreset,
    _parse_tags,
    _extract_json,
    trim_messages,
    vary_seed,
    with_sampling_override,
)


class TestParseTags:
    def test_json_array(self):
        text = '["fantasy", "mage", "wise"]'
        tags = _parse_tags(text)
        assert tags == ['fantasy', 'mage', 'wise']

    def test_json_with_whitespace(self):
        text = '  ["  spaced  ", "tags"]  '
        tags = _parse_tags(text)
        assert tags == ['spaced', 'tags']

    def test_quoted_strings(self):
        text = 'Here are tags: "fantasy" and "mage"'
        tags = _parse_tags(text)
        assert 'fantasy' in tags
        assert 'mage' in tags

    def test_comma_separated(self):
        text = 'fantasy, mage, wise, mentor'
        tags = _parse_tags(text)
        assert 'fantasy' in tags
        assert 'mage' in tags

    def test_empty_string(self):
        tags = _parse_tags('')
        assert tags == []

    def test_single_tag(self):
        tags = _parse_tags('["only_one"]')
        assert tags == ['only_one']

    def test_non_string_items(self):
        tags = _parse_tags('[1, 2, 3]')
        assert len(tags) == 3
        assert all(isinstance(t, str) for t in tags)


class TestExtractJson:
    def test_plain_json(self):
        text = '{"name": "Test", "description": "Hello"}'
        result = _extract_json(text)
        assert result is not None
        assert result['name'] == 'Test'

    def test_markdown_fenced(self):
        text = '```json\n{"name": "Test"}\n```'
        result = _extract_json(text)
        assert result is not None
        assert result['name'] == 'Test'

    def test_markdown_fenced_no_language(self):
        text = '```\n{"name": "Test"}\n```'
        result = _extract_json(text)
        assert result is not None
        assert result['name'] == 'Test'

    def test_json_embedded_in_text(self):
        text = 'Here is the character:\n{"name": "Test", "tags": ["a"]}\nThat is all.'
        result = _extract_json(text)
        assert result is not None
        assert result['name'] == 'Test'

    def test_invalid_json(self):
        result = _extract_json('not json at all')
        assert result is None

    def test_empty_string(self):
        result = _extract_json('')
        assert result is None

    def test_nested_json(self):
        text = '{"data": {"name": "Inner", "tags": ["a", "b"]}}'
        result = _extract_json(text)
        assert result is not None
        assert result['data']['name'] == 'Inner'

    def test_unwrap_nested_with_expected_keys(self):
        text = '{"data": {"personality": "brave", "scenario": "forest"}}'
        result = _extract_json(text, expected_keys={'personality', 'scenario'})
        assert result is not None
        assert result['personality'] == 'brave'
        assert result['scenario'] == 'forest'

    def test_unwrap_flat_when_keys_match(self):
        text = '{"personality": "brave", "scenario": "forest"}'
        result = _extract_json(text, expected_keys={'personality', 'scenario'})
        assert result is not None
        assert result['personality'] == 'brave'

    def test_no_unwrap_when_no_expected_keys_match(self):
        text = '{"data": {"name": "Inner"}}'
        result = _extract_json(text, expected_keys={'personality', 'scenario'})
        assert result is not None
        assert 'data' in result

    def test_case_insensitive_keys_normalized(self):
        text = '{"Personality": "brave", "Scenario": "forest"}'
        result = _extract_json(text, expected_keys={'personality', 'scenario'})
        assert result is not None
        assert result['personality'] == 'brave'
        assert result['scenario'] == 'forest'

    def test_case_insensitive_nested_keys_normalized(self):
        text = '{"result": {"Personality": "brave", "Scenario": "forest"}}'
        result = _extract_json(text, expected_keys={'personality', 'scenario'})
        assert result is not None
        assert result['personality'] == 'brave'
        assert result['scenario'] == 'forest'


class TestAIClientCancel:
    def test_cancel_sets_flag(self):
        """cancel() should set the cancel_requested flag."""
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        assert not client.cancel_requested
        client.cancel()
        assert client.cancel_requested

    def test_cancel_closes_session(self):
        """cancel() should close any active session so in-flight requests are interrupted."""
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        mock_session = MagicMock()
        client._session = mock_session
        client.cancel()
        mock_session.close.assert_called_once()

    def test_cancel_survives_new_request(self):
        """A cancel that lands before the request starts must not be wiped.

        cancel() is called from the UI thread and can arrive before the
        worker reaches generate(); resetting the flag at request start
        would silently lose the cancellation (up to a 120 s hang).
        """
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        client.cancel()
        # generate() will try a network call; mock the session to avoid real I/O.
        with patch.object(AIClient, '_generate_sync', return_value='ok'):
            client.generate('sys', 'user')
        assert client.cancel_requested


class TestGenerateStream:
    """Tests for the streaming generator (Phase 6B)."""

    def _make_fake_response(self, lines: list[bytes]):
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.iter_lines = MagicMock(return_value=lines)
        return resp

    def test_stream_yields_chunks(self):
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        fake_lines = [
            b'data: {"choices":[{"delta":{"content":"Hello"}}]}',
            b'data: {"choices":[{"delta":{"content":" world"}}]}',
            b'data: [DONE]',
        ]
        mock_resp = self._make_fake_response(fake_lines)
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            chunks = list(client.generate('sys', 'user', stream=True))
        assert chunks == ['Hello', ' world']

    def test_stream_empty_content_skipped(self):
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        fake_lines = [
            b'data: {"choices":[{"delta":{"content":""}}]}',
            b'data: {"choices":[{"delta":{"content":"Hi"}}]}',
            b'data: [DONE]',
        ]
        mock_resp = self._make_fake_response(fake_lines)
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            chunks = list(client.generate('sys', 'user', stream=True))
        assert chunks == ['Hi']

    def test_stream_stops_at_done(self):
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        fake_lines = [
            b'data: {"choices":[{"delta":{"content":"A"}}]}',
            b'data: [DONE]',
            b'data: {"choices":[{"delta":{"content":"B"}}]}',
        ]
        mock_resp = self._make_fake_response(fake_lines)
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            chunks = list(client.generate('sys', 'user', stream=True))
        assert chunks == ['A']

    def test_stream_skips_non_data_lines(self):
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        fake_lines = [
            b': comment',
            b'',
            b'data: {"choices":[{"delta":{"content":"X"}}]}',
            b'data: [DONE]',
        ]
        mock_resp = self._make_fake_response(fake_lines)
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            chunks = list(client.generate('sys', 'user', stream=True))
        assert chunks == ['X']

    def test_stream_raises_on_api_error(self):
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        fake_lines = [
            b'data: {"error":{"message":"rate limited"}}',
        ]
        mock_resp = self._make_fake_response(fake_lines)
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            with pytest.raises(RuntimeError, match='API stream error'):
                list(client.generate('sys', 'user', stream=True))

    def test_stream_passes_messages_payload(self):
        """generate_chat should send the system + messages to the API."""
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        fake_lines = [b'data: [DONE]']
        mock_resp = self._make_fake_response(fake_lines)
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        messages = [{'role': 'user', 'content': 'hi'}]
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(messages, 'sys prompt', stream=True))
        sent_payload = mock_session.post.call_args.kwargs['json']
        sent_messages = sent_payload['messages']
        assert sent_messages[0] == {'role': 'system', 'content': 'sys prompt'}
        assert sent_messages[1] == {'role': 'user', 'content': 'hi'}
        assert sent_payload['stream'] is True


class TestTrimMessages:
    """Tests for the context-window message trimming helper."""

    def _token_fn(self, size=1):
        return lambda text: size if text else 0

    def test_no_trim_when_within_budget(self):
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'a'},
            {'role': 'assistant', 'content': 'b'},
        ]
        result = trim_messages(messages, context_size=10, max_tokens=0, token_fn=len)
        assert result == messages

    def test_drops_oldest_messages(self):
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'old1'},
            {'role': 'user', 'content': 'old2'},
            {'role': 'user', 'content': 'recent'},
        ]
        # budget = 10; system(3) + recent(6) = 9 fits; + old2(4) = 13 > 10.
        result = trim_messages(messages, context_size=10, max_tokens=0, token_fn=len)
        assert result == [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'recent'},
        ]

    def test_keeps_system_message(self):
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'x'},
        ]
        result = trim_messages(messages, context_size=1, max_tokens=0, token_fn=len)
        assert result[0]['role'] == 'system'

    def test_keeps_last_message_even_if_oversized(self):
        messages = [
            {'role': 'system', 'content': 's'},
            {'role': 'user', 'content': 'short'},
            {'role': 'assistant', 'content': 'a very long message'},
        ]
        result = trim_messages(messages, context_size=3, max_tokens=0, token_fn=len)
        assert result[-1]['content'] == 'a very long message'

    def test_reserves_output_tokens(self):
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'a'},
            {'role': 'user', 'content': 'b'},
        ]
        # budget = 10 - 4 = 6; system(3) + b(1) = 4, + a(1) = 5 <= 6 fits both.
        result = trim_messages(messages, context_size=10, max_tokens=4, token_fn=len)
        assert len(result) == 3

    def test_no_context_returns_unchanged(self):
        messages = [{'role': 'user', 'content': 'a'}]
        assert trim_messages(messages, context_size=0, max_tokens=0, token_fn=len) is messages

    def test_empty_messages(self):
        assert trim_messages([], context_size=10, token_fn=len) == []

    def test_multimodal_list_content(self):
        """List-typed content counts text parts plus a flat image estimate."""
        from src.ai_client import IMAGE_PART_TOKEN_ESTIMATE
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'x'},
            {'role': 'user', 'content': [
                {'type': 'text', 'text': 'hello'},
                {'type': 'image_url', 'image_url': {'url': 'data:...'}},
            ]},
        ]
        # system(3) + x(1) + hello(5) + one image estimate fits in 1200.
        result = trim_messages(
            messages, context_size=3 + IMAGE_PART_TOKEN_ESTIMATE + 20,
            max_tokens=0, token_fn=len,
        )
        assert result == messages

    def test_image_cost_forces_old_text_to_be_dropped(self):
        """Images must consume budget so the context window isn't overflowed."""
        from src.ai_client import IMAGE_PART_TOKEN_ESTIMATE
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'old'},
            {'role': 'user', 'content': [
                {'type': 'text', 'text': 'hi'},
                {'type': 'image_url', 'image_url': {'url': 'x' * 100}},
            ]},
        ]
        result = trim_messages(
            messages,
            # system(3) + image message (~2 text + 1024) just barely fits;
            # the extra 'old' message no longer does.
            context_size=IMAGE_PART_TOKEN_ESTIMATE + 7,
            max_tokens=0, token_fn=len,
        )
        # The image-bearing message (~1k+ tokens) alone nearly exhausts the
        # budget, so the older text message is dropped.
        assert len(result) == 2
        assert result[-1]['role'] == 'user'


class TestGenerateChatPostHistory:
    """post_history must ride along as a final system message after trimming."""

    def _make_fake_response(self, lines: list[bytes]):
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.iter_lines = MagicMock(return_value=lines)
        return resp

    def test_post_history_appended_last(self):
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        mock_resp = self._make_fake_response([b'data: [DONE]'])
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        messages = [{'role': 'user', 'content': 'hi'}]
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                messages, 'sys', stream=True, post_history='Stay in character!',
            ))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert sent[0] == {'role': 'system', 'content': 'sys'}
        assert sent[1] == {'role': 'user', 'content': 'hi'}
        assert sent[-1] == {'role': 'system', 'content': 'Stay in character!'}

    def test_blank_post_history_not_appended(self):
        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        mock_resp = self._make_fake_response([b'data: [DONE]'])
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat([{'role': 'user', 'content': 'x'}], 's',
                                      stream=True, post_history='   '))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert [m['role'] for m in sent] == ['system', 'user']

    def test_post_history_survives_trimming(self):
        """PHI is trimmed together with the history but is never dropped.

        Regression: PHI used to be appended *after* trim_messages, so
        unbounded card-controlled text was never charged against the context
        budget and the request could overshoot by its whole length. It is now
        part of the trimmed set - and because it is the final message it is
        always retained, preserving the depth-0 injection order.
        """
        from src.token_counter import count_tokens

        preset = APIPreset(name='T', base_url='http://localhost', api_key='',
                           model='m', context_size=2048, max_tokens=512)
        client = AIClient(preset)
        mock_resp = self._make_fake_response([b'data: [DONE]'])
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        messages = [{'role': 'user', 'content': f'm{i} ' + 'x' * 400} for i in range(40)]

        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(messages, 'sys', stream=True,
                                      post_history='phi instructions'))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert sent[0]['role'] == 'system'
        assert sent[-1] == {'role': 'system', 'content': 'phi instructions'}
        # The whole payload now fits the window.
        total = sum(count_tokens(m.get('content', '')) for m in sent)
        assert total <= preset.context_size, f"{total} > {preset.context_size}"

    def test_post_history_counted_against_budget(self):
        """A post-history instruction that fills the window evicts history."""
        from src.token_counter import count_tokens

        preset = APIPreset(name='T', base_url='http://localhost', api_key='',
                           model='m', context_size=1024, max_tokens=256)
        client = AIClient(preset)
        mock_resp = self._make_fake_response([b'data: [DONE]'])
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        history = [{'role': 'user', 'content': 'filler ' * 200} for _ in range(20)]

        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(history, 'sys', stream=True,
                                      post_history='phi ' * 400))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert sent[-1]['content'].startswith('phi')
        total = sum(count_tokens(m.get('content', '')) for m in sent)
        assert total <= preset.context_size


class TestSplitForContext:
    def test_no_drop_when_fits(self):
        from src.ai_client import split_for_context
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'a'},
            {'role': 'user', 'content': 'b'},
        ]
        kept, dropped = split_for_context(messages, 100, 0, token_fn=len)
        assert kept == messages
        assert dropped == []

    def test_dropped_are_front_messages_in_order(self):
        from src.ai_client import split_for_context
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'old1'},
            {'role': 'user', 'content': 'old2'},
            {'role': 'user', 'content': 'recent'},
        ]
        kept, dropped = split_for_context(messages, 10, 0, token_fn=len)
        assert dropped == [
            {'role': 'user', 'content': 'old1'},
            {'role': 'user', 'content': 'old2'},
        ]
        assert kept == [{'role': 'system', 'content': 'sys'},
                        {'role': 'user', 'content': 'recent'}]

    def test_kept_plus_dropped_covers_everything(self):
        from src.ai_client import split_for_context
        messages = [
            {'role': 'user', 'content': c}
            for c in ('a', 'b', 'c', 'd', 'e')
        ]
        kept, dropped = split_for_context(messages, 6, 0, token_fn=len)
        combined = dropped + kept[0:]
        assert sorted(m['content'] for m in combined) == ['a', 'b', 'c', 'd', 'e']

    def test_matches_trim_messages(self):
        from src.ai_client import split_for_context, trim_messages
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'one'},
            {'role': 'assistant', 'content': 'two'},
            {'role': 'user', 'content': 'three'},
        ]
        kept, _ = split_for_context(messages, 12, 0, token_fn=len)
        assert kept == trim_messages(messages, 12, 0, token_fn=len)


class TestVarySeed:
    def test_random_seed_untouched(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m', seed=-1)
        assert vary_seed(preset, 3).seed == -1

    def test_zero_bump_returns_same_values(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m', seed=42)
        assert vary_seed(preset, 0).seed == 42

    def test_fixed_seed_advances(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m', seed=42)
        varied = vary_seed(preset, 5)
        assert varied.seed == 47
        # Original untouched (pure function).
        assert preset.seed == 42


class TestWithSamplingOverride:
    def test_none_keeps_preset(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m',
                           temperature=1.2, min_p=0.05)
        result = with_sampling_override(preset)
        assert result.temperature == 1.2
        assert result.min_p == 0.05

    def test_overrides_applied(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m',
                           temperature=1.0, min_p=0.0)
        result = with_sampling_override(preset, temperature=0.3, min_p=0.1)
        assert result.temperature == 0.3
        assert result.min_p == 0.1
        assert preset.temperature == 1.0  # original untouched

    def test_clamping(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m')
        result = with_sampling_override(preset, temperature=-5.0, min_p=7.0)
        assert result.temperature == 0.0
        assert result.min_p == 1.0

    def test_same_values_return_original(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m',
                           temperature=1.0, min_p=0.05)
        assert with_sampling_override(preset, temperature=1.0) is preset

    def test_model_and_context_overrides(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m',
                           context_size=8192)
        result = with_sampling_override(preset, model='other', context_size=4096)
        assert result.model == 'other'
        assert result.context_size == 4096
        assert preset.model == 'm'  # original untouched
        assert preset.context_size == 8192

    def test_none_model_and_context_keep_preset(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m',
                           context_size=8192)
        result = with_sampling_override(preset, model=None, context_size=None)
        assert result.model == 'm'
        assert result.context_size == 8192

    def test_same_model_and_context_return_original(self):
        preset = APIPreset(name='T', base_url='u', api_key='', model='m',
                           context_size=8192)
        assert with_sampling_override(preset, model='m', context_size=8192) is preset


class TestSamplingPayload:
    def _payload(self, provider='T', **kwargs):
        preset = APIPreset(name=provider, base_url='u', api_key='', model='m', **kwargs)
        client = AIClient(preset)
        return client._build_payload([{'role': 'user', 'content': 'x'}], stream=False)

    def test_neutral_values_are_omitted(self):
        payload = self._payload()
        for key in (
            'top_p', 'top_k', 'min_p', 'frequency_penalty',
            'presence_penalty', 'seed', 'stop', 'repeat_penalty',
            'mirostat', 'mirostat_tau', 'mirostat_eta',
            'dry_multiplier', 'dry_base', 'dry_allowed_length',
            'dry_penalty_range', 'xtc_threshold', 'xtc_probability',
            'typical_p', 'dynatemp_range', 'dynatemp_exponent',
            'smoothing_factor', 'min_tokens_to_keep',
        ):
            assert key not in payload

    def test_the_optional_samplers_are_sent_when_non_neutral(self):
        payload = self._payload(
            top_p=0.9, top_k=40, min_p=0.05,
            frequency_penalty=0.2, presence_penalty=0.3,
            seed=1234, stop=['<|im_end|>'], repeat_penalty=1.15,
        )
        assert payload['top_p'] == 0.9
        assert payload['top_k'] == 40
        assert payload['min_p'] == 0.05
        assert payload['frequency_penalty'] == 0.2
        assert payload['presence_penalty'] == 0.3
        assert payload['seed'] == 1234
        assert payload['stop'] == ['<|im_end|>']
        assert payload['repeat_penalty'] == 1.15

    def test_the_advanced_samplers_are_sent_when_non_neutral(self):
        payload = self._payload(
            mirostat=2, mirostat_tau=4.0, mirostat_eta=0.2,
            dry_multiplier=0.8, dry_base=2.0, dry_allowed_length=4,
            dry_penalty_range=512,
            xtc_probability=0.5, xtc_threshold=0.15,
            typical_p=0.9, dynatemp_range=1.5, dynatemp_exponent=2.0,
            smoothing_factor=0.3, min_tokens_to_keep=2,
        )
        assert payload['mirostat'] == 2
        assert payload['mirostat_tau'] == 4.0
        assert payload['mirostat_eta'] == 0.2
        assert payload['dry_multiplier'] == 0.8
        assert payload['dry_base'] == 2.0
        assert payload['dry_allowed_length'] == 4
        assert payload['dry_penalty_range'] == 512
        assert payload['xtc_probability'] == 0.5
        assert payload['xtc_threshold'] == 0.15
        assert payload['typical_p'] == 0.9
        assert payload['dynatemp_range'] == 1.5
        assert payload['dynatemp_exponent'] == 2.0
        assert payload['smoothing_factor'] == 0.3
        assert payload['min_tokens_to_keep'] == 2

    def test_preset_from_saved_round_trips_the_optional_samplers(self):
        from src.ai_client import preset_from_saved

        preset = preset_from_saved({
            'preset_name': 'Custom',
            'top_k': 40,
            'min_p': 0.08,
            'repeat_penalty': 1.2,
            'mirostat': 1,
            'mirostat_tau': 3.5,
            'dry_multiplier': 0.5,
            'xtc_probability': 0.25,
            'typical_p': 0.8,
            'dynatemp_range': 0.5,
            'smoothing_factor': 0.1,
            'min_tokens_to_keep': 3,
        })
        assert preset.top_k == 40
        assert preset.min_p == 0.08
        assert preset.repeat_penalty == 1.2
        assert preset.mirostat == 1
        assert preset.mirostat_tau == 3.5
        assert preset.dry_multiplier == 0.5
        assert preset.xtc_probability == 0.25
        assert preset.typical_p == 0.8
        assert preset.dynatemp_range == 0.5
        assert preset.smoothing_factor == 0.1
        assert preset.min_tokens_to_keep == 3

    def test_a_saved_config_without_a_setting_uses_the_default(self):
        from src.ai_client import preset_from_saved

        preset = preset_from_saved({'preset_name': 'Custom'})
        assert preset.name == 'Custom'
        assert preset.temperature == 1.0
        assert preset.mirostat == 0


class TestAdvancedSamplerNames:
    """The llama.cpp family spells the advanced samplers its own way."""

    def _payload(self, provider, **kwargs):
        preset = APIPreset(name=provider, base_url='u', api_key='', model='m',
                            **kwargs)
        client = AIClient(preset)
        return client._build_payload([{'role': 'user', 'content': 'x'}], stream=False)

    def test_llama_cpp_uses_its_own_names(self):
        payload = self._payload(
            'llama.cpp', dry_multiplier=0.8, dry_penalty_range=512,
            min_tokens_to_keep=2,
        )
        assert payload['dry_penalty_last_n'] == 512
        assert payload['min_keep'] == 2
        assert 'dry_penalty_range' not in payload
        assert 'min_tokens_to_keep' not in payload

    def test_koboldcpp_uses_its_own_names(self):
        payload = self._payload(
            'KoboldCpp', mirostat=2, typical_p=0.9,
            dry_multiplier=0.8, dry_penalty_range=512,
        )
        assert payload['mirostat_mode'] == 2
        assert payload['typical'] == 0.9
        assert payload['dry_penalty_last_n'] == 512
        assert 'mirostat' not in payload
        assert 'typical_p' not in payload

    def test_textgen_uses_its_own_names(self):
        payload = self._payload(
            'text-generation-webui', mirostat=2, repeat_penalty=1.15,
        )
        assert payload['mirostat_mode'] == 2
        assert payload['repetition_penalty'] == 1.15
        assert 'mirostat' not in payload
        assert 'repeat_penalty' not in payload

    def test_the_dry_look_back_maps_onto_the_llama_cpp_window(self):
        """0 means "the whole context", which llama.cpp counts in tokens."""
        payload = self._payload('llama.cpp', dry_multiplier=0.8, dry_penalty_range=0)
        assert payload['dry_penalty_last_n'] == 320

    def test_a_provider_without_the_samplers_gets_none_of_them(self):
        payload = self._payload(
            'OpenAI', mirostat=2, dry_multiplier=0.8, xtc_probability=0.5,
            typical_p=0.9, dynatemp_range=1.0, smoothing_factor=0.3,
            min_tokens_to_keep=2,
        )
        for key in (
            'mirostat', 'mirostat_tau', 'mirostat_eta', 'dry_multiplier',
            'dry_base', 'dry_allowed_length', 'dry_penalty_range',
            'xtc_probability', 'xtc_threshold', 'typical_p', 'dynatemp_range',
            'dynatemp_exponent', 'smoothing_factor', 'min_tokens_to_keep',
        ):
            assert key not in payload
