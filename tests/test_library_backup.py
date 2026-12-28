from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from src.library_backup import (
    BACKUP_FORMAT_VERSION,
    BackupCancelled,
    BackupError,
    create_backup,
    read_manifest,
    restore_backup,
)


@pytest.fixture
def source_data(tmp_path: Path) -> Path:
    """A populated data dir: DB with one row, two cards, a session, a thumb."""
    data = tmp_path / 'source-data'
    (data / 'library').mkdir(parents=True)
    (data / 'sessions').mkdir()
    (data / 'thumbnails').mkdir()
    (data / 'gallery' / '1').mkdir(parents=True)

    conn = sqlite3.connect(str(data / 'library.db'))
    conn.execute('CREATE TABLE characters (id INTEGER PRIMARY KEY, name TEXT)')
    conn.execute("INSERT INTO characters (name) VALUES ('Hero')")
    conn.commit()
    conn.close()

    (data / 'library' / 'card_a.png').write_bytes(b'PNG-A')
    (data / 'library' / 'card_b.png').write_bytes(b'PNG-B')
    (data / 'sessions' / 'session_1.json').write_text('{}', encoding='utf-8')
    (data / 'thumbnails' / 'thumb_a.png').write_bytes(b'THUMB')
    (data / 'gallery' / '1' / 'extra.png').write_bytes(b'GALLERY-IMG')
    return data


@pytest.fixture
def backup_zip(tmp_path: Path, source_data: Path) -> Path:
    dest = tmp_path / 'backup.zip'
    create_backup(dest, data_dir=source_data)
    return dest


class TestCreateBackup:
    def test_creates_zip_with_manifest(self, tmp_path, source_data):
        dest = tmp_path / 'out.zip'
        manifest = create_backup(dest, data_dir=source_data)
        assert dest.exists()
        assert manifest['app'] == 'ST Explorer'
        assert manifest['format_version'] == BACKUP_FORMAT_VERSION
        assert manifest['counts']['cards'] == 2
        assert manifest['counts']['sessions'] == 1
        assert manifest['counts']['gallery'] == 1

    def test_progress_callback_called(self, tmp_path, source_data):
        calls: list[tuple[float, str]] = []
        create_backup(
            tmp_path / 'out.zip', data_dir=source_data,
            progress_cb=lambda f, m: calls.append((f, m)) or True,
        )
        assert calls, 'progress callback never invoked'

    def test_cancelled_before_start(self, tmp_path, source_data):
        dest = tmp_path / 'out.zip'
        with pytest.raises(BackupCancelled):
            create_backup(dest, data_dir=source_data, progress_cb=lambda f, m: False)
        assert not dest.exists()

    def test_missing_db_raises(self, tmp_path):
        empty = tmp_path / 'empty-data'
        empty.mkdir()
        with pytest.raises(BackupError):
            create_backup(tmp_path / 'out.zip', data_dir=empty)


class TestReadManifest:
    def test_valid(self, backup_zip):
        manifest = read_manifest(backup_zip)
        assert manifest['counts']['cards'] == 2

    def test_not_a_backup(self, tmp_path):
        bogus = tmp_path / 'bogus.zip'
        with zipfile.ZipFile(bogus, 'w') as zf:
            zf.writestr('something.txt', 'hi')
        with pytest.raises(BackupError):
            read_manifest(bogus)

    def test_newer_format_rejected(self, tmp_path):
        z = tmp_path / 'future.zip'
        with zipfile.ZipFile(z, 'w') as zf:
            zf.writestr('manifest.json', json.dumps({
                'app': 'ST Explorer',
                'format_version': BACKUP_FORMAT_VERSION + 10,
                'counts': {},
            }))
        with pytest.raises(BackupError):
            read_manifest(z)


