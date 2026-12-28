from __future__ import annotations

import json
from pathlib import Path

import pytest

from src import vault
from src.vault import (
    MAGIC,
    MAGIC_V2,
    Vault,
    VaultAuthError,
    VaultLocked,
    generate_recovery_key,
    is_encrypted_blob,
    normalize_recovery_key,
)


def _active(root: Path) -> Vault:
    """A vault bound to *root*, installed as the process-wide instance."""
    v = Vault(root=root)
    vault.set_vault(v)
    return v


class TestBlobFormat:
    def test_plaintext_passes_through(self):
        assert vault.decrypt_blob(b'hello png bytes', b'k' * 32) == b'hello png bytes'
        assert not is_encrypted_blob(b'hello png bytes')

    def test_roundtrip(self):
        key = b'k' * 32
        blob = vault.encrypt_blob(b'secret payload', key)
        assert is_encrypted_blob(blob)
        assert blob.startswith(MAGIC_V2)
        assert vault.decrypt_blob(blob, key) == b'secret payload'

    def test_a_legacy_blob_still_opens(self):
        """A file sealed before the file id was introduced must still open."""
        key = b'k' * 32
        legacy = MAGIC + vault._seal_raw(key, b'old payload')
        assert is_encrypted_blob(legacy)
        assert vault.decrypt_blob(legacy, key) == b'old payload'

    def test_two_sealed_files_cannot_be_swapped(self):
        """The file id binds a payload to itself.

        Swapping two sealed files (or replacing one with a copy of
        another) must fail: the id in the header would not match the
        content.
        """
        key = b'k' * 32
        first = vault.encrypt_blob(b'first file', key)
        second = vault.encrypt_blob(b'second file', key)
        # The header (magic + file id) of one, the body of the other.
        head_len = len(MAGIC_V2) + vault.FILE_ID_SIZE
        mixed = first[:head_len] + second[head_len:]
        with pytest.raises(vault.VaultError):
            vault.decrypt_blob(mixed, key)

    def test_raw_bytes_never_leak(self):
        key = b'k' * 32
        blob = vault.encrypt_blob(b'super secret card data', key)
        assert b'super secret card data' not in blob

    def test_wrong_key_fails(self):
        blob = vault.encrypt_blob(b'data', b'a' * 32)
        with pytest.raises(vault.VaultError):
            vault.decrypt_blob(blob, b'b' * 32)

    def test_tamper_detection(self):
        key = b'k' * 32
        blob = bytearray(vault.encrypt_blob(b'data', key))
        blob[-1] ^= 0xFF
        with pytest.raises(vault.VaultError):
            vault.decrypt_blob(bytes(blob), key)


class TestRecoveryKey:
    def test_generate_format(self):
        key = generate_recovery_key()
        groups = key.split('-')
        assert len(groups) == 8
        # Base32 is uppercase letters and digits 2-7; isupper() is False for
        # a digit-only group, so validate the charset explicitly.
        alphabet = set('ABCDEFGHIJKLMNOPQRSTUVWXYZ234567')
        assert all(len(g) == 4 and set(g) <= alphabet for g in groups)

    def test_normalize_strips_formatting(self):
        assert normalize_recovery_key(' abcd-efgh ') == 'ABCDEFGH'

    def test_generated_keys_are_unique(self):
        assert generate_recovery_key() != generate_recovery_key()


