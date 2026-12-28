"""Tests for the audited backup/restore security fixes.

Covers the hardening of the restore path (staging location, zip bombs,
oversized manifests, crafted member names) and the new backup flavours
(password-encrypted export, scheduled backups, database snapshots).
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
import zipfile
from pathlib import Path

import pytest

from src.library_backup import (
    BackupError,
    backup_destination,
    create_backup,
    create_encrypted_backup,
    read_encrypted_backup,
    read_manifest,
    restore_backup,
    run_scheduled_backup,
    snapshot_database,
)

SQLITE_HEADER = b'SQLite format 3\x00'
AUTO_BACKUP_RE = re.compile(r'^st-explorer-\d{8}-\d{6}(?:-\d+)?\.zip$')


def _is_sqlite(path: Path) -> bool:
    try:
        with open(path, 'rb') as fh:
            return fh.read(len(SQLITE_HEADER)) == SQLITE_HEADER
    except OSError:
        return False


def _manifest() -> dict:
    return {
        'app': 'ST Explorer',
        'format_version': 1,
        'created': '2024-01-01T00:00:00+00:00',
        'counts': {},
    }


@pytest.fixture
def source_data(tmp_path: Path) -> Path:
    """A populated data dir: DB with one row, two cards, a session, a thumb."""
    data = tmp_path / 'source-data'
    (data / 'library').mkdir(parents=True)
    (data / 'sessions').mkdir()
    (data / 'thumbnails').mkdir()

    conn = sqlite3.connect(str(data / 'library.db'))
    conn.execute('CREATE TABLE characters (id INTEGER PRIMARY KEY, name TEXT)')
    conn.execute("INSERT INTO characters (name) VALUES ('Hero')")
    conn.commit()
    conn.close()

    (data / 'library' / 'card_a.png').write_bytes(b'PNG-A')
    (data / 'sessions' / 'session_1.json').write_text('{}', encoding='utf-8')
    (data / 'thumbnails' / 'thumb_a.png').write_bytes(b'THUMB')
    return data


@pytest.fixture
def vault_on(tmp_path: Path):
    """An unlocked vault bound to *tmp_path*."""
    from src import vault

    v = vault.Vault(root=tmp_path)
    vault.set_vault(v)
    v.enable('backup-pass')
    yield v
    vault.set_vault(None)


# ---------------------------------------------------------------------------
# 1. The restore staging area must live inside the vault root
# ---------------------------------------------------------------------------

class TestStagingLocation:
    def test_staging_and_pre_restore_snapshot_stay_inside_the_data_dir(
        self, tmp_path, source_data,
    ):
        target = tmp_path / 'target-data'
        target.mkdir()
        backup = tmp_path / 'backup.zip'
        create_backup(backup, data_dir=source_data)

        seen: list[dict] = []

        def progress(_f, _m):
            seen.append({
                'parent': sorted(p.name for p in tmp_path.iterdir()),
                'inside': sorted(p.name for p in target.iterdir()),
            })
            return True

        restore_backup(backup, data_dir=target, progress_cb=progress)

        assert seen, 'the progress callback was never called'
        for snapshot in seen:
            # Nothing is staged next to the data dir (i.e. in the home dir).
            assert not [n for n in snapshot['parent'] if n.startswith('.st-explorer-restore-')]
            assert 'st-explorer-pre-restore' not in snapshot['parent']
        # The staging directory itself is inside the data dir.
        assert [n for snap in seen
                for n in snap['inside'] if n.startswith('.st-explorer-restore-')]

        # ... and after the restore the pre-restore snapshot is in there too.
        assert not [p for p in tmp_path.iterdir() if p.name.startswith('.st-explorer-restore-')]
        assert not (tmp_path / 'st-explorer-pre-restore').exists()
        assert (target / 'st-explorer-pre-restore').is_dir()

    def test_no_plaintext_database_is_left_outside_the_vault_root(
        self, tmp_path,
    ):
        """A plaintext database outside the vault root is never covered by
        ``seal_all_files`` and would sit there forever."""
        from src import vault

        root = tmp_path / 'vault-root'
        root.mkdir()
        v = vault.Vault(root=root)
        vault.set_vault(v)
        v.enable('backup-pass')
        try:
            (root / 'library').mkdir()
            (root / 'library' / 'card.png').write_bytes(b'PNG')
            # A file that never got sealed (a failed migration) - the
            # pre-restore snapshot must not keep it readable.
            (root / 'library' / 'plain.png').write_bytes(b'PLAIN')
            conn = sqlite3.connect(str(root / 'library.db'))
            conn.execute('CREATE TABLE characters (id INTEGER PRIMARY KEY, name TEXT)')
            conn.execute("INSERT INTO characters (name) VALUES ('Secret Hero')")
            conn.commit()
            conn.close()
            # The live card files are sealed, the live database is plaintext
            # (SQLite cannot use an encrypted file).
            vault.seal_all_files(root=root)

            backup = tmp_path / 'backup.zip'
            create_backup(backup, data_dir=root)
            restore_backup(backup, data_dir=root)

            # The live database stays plaintext (it is in use) ...
            assert _is_sqlite(root / 'library.db')
            # ... but the rolled-back copy kept for a rollback is sealed.
            rollback = root / 'st-explorer-pre-restore' / 'rollback-library.db'
            assert rollback.exists()
            assert rollback.read_bytes().startswith(vault.MAGIC_V2)

            # The snapshot itself is written vault-aware: a file that was
            # still plaintext does not survive as readable data.
            kept = root / 'st-explorer-pre-restore' / 'rollback-library' / 'plain.png'
            assert kept.exists()
            assert kept.read_bytes().startswith(vault.MAGIC_V2)
            assert vault.read_bytes(kept) == b'PLAIN'

            # No plaintext database anywhere outside the vault root.
            outside = [
                p for p in tmp_path.rglob('*')
                if p.is_file() and _is_sqlite(p) and root not in p.parents
            ]
            assert outside == []
        finally:
            vault.set_vault(None)


# ---------------------------------------------------------------------------
# 2. Zip bombs
# ---------------------------------------------------------------------------

class TestZipBomb:
    def test_highly_compressible_member_is_rejected(self, tmp_path):
        target = tmp_path / 'target-data'
        target.mkdir()
        bomb = tmp_path / 'bomb.zip'
        with zipfile.ZipFile(bomb, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('manifest.json', json.dumps(_manifest()))
            zf.writestr('library.db', SQLITE_HEADER + b'rest')
            # 8 MiB of zeros compress to a few KiB: a ~1000:1 ratio.
            zf.writestr('cards/huge.bin', b'\x00' * (8 * 1024 * 1024))

        with pytest.raises(BackupError, match='bomb'):
            restore_backup(bomb, data_dir=target)
        assert not (target / 'cards' / 'huge.bin').exists()

    def test_many_small_members_with_a_bomb_ratio_are_rejected(self, tmp_path):
        """The per-member check is skipped for small members; the archive-wide
        ratio still catches the bomb."""
        target = tmp_path / 'target-data'
        target.mkdir()
        bomb = tmp_path / 'bomb2.zip'
        with zipfile.ZipFile(bomb, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('manifest.json', json.dumps(_manifest()))
            zf.writestr('library.db', SQLITE_HEADER + b'rest')
            for i in range(64):
                zf.writestr(f'cards/part{i}.bin', b'\x00' * (32 * 1024))

        with pytest.raises(BackupError, match='bomb'):
            restore_backup(bomb, data_dir=target)

    def test_legitimate_backup_still_restores(self, tmp_path, source_data):
        """The ratio check must not break real archives."""
        target = tmp_path / 'target-data'
        target.mkdir()
        backup = tmp_path / 'backup.zip'
        create_backup(backup, data_dir=source_data)
        manifest = restore_backup(backup, data_dir=target)
        assert manifest['app'] == 'ST Explorer'
        assert (target / 'library' / 'card_a.png').read_bytes() == b'PNG-A'


# ---------------------------------------------------------------------------
# 3. Oversized manifest
# ---------------------------------------------------------------------------

class TestOversizedManifest:
    def test_manifest_larger_than_the_cap_is_rejected(self, tmp_path):
        big = tmp_path / 'big.zip'
        with zipfile.ZipFile(big, 'w') as zf:
            zf.writestr(
                'manifest.json',
                b'{"app": "ST Explorer", "pad": "' + b'x' * (2 * 1024 * 1024) + b'"}',
            )
        with pytest.raises(BackupError, match='manifest'):
            read_manifest(big)

    def test_oversized_manifest_does_not_allocate_it(self, tmp_path, monkeypatch):
        """The size is checked *before* the member is read."""
        big = tmp_path / 'big.zip'
        with zipfile.ZipFile(big, 'w') as zf:
            zf.writestr('manifest.json', b'x' * (2 * 1024 * 1024))

        import src.library_backup as module

        def explode(*_args, **_kwargs):
            raise AssertionError('the manifest was read before the size check')

        monkeypatch.setattr(module.zipfile.ZipFile, 'read', explode, raising=False)
        with pytest.raises(BackupError, match='manifest'):
            read_manifest(big)


# ---------------------------------------------------------------------------
# 4. Crafted member names
# ---------------------------------------------------------------------------

class TestCraftedMemberNames:
    @pytest.mark.parametrize('member', [
        'cards/evil.png ',      # trailing space
        'cards/evil.',          # trailing dot
        'cards/.. /x.png',      # '.. ' is not '..' but Win32 strips the space
        'cards/.. ./x.png',     # '.. .' likewise
        'C:/evil.png',          # drive letter
        'C:evil.png',           # drive-relative path
        '/etc/passwd',          # absolute path
        '//server/share/x.png',  # UNC path
        'cards/a:b.png',        # alternate data stream
        pytest.param(
            '',  # empty member name
            # Python 3.11's zipfile refuses to write an empty member name
            # (IndexError inside ZipFile.writestr), so the crafted zip cannot
            # even be created there; 3.12+ accepts it and the validator must
            # still reject the entry.
            marks=pytest.mark.skipif(
                sys.version_info < (3, 12),
                reason='zipfile on 3.11 cannot write empty member names',
            ),
        ),
    ])
    def test_unsafe_member_names_are_rejected(self, tmp_path, member):
        target = tmp_path / 'target-data'
        target.mkdir()
        evil = tmp_path / 'evil.zip'
        with zipfile.ZipFile(evil, 'w') as zf:
            zf.writestr('manifest.json', json.dumps(_manifest()))
            zf.writestr('library.db', SQLITE_HEADER + b'rest')
            zf.writestr(member, b'nope')

        with pytest.raises(BackupError):
            restore_backup(evil, data_dir=target)
        assert not (tmp_path / 'escaped.txt').exists()

    def test_traversal_members_stay_inside(self, tmp_path):
        """'..' components are dropped, the member simply lands in staging."""
        target = tmp_path / 'target-data'
        target.mkdir()
        evil = tmp_path / 'evil.zip'
        with zipfile.ZipFile(evil, 'w') as zf:
            zf.writestr('manifest.json', json.dumps(_manifest()))
            zf.writestr('library.db', SQLITE_HEADER + b'rest')
            zf.writestr('../escaped.txt', b'nope')

        restore_backup(evil, data_dir=target)
        assert not (tmp_path / 'escaped.txt').exists()
        assert not (target / 'escaped.txt').exists()

    def test_plain_names_with_inner_spaces_are_accepted(self, tmp_path):
        """Only *trailing* dots/spaces are unsafe - a space inside a name is
        a perfectly normal file name."""
        target = tmp_path / 'target-data'
        target.mkdir()
        ok = tmp_path / 'ok.zip'
        with zipfile.ZipFile(ok, 'w') as zf:
            zf.writestr('manifest.json', json.dumps(_manifest()))
            zf.writestr('library.db', SQLITE_HEADER + b'rest')
            zf.writestr('cards/my card.png', b'PNG')

        restore_backup(ok, data_dir=target)
        assert (target / 'library' / 'my card.png').read_bytes() == b'PNG'


# ---------------------------------------------------------------------------
# 5. Password-encrypted backups
# ---------------------------------------------------------------------------

class TestEncryptedBackup:
    def test_round_trip(self, tmp_path, source_data):
        dest = tmp_path / 'enc.bak'
        manifest = create_encrypted_backup(dest, 'correct horse', data_dir=source_data)

        assert manifest['encryption'] == 'password'
        assert dest.exists()
        # The result is not a readable zip any more.
        assert not zipfile.is_zipfile(dest)
        # And it holds no readable database.
        raw = dest.read_bytes()
        assert SQLITE_HEADER not in raw
        assert b'Hero' not in raw

        read = read_encrypted_backup(dest, 'correct horse')
        assert read['app'] == 'ST Explorer'
        assert read['encryption'] == 'password'
        assert read['counts']['cards'] == 1

    def test_wrong_password_raises_backup_error(self, tmp_path, source_data):
        dest = tmp_path / 'enc.bak'
        create_encrypted_backup(dest, 'correct horse', data_dir=source_data)
        with pytest.raises(BackupError):
            read_encrypted_backup(dest, 'wrong password')

    def test_corrupt_file_raises_backup_error(self, tmp_path, source_data):
        dest = tmp_path / 'enc.bak'
        create_encrypted_backup(dest, 'correct horse', data_dir=source_data)
        raw = bytearray(dest.read_bytes())
        raw[-1] ^= 0xFF
        dest.write_bytes(bytes(raw))
        with pytest.raises(BackupError):
            read_encrypted_backup(dest, 'correct horse')

    def test_plain_zip_is_not_a_password_backup(self, tmp_path, source_data):
        dest = tmp_path / 'plain.zip'
        create_backup(dest, data_dir=source_data)
        with pytest.raises(BackupError):
            read_encrypted_backup(dest, 'correct horse')

    def test_empty_password_rejected(self, tmp_path, source_data):
        with pytest.raises(BackupError):
            create_encrypted_backup(tmp_path / 'enc.bak', '', data_dir=source_data)


# ---------------------------------------------------------------------------
# 6. Scheduled backups and rotation
# ---------------------------------------------------------------------------

class TestScheduledBackup:
    def _data_dir(self, tmp_path: Path) -> Path:
        data = tmp_path / 'data'
        data.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(data / 'library.db'))
        conn.execute('CREATE TABLE t (x TEXT)')
        conn.commit()
        conn.close()
        return data

    def test_destination_is_inside_the_backups_folder(self, tmp_path):
        data = self._data_dir(tmp_path)
        dest = backup_destination(data)
        assert dest.parent == data / 'backups'
        assert dest.parent.is_dir()
        assert dest.name.startswith('st-explorer-')
        assert dest.suffix == '.zip'

    def test_destination_is_unique_within_a_second(self, tmp_path):
        data = self._data_dir(tmp_path)
        first = backup_destination(data)
        first.parent.mkdir(parents=True, exist_ok=True)
        first.touch()
        second = backup_destination(data)
        assert first != second

    def test_rotation_keeps_the_newest_and_spares_foreign_files(self, tmp_path):
        data = self._data_dir(tmp_path)
        backups = data / 'backups'
        backups.mkdir(parents=True, exist_ok=True)

        foreign = backups / 'my-own-backup.zip'
        foreign.write_bytes(b'keep me')
        also_foreign = backups / 'st-explorer-notes.zip'
        also_foreign.write_bytes(b'keep me too')

        first = run_scheduled_backup(data_dir=data, keep=2)
        assert first is not None
        assert (data / 'backups').is_dir()

        # Two older automatic backups (older name *and* older mtime).
        old = []
        for stamp in ('20200101-000000', '20200101-000001'):
            path = backups / f'st-explorer-{stamp}.zip'
            path.write_bytes(b'old')
            old_time = time.time() - 3600
            os.utime(path, (old_time, old_time))
            old.append(path)

        second = run_scheduled_backup(data_dir=data, keep=2)
        assert second is not None

        automatic = sorted(p for p in backups.iterdir() if AUTO_BACKUP_RE.match(p.name))
        assert len(automatic) == 2
        assert not old[0].exists()
        assert not old[1].exists()
        # The user's own files are untouched.
        assert foreign.read_bytes() == b'keep me'
        assert also_foreign.read_bytes() == b'keep me too'

    def test_failure_returns_none_instead_of_raising(self, tmp_path):
        empty = tmp_path / 'empty'
        empty.mkdir()
        # No database: the backup fails, but a scheduled run must not crash.
        assert run_scheduled_backup(data_dir=empty) is None


# ---------------------------------------------------------------------------
# 7. Database snapshots
# ---------------------------------------------------------------------------

class TestSnapshotDatabase:
    def test_snapshot_is_a_consistent_copy(self, tmp_path):
        data = tmp_path / 'data'
        data.mkdir()
        conn = sqlite3.connect(str(data / 'library.db'))
        conn.execute('CREATE TABLE t (x TEXT)')
        conn.execute("INSERT INTO t VALUES ('row')")
        conn.commit()
        conn.close()

        path = snapshot_database(data_dir=data, label='manual')
        assert path is not None
        assert path.exists()
        assert path.parent == data / 'snapshots'
        assert path.name.startswith('manual-')
        assert path.suffix == '.db'

        conn = sqlite3.connect(str(path))
        assert conn.execute('SELECT x FROM t').fetchone()[0] == 'row'
        conn.close()

    def test_snapshot_is_encrypted_when_the_vault_is_active(self, tmp_path, vault_on):
        from src import vault

        data = tmp_path / 'data'
        data.mkdir()
        conn = sqlite3.connect(str(data / 'library.db'))
        conn.execute('CREATE TABLE t (x TEXT)')
        conn.execute("INSERT INTO t VALUES ('secret-row')")
        conn.commit()
        conn.close()

        path = snapshot_database(data_dir=data, label='pre-restore')
        assert path is not None
        raw = path.read_bytes()
        assert raw.startswith(vault.MAGIC_V2)
        assert b'secret-row' not in raw
        assert vault.read_bytes(path).startswith(SQLITE_HEADER)

    def test_missing_database_returns_none(self, tmp_path):
        data = tmp_path / 'data'
        data.mkdir()
        assert snapshot_database(data_dir=data) is None

    def test_locked_vault_does_not_write_a_plaintext_snapshot(self, tmp_path):
        from src import vault

        data = tmp_path / 'data'
        data.mkdir()
        conn = sqlite3.connect(str(data / 'library.db'))
        conn.execute('CREATE TABLE t (x TEXT)')
        conn.execute("INSERT INTO t VALUES ('secret-row')")
        conn.commit()
        conn.close()

        v = vault.Vault(root=data)
        vault.set_vault(v)
        v.enable('password')
        v.lock()
        try:
            assert snapshot_database(data_dir=data) is None
            written = list((data / 'snapshots').glob('*.db')) if (data / 'snapshots').is_dir() else []
            assert written == []
        finally:
            vault.set_vault(None)

    def test_label_cannot_escape_the_snapshots_folder(self, tmp_path):
        data = tmp_path / 'data'
        data.mkdir()
        conn = sqlite3.connect(str(data / 'library.db'))
        conn.execute('CREATE TABLE t (x TEXT)')
        conn.commit()
        conn.close()

        path = snapshot_database(data_dir=data, label='../../evil')
        assert path is not None
        assert path.parent == data / 'snapshots'
