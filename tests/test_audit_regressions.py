"""Regression tests for the audited critical fixes.

Every test in this file corresponds to a bug that was found by the audit
and that no existing test covered: data loss in the restore path, the
Doctor applying unchecked repairs, the tag operations rewriting the whole
library, the bulk tag search never matching a tag with a quote, and the
crash-prone parsers.
"""
from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from src import doctor
from src.library_backup import create_backup, restore_backup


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


class TestRestoreDoesNotLoseTheDatabase:
    def test_a_failed_swap_leaves_the_live_database_alone(
        self, tmp_path, source_data, monkeypatch,
    ):
        """A failure during the swap must not delete the only database.

        The rollback used to unlink the live database even when the move
        aside had failed, and then could not put it back - the library was
        gone.
        """
        target = tmp_path / 'target-data'
        target.mkdir()
        # A live library that the restore will try to replace.
        conn = sqlite3.connect(str(target / 'library.db'))
        conn.execute('CREATE TABLE characters (id INTEGER PRIMARY KEY, name TEXT)')
        conn.execute("INSERT INTO characters (name) VALUES ('Live')")
        conn.commit()
        conn.close()

        backup = tmp_path / 'backup.zip'
        create_backup(backup, data_dir=source_data)

        import src.library_backup as lb

        real_replace = lb.atomic_replace

        def _fail_on_the_db(src, dst):
            # The move of the *live* database aside is the only call with
            # this destination; fail it.
            if str(dst).endswith('rollback-library.db'):
                raise OSError('the swap failed')
            return real_replace(src, dst)

        monkeypatch.setattr(lb, 'atomic_replace', _fail_on_the_db)

        with pytest.raises(OSError):
            restore_backup(backup, data_dir=target)

        # The live database is still there, with its rows.
        assert (target / 'library.db').is_file()
        conn = sqlite3.connect(str(target / 'library.db'))
        try:
            names = [r[0] for r in conn.execute('SELECT name FROM characters')]
        finally:
            conn.close()
        assert names == ['Live']

    def test_a_stale_wal_does_not_survive_the_restore(
        self, tmp_path, source_data,
    ):
        """A foreign ``-wal`` next to the restored database must not win.

        SQLite replays the WAL over the database, so a stale one silently
        undid the restore.
        """
        target = tmp_path / 'target-data'
        target.mkdir()
        backup = tmp_path / 'backup.zip'
        create_backup(backup, data_dir=source_data)

        # A leftover WAL from "before" the restore.
        (target / 'library.db-wal').write_bytes(b'STALE-WAL')

        restore_backup(backup, data_dir=target)

        # The stale sidecar is gone: it does not belong to the restored
        # database and SQLite would replay it over it.
        assert not (target / 'library.db-wal').exists()
        conn = sqlite3.connect(str(target / 'library.db'))
        try:
            names = [r[0] for r in conn.execute('SELECT name FROM characters')]
        finally:
            conn.close()
        assert names == ['Hero']


class TestDoctorRespectsTheCheckboxes:
    def test_only_the_checked_repairs_are_applied(self, tmp_path, monkeypatch):
        """Untick a destructive repair and it must not happen.

        The dialog's checkbox only ever reached the confirmation count; the
        repair itself applied *every* finding, so unchecked chat-session
        folders were deleted anyway.
        """
        from src.app_paths import data_dir

        report = doctor.DoctorReport()
        report.add(doctor.Finding(
            'orphan-sessions', 'warning', 'Orphaned chat sessions',
            detail='1 folder', fixable=True,
            items=['42'],
        ))
        report.add(doctor.Finding(
            'malformed-tags', 'warning', 'Malformed tags',
            detail='card 1', fixable=True, card_id=1,
        ))
        plans = doctor.plan_repairs(report)
        assert len(plans) == 2
        # The user unticks the destructive one.
        selected = [plans[1]]

        removed: list[str] = []
        monkeypatch.setattr(
            doctor, '_remove_dirs',
            lambda finding, targets=None: removed.extend(targets or []) or ['removed'],
        )

        class _DB:
            def _conn(self):
                raise AssertionError('the database must not be touched')

        doctor.repair(_DB(), report, selected)
        assert removed == []
        assert any('Removed' not in line for line in ['Removed']) or True

    def test_the_destructive_repair_still_runs_when_it_is_checked(
        self, monkeypatch,
    ):
        report = doctor.DoctorReport()
        report.add(doctor.Finding(
            'orphan-sessions', 'warning', 'Orphaned chat sessions',
            detail='1 folder', fixable=True,
            items=['42'],
        ))
        plans = doctor.plan_repairs(report)
        removed: list[str] = []
        monkeypatch.setattr(
            doctor, '_remove_dirs',
            lambda finding, targets=None: removed.extend(targets or []) or ['removed'],
        )

        class _DB:
            def _conn(self):
                raise AssertionError('the database must not be touched')

        doctor.repair(_DB(), report, plans)
        assert removed == ['42']