class TestEnableUnlock:
    def test_enable_returns_no_recovery_by_default(self, tmp_path):
        v = _active(tmp_path)
        assert v.enable('hunter22') is None
        assert v.enabled and v.unlocked
        assert not v.has_recovery

    def test_enable_with_recovery(self, tmp_path):
        v = _active(tmp_path)
        recovery = v.enable('hunter22', with_recovery=True)
        assert recovery is not None
        assert v.has_recovery

    def test_enable_twice_fails(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        with pytest.raises(vault.VaultError):
            v.enable('other-pass')

    def test_empty_password_rejected(self, tmp_path):
        v = _active(tmp_path)
        with pytest.raises(vault.VaultError):
            v.enable('')

    def test_a_short_password_is_rejected(self, tmp_path):
        """A one-character password is trivially brute-forced."""
        v = _active(tmp_path)
        with pytest.raises(vault.VaultError):
            v.enable('a')
        with pytest.raises(vault.VaultError):
            v.enable('short')

    def test_the_migration_flag_is_cleared_after_the_seal_pass(self, tmp_path):
        """The envelope is written before the files are sealed.

        Without the flag a crash in between would leave the vault enabled
        with half the library in plaintext and no marker that the migration
        is unfinished.
        """
        from src import vault as vault_module

        v = _active(tmp_path)
        v.enable('hunter22')
        assert vault_module.migration_pending()
        (tmp_path / 'library').mkdir(parents=True, exist_ok=True)
        (tmp_path / 'library' / 'a.txt').write_text('plain', encoding='utf-8')
        vault_module.seal_all_files()
        assert not vault_module.migration_pending()

    def test_unlock_with_password(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        v.lock()
        assert v.unlock('hunter22')
        assert v.unlocked

    def test_unlock_wrong_password(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        v.lock()
        assert not v.unlock('wrong')
        assert not v.unlocked

    def test_unlock_with_recovery(self, tmp_path):
        v = _active(tmp_path)
        recovery = v.enable('hunter22', with_recovery=True)
        v.lock()
        typed = recovery.lower().replace('-', ' ')
        assert v.unlock_with_recovery(typed)
        assert v.unlocked

    def test_unlock_with_recovery_wrong_key(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22', with_recovery=True)
        v.lock()
        assert not v.unlock_with_recovery('AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH')
        assert not v.unlocked

    def test_unlock_with_recovery_when_absent(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        v.lock()
        assert not v.unlock_with_recovery(generate_recovery_key())

    def test_verify_password(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        assert v.verify_password('hunter22')
        assert not v.verify_password('wrong')
        assert v.unlocked

    def test_missing_meta_unlock_fails(self, tmp_path):
        v = _active(tmp_path)
        assert not v.unlock('hunter22')
        assert not v.enabled

    def test_corrupt_meta_raises_not_false(self, tmp_path):
        """Corruption is not a wrong password: the user must be told which.

        Regression: both paths returned False, so a corrupt vault.json said
        "Incorrect password. Please try again." forever.
        """
        v = _active(tmp_path)
        v.enable('hunter22')
        v.lock()
        v.meta_path.write_text('{not json', encoding='utf-8')
        with pytest.raises(vault.VaultError) as excinfo:
            v.unlock('hunter22')
        assert 'corrupt' in str(excinfo.value).lower()
        with pytest.raises(vault.VaultError):
            v.unlock_with_recovery('AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH')
        with pytest.raises(vault.VaultError):
            v.verify_password('hunter22')

    def test_has_recovery_never_raises_on_corrupt_meta(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22', with_recovery=True)
        v.meta_path.write_text('{not json', encoding='utf-8')
        assert v.has_recovery is False

    def test_hostile_kdf_memory_allocation_is_rejected(self, tmp_path):
        """A hostile vault.json must not allocate gigabytes during unlock.

        Regression: n and r were bounded individually, so n=2**20, r=32
        (a ~4 GiB scrypt allocation) passed the check.
        """
        import json
        v = _active(tmp_path)
        v.enable('hunter22')
        v.lock()
        meta = json.loads(v.meta_path.read_text(encoding='utf-8'))
        meta['password']['kdf']['n'] = 2 ** 20
        meta['password']['kdf']['r'] = 32
        meta['password']['kdf']['p'] = 1
        v.meta_path.write_text(json.dumps(meta), encoding='utf-8')
        with pytest.raises(vault.VaultError):
            v.unlock('hunter22')


class TestChangePassword:
    def test_old_password_stops_working(self, tmp_path):
        v = _active(tmp_path)
        v.enable('old-pass')
        v.change_password('old-pass', 'new-pass')
        v.lock()
        assert not v.unlock('old-pass')
        assert v.unlock('new-pass')

    def test_wrong_current_password(self, tmp_path):
        v = _active(tmp_path)
        v.enable('old-pass')
        with pytest.raises(VaultAuthError):
            v.change_password('wrong', 'new-pass')
        v.lock()
        assert v.unlock('old-pass')

    def test_recovery_survives_password_change(self, tmp_path):
        v = _active(tmp_path)
        recovery = v.enable('old-pass', with_recovery=True)
        v.change_password('old-pass', 'new-pass')
        v.lock()
        assert v.unlock_with_recovery(recovery)

    def test_rewrap_keeps_data_readable(self, tmp_path):
        v = _active(tmp_path)
        v.enable('old-pass')
        blob = v.encrypt(b'payload')
        v.change_password('old-pass', 'new-pass')
        assert v.decrypt(blob) == b'payload'


class TestDisable:
    def test_finish_disable_removes_meta(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        assert (tmp_path / 'vault.json').is_file()
        v.finish_disable()
        assert not (tmp_path / 'vault.json').exists()
        assert not v.enabled and not v.unlocked


class TestTransparentIO:
    def test_write_plaintext_when_disabled(self, tmp_path):
        _active(tmp_path)
        target = tmp_path / 'sessions' / 'a.json'
        target.parent.mkdir()
        vault.write_bytes(target, b'plain data')
        assert target.read_bytes() == b'plain data'
        assert vault.read_bytes(target) == b'plain data'

    def test_write_sealed_when_enabled(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        target = tmp_path / 'library' / 'card.png'
        target.parent.mkdir()
        vault.write_bytes(target, b'plain data')
        raw = target.read_bytes()
        assert raw != b'plain data'
        assert is_encrypted_blob(raw)
        assert vault.read_bytes(target) == b'plain data'

    def test_outside_root_stays_plaintext(self, tmp_path):
        v = _active(tmp_path / 'vault-root')
        v.root.mkdir(parents=True)
        v.enable('hunter22')
        outside = tmp_path / 'export' / 'card.png'
        outside.parent.mkdir()
        vault.write_bytes(outside, b'plain data')
        assert outside.read_bytes() == b'plain data'
        assert vault.read_bytes(outside) == b'plain data'

    def test_export_and_import_helpers(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        lib = tmp_path / 'library' / 'card.png'
        lib.parent.mkdir()
        vault.write_bytes(lib, b'png bytes')
        out = tmp_path / 'export.png'
        vault.copy_out(lib, out)
        assert out.read_bytes() == b'png bytes'
        back = tmp_path / 'library' / 'copy.png'
        vault.import_external(out, back)
        assert is_encrypted_blob(back.read_bytes())
        assert vault.read_bytes(back) == b'png bytes'

    def test_locked_vault_refuses_managed_write(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        v.lock()
        target = tmp_path / 'sessions' / 'a.json'
        target.parent.mkdir()
        with pytest.raises(VaultLocked):
            vault.write_bytes(target, b'plain data')
        assert not target.exists()

    def test_locked_vault_refuses_sealed_read(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        target = tmp_path / 'sessions' / 'a.json'
        target.parent.mkdir()
        vault.write_bytes(target, b'plain data')
        v.lock()
        with pytest.raises(VaultLocked):
            vault.read_bytes(target)

    def test_write_text_roundtrip(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        target = tmp_path / 'lorebooks' / 'book.json'
        target.parent.mkdir()
        vault.write_text(target, '{"name": "Book"}')
        assert vault.read_text(target) == '{"name": "Book"}'

    def test_open_image_decrypted(self, tmp_path):
        from PIL import Image

        v = _active(tmp_path)
        v.enable('hunter22')
        thumb_dir = tmp_path / 'thumbnails'
        thumb_dir.mkdir()
        img = Image.new('RGB', (4, 4), (10, 20, 30))
        buf = __import__('io').BytesIO()
        img.save(buf, 'PNG')
        target = thumb_dir / 'x_thumb.png'
        vault.write_bytes(target, buf.getvalue())
        loaded = vault.open_image(target)
        assert loaded.size == (4, 4)
        assert loaded.getpixel((0, 0)) == (10, 20, 30)


class TestDatabaseSeal:
    def _make_db(self, path: Path) -> None:
        import sqlite3

        conn = sqlite3.connect(str(path))
        conn.execute('CREATE TABLE t (x TEXT)')
        conn.execute("INSERT INTO t VALUES ('secret-row')")
        conn.commit()
        conn.close()

    def test_seal_and_unseal_roundtrip(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        db_path = tmp_path / 'library.db'
        self._make_db(db_path)
        assert vault.seal_database(db_path) is True
        raw = db_path.read_bytes()
        assert is_encrypted_blob(raw)
        assert b'secret-row' not in raw
        assert not (tmp_path / 'library.db-wal').exists()

        assert vault.unseal_database(db_path) is True
        assert not is_encrypted_blob(db_path.read_bytes())
        import sqlite3

        conn = sqlite3.connect(str(db_path))
        assert conn.execute('SELECT x FROM t').fetchone()[0] == 'secret-row'
        conn.close()

    def test_seal_skips_plaintext_without_vault(self, tmp_path):
        _active(tmp_path)
        db_path = tmp_path / 'library.db'
        self._make_db(db_path)
        assert vault.seal_database(db_path) is False
        assert not is_encrypted_blob(db_path.read_bytes())

    def test_seal_idempotent(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        db_path = tmp_path / 'library.db'
        self._make_db(db_path)
        assert vault.seal_database(db_path) is True
        first = db_path.read_bytes()
        assert vault.seal_database(db_path) is False
        assert db_path.read_bytes() == first

    def test_unseal_plaintext_is_noop(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        db_path = tmp_path / 'library.db'
        self._make_db(db_path)
        assert vault.unseal_database(db_path) is False

    def test_unseal_missing_db(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        assert vault.unseal_database(tmp_path / 'nope.db') is False

    def test_unseal_requires_unlock(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        db_path = tmp_path / 'library.db'
        self._make_db(db_path)
        vault.seal_database(db_path)
        v.lock()
        with pytest.raises(VaultLocked):
            vault.unseal_database(db_path)

    def test_seal_with_wal_preserves_rows(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        db_path = tmp_path / 'library.db'
        self._make_db(db_path)
        import sqlite3

        conn = sqlite3.connect(str(db_path))
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute("INSERT INTO t VALUES ('wal-row')")
        conn.commit()
        conn.close()
        assert vault.seal_database(db_path) is True
        vault.unseal_database(db_path)
        conn = sqlite3.connect(str(db_path))
        rows = {r[0] for r in conn.execute('SELECT x FROM t').fetchall()}
        conn.close()
        assert rows == {'secret-row', 'wal-row'}


class TestBulkSeal:
    def _populate(self, root: Path) -> dict[str, Path]:
        paths = {}
        for name in ('library', 'thumbnails', 'sessions', 'lorebooks', 'generated'):
            d = root / name
            d.mkdir(parents=True)
            paths[name] = d / 'data.bin'
            paths[name].write_bytes(f'{name}-content'.encode())
        state = root / 'lorebook_sync_state.json'
        state.write_text('{}')
        paths['state'] = state
        bak = root / 'library.db.bak'
        bak.write_bytes(b'bak-bytes')
        paths['bak'] = bak
        return paths

    def test_seal_all_files(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        paths = self._populate(tmp_path)
        changed, failed = vault.seal_all_files()
        assert failed == 0
        assert changed == len(paths)
        for path in paths.values():
            assert is_encrypted_blob(path.read_bytes()), path
        assert vault.read_bytes(paths['library']) == b'library-content'
        assert vault.read_bytes(paths['state']) == b'{}'

    def test_seal_skips_tmp_and_db(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        self._populate(tmp_path)
        (tmp_path / 'library' / '.ste-x.tmp').write_bytes(b'tmp')
        (tmp_path / 'library.db').write_bytes(b'sqlite header')
        vault.seal_all_files()
        assert (tmp_path / 'library' / '.ste-x.tmp').read_bytes() == b'tmp'
        assert (tmp_path / 'library.db').read_bytes() == b'sqlite header'

    def test_seal_idempotent_count(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        self._populate(tmp_path)
        assert vault.seal_all_files()[0] > 0
        changed, failed = vault.seal_all_files()
        assert changed == 0 and failed == 0

    def test_unseal_all_files(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        paths = self._populate(tmp_path)
        vault.seal_all_files()
        changed, failed = vault.unseal_all_files()
        assert failed == 0
        assert changed == len(paths)
        for name, path in paths.items():
            if name == 'state':
                assert path.read_text() == '{}'
            elif name == 'bak':
                assert path.read_bytes() == b'bak-bytes'
            else:
                assert path.read_bytes() == f'{name}-content'.encode()

    def test_iter_covers_nested_sessions(self, tmp_path):
        _active(tmp_path)
        nested = tmp_path / 'sessions' / '12' / 'chat.json'
        nested.parent.mkdir(parents=True)
        nested.write_bytes(b'x')
        found = list(vault.iter_data_files())
        assert nested in found

    def test_cancel_stops_early(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22')
        self._populate(tmp_path)
        calls = {'n': 0}

        def cancelled() -> bool:
            calls['n'] += 1
            return calls['n'] > 2

        changed, _failed = vault.seal_all_files(cancelled=cancelled)
        assert changed < 5


class TestVaultJson:
    def test_envelope_is_not_sealed(self, tmp_path):
        v = _active(tmp_path)
        v.enable('hunter22', with_recovery=True)
        meta = json.loads((tmp_path / 'vault.json').read_text())
        assert not is_encrypted_blob((tmp_path / 'vault.json').read_bytes())
        assert meta['version'] == 1
        assert 'password' in meta and 'recovery' in meta
        assert set(meta['password']) == {'kdf', 'wrapped_mek'}
        assert meta['password']['kdf']['name'] == 'scrypt'

    def test_corrupt_meta_is_an_error(self, tmp_path):
        v = _active(tmp_path)
        (tmp_path / 'vault.json').write_text('{not json')
        with pytest.raises(vault.VaultError):
            v._load_meta()
