"""Cross-platform API-key encryption tests.

Covers the platform dispatch added for macOS/Linux support:

* Windows keeps DPAPI (tagged ``dpapi1:``) plus the legacy prefix-less
  hex format written by older versions;
* macOS/Linux use Fernet with a per-user key file under ``~/.st-explorer``
  (tagged ``fernet1:``);
* missing/corrupted prerequisites degrade gracefully to the documented
  plain-text fallback.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from src.settings_manager import (
    _DPAPI_PREFIX,
    _FERNET_PREFIX,
    _encrypt_dpapi,
    decrypt_api_key,
    encrypt_api_key,
    load_provider_settings,
    save_provider_settings,
)


class _FakeSettings:
    """Minimal in-memory stand-in for QSettings."""

    def __init__(self, values: dict | None = None):
        self.values = dict(values or {})
        self.removed: list[str] = []

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value

    def remove(self, key):
        self.removed.append(key)
        self.values.pop(key, None)


def _provider_config(api_key: str) -> dict:
    return {
        'base_url': 'http://localhost:1234/v1',
        'model': 'test-model',
        'temperature': 0.7,
        'max_tokens': 1024,
        'top_p': 1.0,
        'top_k': 0,
        'min_p': 0.0,
        'context_size': 8192,
        'frequency_penalty': 0.0,
        'presence_penalty': 0.0,
        'seed': -1,
        'retry_attempts': 2,
        'api_key': api_key,
    }


@pytest.fixture
def unix_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Run the block with a POSIX platform identity and an isolated home."""
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path / '.st-explorer'))
    with patch('sys.platform', 'linux'), \
         patch.object(Path, 'home', staticmethod(lambda: tmp_path)):
        yield tmp_path


class TestFernetEncryptionUnix:
    def test_roundtrip(self, unix_home):
        encrypted = encrypt_api_key('sk-super-secret')
        assert encrypted is not None
        assert encrypted.startswith(_FERNET_PREFIX)
        assert decrypt_api_key(encrypted) == 'sk-super-secret'

    def test_ciphertext_does_not_contain_plaintext(self, unix_home):
        encrypted = encrypt_api_key('sk-super-secret')
        assert 'sk-super-secret' not in encrypted

    def test_key_file_created_in_home(self, unix_home):
        encrypt_api_key('sk-test')
        key_file = unix_home / '.st-explorer' / 'secret.key'
        assert key_file.is_file()
        assert len(key_file.read_bytes().strip()) > 0

    @pytest.mark.skipif(os.name == 'nt', reason='POSIX permissions')
    def test_key_file_owner_only_permissions(self, unix_home):
        encrypt_api_key('sk-test')
        key_file = unix_home / '.st-explorer' / 'secret.key'
        assert (key_file.stat().st_mode & 0o777) == 0o600

    def test_key_reused_across_calls(self, unix_home):
        first = encrypt_api_key('sk-one')
        second = encrypt_api_key('sk-two')
        # Both payloads must decrypt with the *same* generated key.
        assert decrypt_api_key(first) == 'sk-one'
        assert decrypt_api_key(second) == 'sk-two'

    def test_decrypt_garbage_returns_none(self, unix_home):
        assert decrypt_api_key(_FERNET_PREFIX + 'not-a-valid-token') is None

    def test_empty_payload_returns_none(self, unix_home):
        assert decrypt_api_key('') is None


class TestDpapiWindows:
    @pytest.mark.skipif(sys.platform != 'win32', reason='DPAPI is Windows-only')
    def test_roundtrip_tagged(self):
        encrypted = encrypt_api_key('sk-windows-secret')
        assert encrypted.startswith(_DPAPI_PREFIX)
        assert decrypt_api_key(encrypted) == 'sk-windows-secret'

    @pytest.mark.skipif(sys.platform != 'win32', reason='DPAPI is Windows-only')
    def test_legacy_prefixless_hex_still_decrypts(self):
        """Keys saved by older versions (raw DPAPI hex) must keep working."""
        legacy = _encrypt_dpapi('sk-legacy-key')
        assert legacy is not None
        assert not legacy.startswith(_DPAPI_PREFIX)
        assert decrypt_api_key(legacy) == 'sk-legacy-key'


class TestGracefulDegradation:
    def test_missing_cryptography_falls_back_to_none(self, unix_home):
        with patch.dict(sys.modules, {
            'cryptography': None,
            'cryptography.fernet': None,
        }):
            assert encrypt_api_key('sk-test') is None
            assert decrypt_api_key(_FERNET_PREFIX + 'whatever') is None

    def test_corrupted_key_file_degrades(self, unix_home):
        key_file = unix_home / '.st-explorer' / 'secret.key'
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_bytes(b'this-is-not-a-fernet-key')
        assert encrypt_api_key('sk-test') is None

    def test_unwritable_home_degrades(self, unix_home):
        # secret.key resolves to a path whose parent exists as a *file*,
        # so mkdir/write must fail -> encryption unavailable, no crash.
        (unix_home / '.st-explorer').write_bytes(b'not a directory')
        result = encrypt_api_key('sk-test')
        if result is not None:
            # Only possible if something odd made the path writable again.
            pytest.fail('encryption should have degraded to None')


class TestSettingsIntegration:
    def test_save_and_load_roundtrip_unix(self, unix_home):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_settings('OpenRouter', _provider_config('sk-roundtrip'))
            # Stored encrypted, never as plain text next to it.
            stored = fake.values['api/providers/OpenRouter/api_key_encrypted']
            assert stored.startswith(_FERNET_PREFIX)
            assert 'api/providers/OpenRouter/api_key' not in fake.values
            loaded = load_provider_settings('OpenRouter')
        assert loaded['api_key'] == 'sk-roundtrip'

    def test_plain_text_fallback_when_encryption_unavailable(self, unix_home):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake), \
             patch.dict(sys.modules, {'cryptography': None, 'cryptography.fernet': None}):
            save_provider_settings('Ollama', _provider_config('sk-fallback'))
            assert fake.values['api/providers/Ollama/api_key'] == 'sk-fallback'
            assert 'api/providers/Ollama/api_key_encrypted' not in fake.values
            loaded = load_provider_settings('Ollama')
        assert loaded['api_key'] == 'sk-fallback'

    @pytest.mark.skipif(sys.platform != 'win32', reason='DPAPI is Windows-only')
    def test_windows_roundtrip_via_settings(self, tmp_path):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_settings('LM Studio', _provider_config('sk-win'))
            stored = fake.values['api/providers/LM Studio/api_key_encrypted']
            assert stored.startswith(_DPAPI_PREFIX)
            loaded = load_provider_settings('LM Studio')
        assert loaded['api_key'] == 'sk-win'

    def test_clearing_key_removes_both_variants(self, unix_home):
        fake = _FakeSettings({
            'api/providers/X/api_key': 'plain',
            'api/providers/X/api_key_encrypted': 'x',
        })
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_settings('X', _provider_config(''))
        assert 'api/providers/X/api_key' not in fake.values
        assert 'api/providers/X/api_key_encrypted' not in fake.values
