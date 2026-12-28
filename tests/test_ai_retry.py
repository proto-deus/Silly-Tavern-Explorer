from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
import requests

from src.ai_client import AIClient, APIPreset, _backoff_delay


def _make_preset(**overrides) -> APIPreset:
    defaults = dict(
        name='Test', base_url='http://localhost', api_key='', model='m',
    )
    defaults.update(overrides)
    return APIPreset(**defaults)


def _sse_response(lines: list[bytes]) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.raise_for_status = MagicMock()
    resp.iter_lines = MagicMock(return_value=lines)
    return resp


def _client_with_responses(client: AIClient, responses: list):
    """Patch requests.Session so successive .post calls return *responses*.

    Entries may be MagicMock responses or Exception instances to raise.
    """
    posts = []

    def post(*args, **kwargs):
        result = responses[len(posts)]
        posts.append(result)
        if isinstance(result, Exception):
            raise result
        return result

    session = MagicMock()
    session.post.side_effect = post
    session.close = MagicMock()
    return session, posts


DATA = [b'data: {"choices":[{"delta":{"content":"Hello"}}]}', b'data: [DONE]']


class FakeClock:
    """Advances on sleep so cancellable backoff terminates under test."""

    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class TestBackoffDelay:
    def test_exponential_sequence(self):
        assert _backoff_delay(0) == 1.0
        assert _backoff_delay(1) == 2.0
        assert _backoff_delay(2) == 4.0

    def test_capped_at_eight(self):
        assert _backoff_delay(10) == 8.0

    def test_negative_attempt_clamped(self):
        assert _backoff_delay(-3) == 1.0


class TestSyncRetry:
    def test_retries_on_connection_error_then_succeeds(self):
        client = AIClient(_make_preset(retry_attempts=2))
        err = requests.ConnectionError('boom')
        good = _sse_response(DATA)
        session, posts = _client_with_responses(client, [err, err, good])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            result = client.generate('sys', 'user')
        assert result == 'Hello'
        assert len(posts) == 3
        # Total backoff equals 1s + 2s; sleeps come in short cancel-aware slices.
        assert abs(sum(clock.sleeps) - 3.0) < 1e-9
        assert max(clock.sleeps) <= 0.1 + 1e-9

    def test_exhausted_retries_raise_runtime_error(self):
        client = AIClient(_make_preset(retry_attempts=1))
        err = requests.ConnectionError('down')
        session, posts = _client_with_responses(
            client, [err, err],
        )
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            with pytest.raises(RuntimeError, match='Connection failed'):
                client.generate('sys', 'user')
        # Initial try + 1 retry.
        assert len(posts) == 2

    def test_no_retry_when_disabled(self):
        client = AIClient(_make_preset(retry_attempts=0))
        err = requests.ConnectionError('down')
        session, posts = _client_with_responses(client, [err])
        with patch('src.ai_client.requests.Session', return_value=session):
            with pytest.raises(RuntimeError, match='Connection failed'):
                client.generate('sys', 'user')
        assert len(posts) == 1

    def test_timeout_is_retryable(self):
        client = AIClient(_make_preset(retry_attempts=1))
        timeout = requests.Timeout('timed out')
        good = _sse_response(DATA)
        session, posts = _client_with_responses(client, [timeout, good])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            assert client.generate('sys', 'user') == 'Hello'
        assert len(posts) == 2

    def test_http_503_retries(self):
        client = AIClient(_make_preset(retry_attempts=1))
        bad = MagicMock()
        bad.status_code = 503

        def raise_for_status():
            raise requests.HTTPError('503 error', response=bad)

        bad.raise_for_status = raise_for_status
        good = _sse_response(DATA)
        session, posts = _client_with_responses(client, [bad, good])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            assert client.generate('sys', 'user') == 'Hello'
        assert len(posts) == 2

    def test_http_429_retries(self):
        client = AIClient(_make_preset(retry_attempts=1))
        bad = MagicMock()
        bad.status_code = 429

        def raise_for_status():
            raise requests.HTTPError('429 error', response=bad)

        bad.raise_for_status = raise_for_status
        good = _sse_response(DATA)
        session, posts = _client_with_responses(client, [bad, good])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            assert client.generate('sys', 'user') == 'Hello'
        assert len(posts) == 2

    def test_http_401_not_retried(self):
        client = AIClient(_make_preset(retry_attempts=2))
        bad = MagicMock()
        bad.status_code = 401

        def raise_for_status():
            raise requests.HTTPError('401 error', response=bad)

        bad.raise_for_status = raise_for_status
        session, posts = _client_with_responses(client, [bad])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            with pytest.raises(requests.HTTPError):
                client.generate('sys', 'user')
        assert len(posts) == 1


class TestStreamRetry:
    def test_stream_retries_before_first_chunk(self):
        client = AIClient(_make_preset(retry_attempts=1))
        err = requests.ConnectionError('blip')
        good = _sse_response([b'data: {"choices":[{"delta":{"content":"Hi"}}]}', b'data: [DONE]'])
        session, posts = _client_with_responses(client, [err, good])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            chunks = list(client.generate('sys', 'user', stream=True))
        assert chunks == ['Hi']
        assert len(posts) == 2

    def test_stream_no_retry_after_chunks_started(self):
        """A mid-stream failure must surface, never duplicate output."""
        client = AIClient(_make_preset(retry_attempts=2))
        lines = [
            b'data: {"choices":[{"delta":{"content":"partial"}}]}',
        ]
        partial = _sse_response(lines)

        original_iter = partial.iter_lines.return_value

        def iter_lines_fail_after_first():
            yielded = False
            for line in original_iter:
                yield line
                yielded = True
            assert yielded
            raise requests.ConnectionError('dropped mid-stream')

        partial.iter_lines = MagicMock(side_effect=lambda: iter_lines_fail_after_first())
        session, posts = _client_with_responses(client, [partial])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            gen = client.generate('sys', 'user', stream=True)
            first = next(gen)
            assert first == 'partial'
            with pytest.raises(requests.ConnectionError):
                list(gen)
        assert len(posts) == 1

    def test_stream_exhausted_retries_raise(self):
        client = AIClient(_make_preset(retry_attempts=1))
        err = requests.ConnectionError('nope')
        session, _posts = _client_with_responses(client, [err, err])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            with pytest.raises(RuntimeError, match='Connection failed'):
                list(client.generate('sys', 'user', stream=True))


class TestRetryCancellation:
    def test_cancel_during_backoff_aborts(self):
        client = AIClient(_make_preset(retry_attempts=3))
        err = requests.ConnectionError('down')

        session, posts = _client_with_responses(client, [err])

        def sleep_then_cancel(seconds):
            client.cancel()

        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', side_effect=sleep_then_cancel):
            with pytest.raises(RuntimeError, match='cancelled'):
                client.generate('sys', 'user')
        # Only the initial attempt happened; no further retries after cancel.
        assert len(posts) == 1

    def test_cancelled_client_does_not_retry(self):
        client = AIClient(_make_preset(retry_attempts=2))
        client.cancel()
        err = requests.ConnectionError('down')
        session, posts = _client_with_responses(client, [err])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            with pytest.raises(RuntimeError, match='cancelled'):
                client.generate('sys', 'user')
        # The cancel check fires before any request is attempted.
        assert len(posts) == 0