class TestRestoreBackup:
    def test_round_trip(self, tmp_path, source_data, backup_zip):
        target = tmp_path / 'target-data'
        target.mkdir()
        manifest = restore_backup(backup_zip, data_dir=target)

        assert manifest['counts']['cards'] == 2
        # Database content survived.
        conn = sqlite3.connect(str(target / 'library.db'))
        names = [r[0] for r in conn.execute('SELECT name FROM characters')]
        conn.close()
        assert names == ['Hero']
        # Files survived byte-for-byte.
        assert (target / 'library' / 'card_a.png').read_bytes() == b'PNG-A'
        assert (target / 'library' / 'card_b.png').read_bytes() == b'PNG-B'
        assert (target / 'sessions' / 'session_1.json').read_text(encoding='utf-8') == '{}'
        assert (target / 'gallery' / '1' / 'extra.png').read_bytes() == b'GALLERY-IMG'
        # Staging directory cleaned up.
        leftovers = [
            p for p in target.parent.iterdir()
            if p.name.startswith('.st-explorer-restore-')
        ]
        assert leftovers == []

    def test_restore_replaces_existing_content(self, tmp_path, source_data, backup_zip):
        target = tmp_path / 'target-data'
        (target / 'library').mkdir(parents=True)
        (target / 'library' / 'stale.png').write_bytes(b'STALE')
        (target / 'unrelated.txt').write_text('keep me', encoding='utf-8')

        restore_backup(backup_zip, data_dir=target)
        assert not (target / 'library' / 'stale.png').exists()
        assert (target / 'library' / 'card_b.png').exists()
        # Files outside managed dirs are untouched.
        assert (target / 'unrelated.txt').exists()

    def test_no_wal_files_left_behind(self, tmp_path, source_data, backup_zip):
        target = tmp_path / 'target-data'
        target.mkdir()
        # Simulate stale WAL/SHM from the previous database.
        (target / 'library.db-wal').write_bytes(b'stale')
        (target / 'library.db-shm').write_bytes(b'stale')
        restore_backup(backup_zip, data_dir=target)
        assert not (target / 'library.db-wal').exists()
        assert not (target / 'library.db-shm').exists()

    def test_cancel_during_extract(self, tmp_path, source_data, backup_zip):
        target = tmp_path / 'target-data'
        target.mkdir()
        state = {'calls': 0}

        def progress(_f, _m):
            state['calls'] += 1
            return state['calls'] <= 1  # cancel after first report

        with pytest.raises(BackupCancelled):
            restore_backup(backup_zip, data_dir=target, progress_cb=progress)

    def test_traversal_paths_stay_inside(self, tmp_path, source_data, backup_zip):
        target = tmp_path / 'target-data'
        target.mkdir()
        evil = tmp_path / 'evil.zip'
        with zipfile.ZipFile(evil, 'w') as zf:
            zf.writestr('manifest.json', json.dumps({
                'app': 'ST Explorer', 'format_version': 1, 'counts': {},
            }))
            zf.writestr('../escaped.txt', b'nope')
            zf.writestr('library.db', (source_data / 'library.db').read_bytes())

        restore_backup(evil, data_dir=target)
        assert not (tmp_path / 'escaped.txt').exists()

    def test_corrupted_db_rejected(self, tmp_path):
        target = tmp_path / 'target-data'
        target.mkdir()
        bad = tmp_path / 'bad.zip'
        with zipfile.ZipFile(bad, 'w') as zf:
            zf.writestr('manifest.json', json.dumps({
                'app': 'ST Explorer', 'format_version': 1, 'counts': {},
            }))
            zf.writestr('library.db', b'this is not sqlite at all')
        with pytest.raises(BackupError):
            restore_backup(bad, data_dir=target)

    def test_missing_db_rejected(self, tmp_path):
        target = tmp_path / 'target-data'
        target.mkdir()
        bad = tmp_path / 'nodb.zip'
        with zipfile.ZipFile(bad, 'w') as zf:
            zf.writestr('manifest.json', json.dumps({
                'app': 'ST Explorer', 'format_version': 1, 'counts': {},
            }))
        with pytest.raises(BackupError):
            restore_backup(bad, data_dir=target)