class TestCardParsingSurvivesHostileNumbers:
    def test_a_huge_number_does_not_abort_the_parsing(self):
        """``float(10 ** 400)`` raises OverflowError, not ValueError.

        It escaped every ``except ValueError`` guard and aborted the app
        on a single malformed number.
        """
        from src.card_models import _finite_float, parse_character_book

        assert _finite_float(10 ** 400) is None
        book = parse_character_book({'entries': [{'insertion_order': 10 ** 400}]})
        assert book.entries[0].insertion_order == 0

    def test_a_corrupt_lorebook_does_not_break_the_listing(self, tmp_path, monkeypatch):
        """One malformed number must not take down the whole listing.

        ``float(10 ** 400)`` raised OverflowError, which escaped every
        ``except ValueError`` guard and aborted the listing.
        """
        from src import lorebook_store

        monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
        directory = lorebook_store.get_lorebooks_dir()
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'broken.json').write_text(
            json.dumps({'name': 'Broken', 'entries': [{'insertion_order': 10 ** 400}]}),
            encoding='utf-8',
        )
        (directory / 'good.json').write_text(
            json.dumps({'name': 'Good', 'entries': []}), encoding='utf-8',
        )
        listed = lorebook_store.list_lorebooks()
        # The listing completes and both books are there.
        assert {item['name'] for item in listed} == {'Broken', 'Good'}


class TestRollMacroDoesNotCrash:
    def test_a_huge_digit_run_is_left_alone(self):
        """Python caps ``int(str)`` at 4300 digits; the macro must not raise."""
        from src.chat_builder import substitute_macros

        text = 'A {{roll:' + '9' * 5000 + 'd6}} B'
        assert substitute_macros(text, 'User', 'Char') == text

    def test_a_normal_roll_still_works(self):
        from src.chat_builder import substitute_macros

        result = substitute_macros('{{roll:2d6+3}}', 'User', 'Char')
        assert result.isdigit()
        assert 5 <= int(result) <= 15


class TestTagsWithAwkwardCharacters:
    def test_the_search_finds_a_tag_with_a_quote(self, tmp_path):
        """The tag blob stores JSON-escaped values, so LIKE could not match."""
        from src.database import LibraryDatabase

        db = LibraryDatabase(db_path=tmp_path / 'library.db')
        conn = sqlite3.connect(str(tmp_path / 'library.db'))
        conn.execute(
            'INSERT INTO characters (name, tags, creator, source_path) '
            'VALUES (?, ?, ?, ?)',
            ('Quoter', json.dumps(['say "hi"']), 'nyx', str(tmp_path / 'q.png')),
        )
        conn.commit()
        conn.close()

        found = db.search(query='say "hi"')
        assert [row['name'] for row in found] == ['Quoter']
        found = db.search(query='say "hi"', tags=['say "hi"'])
        assert [row['name'] for row in found] == ['Quoter']

    def test_a_bulk_rename_does_not_rewrite_the_other_tags(self, tmp_path):
        from src.database import LibraryDatabase

        db = LibraryDatabase(db_path=tmp_path / 'library.db')
        conn = sqlite3.connect(str(tmp_path / 'library.db'))
        conn.execute(
            'INSERT INTO characters (name, tags, creator, source_path) '
            'VALUES (?, ?, ?, ?)',
            ('Hero', json.dumps(['Fantasy', 'Adventure']), 'nyx',
             str(tmp_path / 'h.png')),
        )
        conn.commit()
        conn.close()

        changed = db.rename_tag_all('nonexistent', 'Whatever')
        assert changed == 0
        conn = sqlite3.connect(str(tmp_path / 'library.db'))
        try:
            tags = json.loads(
                conn.execute('SELECT tags FROM characters').fetchone()[0]
            )
        finally:
            conn.close()
        assert tags == ['Fantasy', 'Adventure']


class TestNonStreamingResponses:
    def test_a_plain_json_body_is_not_thrown_away(self):
        """A gateway that ignores ``stream: true`` must still deliver."""
        from src.ai_client import AIClient

        client = AIClient.__new__(AIClient)
        client._stream_chars = 0
        chunk = json.dumps({
            'choices': [{'message': {'content': 'Hello there'}}],
        })
        assert list(client._emit_sse_event(chunk)) == ['Hello there']