class TestEncryptedBackup:
    """Backups made with the vault active must not leak plaintext data."""

    @pytest.fixture
    def vault_on(self, tmp_path):
        from src import vault
        v = vault.Vault(root=tmp_path)
        vault.set_vault(v)
        v.enable('backup-pass')
        yield v
        vault.set_vault(None)

    def test_backup_seals_database(self, tmp_path, source_data, vault_on):
        from src import vault

        dest = tmp_path / 'enc.zip'
        manifest = create_backup(dest, data_dir=source_data)
        assert manifest['encryption'] is True
        with zipfile.ZipFile(dest) as zf:
            raw = zf.read('library.db')
        assert raw != (source_data / 'library.db').read_bytes()
        assert raw.startswith(vault.MAGIC_V2)
        assert b'Hero' not in raw

    def test_manifest_records_encryption_off(self, source_data):
        dest = source_data.parent / 'plain.zip'
        manifest = create_backup(dest, data_dir=source_data)
        assert manifest['encryption'] is False

    def test_restore_encrypted_backup(self, tmp_path, source_data, vault_on):
        dest = tmp_path / 'enc.zip'
        create_backup(dest, data_dir=source_data)
        # Seal the card files too, as the live app would have them.
        from src import vault
        vault.seal_all_files(root=source_data)

        target = tmp_path / 'target-data'
        target.mkdir()
        restore_backup(dest, data_dir=target)

        # Database was swapped in plaintext (live runtime state) and holds rows.
        conn = sqlite3.connect(str(target / 'library.db'))
        names = [r[0] for r in conn.execute('SELECT name FROM characters')]
        conn.close()
        assert names == ['Hero']
        # Card files restored sealed and readable through the vault.
        card = target / 'library' / 'card_a.png'
        assert card.read_bytes().startswith(vault.MAGIC_V2)
        assert vault.read_bytes(card) == b'PNG-A'

    def test_restore_plaintext_backup_into_vault_seals_files(
        self, tmp_path, source_data, vault_on,
    ):
        dest = tmp_path / 'plain.zip'
        create_backup(dest, data_dir=source_data)  # vault active -> sealed db
        target = tmp_path / 'target-data'
        target.mkdir()
        # Simulate an old archive: build one with plaintext DB + files.
        from src import vault
        vault.unseal_all_files(root=source_data)
        plain = tmp_path / 'plain2.zip'
        # Temporarily disable vault so the DB entry is written plaintext.
        vault.set_vault(None)
        create_backup(plain, data_dir=source_data)
        vault.set_vault(vault_on)

        restore_backup(plain, data_dir=target)
        card = target / 'library' / 'card_a.png'
        assert card.read_bytes().startswith(vault.MAGIC_V2)
        assert vault.read_bytes(card) == b'PNG-A'

    def test_restore_encrypted_backup_requires_vault(self, tmp_path, source_data, vault_on):
        dest = tmp_path / 'enc.zip'
        create_backup(dest, data_dir=source_data)
        from src import vault
        vault.set_vault(None)  # vault disabled: cannot decrypt
        target = tmp_path / 'target-data'
        target.mkdir()
        with pytest.raises(BackupError, match='encrypted'):
            restore_backup(dest, data_dir=target)

    def test_restore_encrypted_backup_wrong_password(self, tmp_path, source_data, vault_on):
        dest = tmp_path / 'enc.zip'
        create_backup(dest, data_dir=source_data)
        from src import vault
        other = vault.Vault(root=tmp_path / 'other')
        (tmp_path / 'other').mkdir()
        other.enable('different-pass')
        vault.set_vault(other)
        target = tmp_path / 'target-data'
        target.mkdir()
        with pytest.raises(BackupError, match='decrypted'):
            restore_backup(dest, data_dir=target)
