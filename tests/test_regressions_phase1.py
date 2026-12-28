"""Regression tests for the data-integrity fixes (Phase 1).

Each test corresponds to a defect found by review and reproduced before the
fix; the docstring says what used to happen.
"""
from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from src import lorebook_store
from src.card_models import BookEntry, CharacterBook, CharacterCard
from src.card_parser import read_chara_card, write_chara_card_dual
from src.chat_sessions import ChatSessionStore, drop_memories_from
from src.database import LibraryDatabase
from src.library_backup import (
    BACKUP_FORMAT_VERSION,
    BackupError,
    BackupCancelled,
    create_backup,
    read_manifest,
    restore_backup,
)
from src.lorebook_store import book_to_st_world_info, st_world_info_to_book


# ---------------------------------------------------------------------------
# Restore must not destroy directories the archive does not contain
# ---------------------------------------------------------------------------

def _manifest(counts: dict | None = None) -> dict:
    return {
        'app': 'ST Explorer',
        'format_version': BACKUP_FORMAT_VERSION,
        'created': '2024-01-01T00:00:00+00:00',
        'counts': counts or {},
    }


def _make_archive(path: Path, members: dict[str, bytes], counts=None) -> Path:
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('manifest.json', json.dumps(_manifest(counts)))
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_restore_keeps_directories_the_archive_omits(tmp_path: Path):
    """Regression: live dirs were rmtree'd before checking the archive had them.

    A backup missing ``sessions/`` silently deleted every live chat session and
    then reported success with the new database in place.
    """
    data = tmp_path / 'data'
    (data / 'library').mkdir(parents=True)
    (data / 'library' / 'keep.png').write_bytes(b'KEEP')
    (data / 'sessions' / '1').mkdir(parents=True)
    (data / 'sessions' / '1' / 'chat.json').write_text('{}', encoding='utf-8')
    (data / 'lorebooks').mkdir()

    archive = _make_archive(
        tmp_path / 'b.zip',
        {'library.db': b'SQLite format 3\x00BACKUP', 'cards/a.png': b'PNG'},
        {'cards': 1},
    )
    restore_backup(archive, data_dir=data)

    # The archive's cards replaced the library dir...
    assert (data / 'library' / 'a.png').exists()
    # ...but the omitted sessions survived.
    assert (data / 'sessions' / '1' / 'chat.json').exists()
    assert (data / 'lorebooks').exists()


def test_restore_cancelled_before_swap_changes_nothing(tmp_path: Path):
    """Cancellation during validation must leave the library untouched."""
    data = tmp_path / 'data'
    (data / 'library').mkdir(parents=True)
    (data / 'library' / 'k.png').write_bytes(b'K')
    (data / 'library.db').write_bytes(b'SQLite format 3\x00ORIGINAL')

    archive = _make_archive(
        tmp_path / 'b.zip',
        {'library.db': b'SQLite format 3\x00NEW', 'cards/x.png': b'P'},
    )
    with pytest.raises(BackupCancelled):
        restore_backup(archive, data_dir=data, progress_cb=lambda f, m: f < 0.5)

    assert (data / 'library' / 'k.png').exists()
    assert not (data / 'library' / 'x.png').exists()
    assert (data / 'library.db').read_bytes() == b'SQLite format 3\x00ORIGINAL'


def test_read_manifest_rejects_non_numeric_format_version(tmp_path: Path):
    """Regression: a string format_version raised a raw TypeError."""
    archive = tmp_path / 'b.zip'
    with zipfile.ZipFile(archive, 'w') as zf:
        zf.writestr('manifest.json', json.dumps({
            'app': 'ST Explorer', 'format_version': 'not-a-number',
        }))
        zf.writestr('library.db', b'SQLite format 3\x00')
    with pytest.raises(BackupError, match='bad format_version'):
        read_manifest(archive)


def test_backup_temp_name_does_not_clobber_the_dated_name(tmp_path: Path):
    """Regression: with_suffix() replaced '.01', so two runs collided."""
    from src.database import LibraryDatabase

    LibraryDatabase(db_path=str(tmp_path / 'library.db'))
    dest = tmp_path / 'backup.2024.01'
    create_backup(dest, data_dir=tmp_path)
    assert dest.exists(), 'the real archive must exist'
    assert not (tmp_path / 'backup.2024.tmp').exists()


def test_backup_refuses_when_wal_checkpoint_is_busy(tmp_path: Path, monkeypatch):
    """A busy checkpoint means committed rows still live in the -wal file."""
    from src import library_backup
    from src.database import LibraryDatabase

    LibraryDatabase(db_path=str(tmp_path / 'library.db'))

    def busy_checkpoint(_db_path, required=False):
        # Pretend another connection held the WAL: the old code logged and
        # continued, producing an archive missing every WAL-resident commit.
        raise library_backup.BackupError('database is busy')

    monkeypatch.setattr(library_backup, '_checkpoint_wal', busy_checkpoint)
    with pytest.raises(library_backup.BackupError):
        create_backup(tmp_path / 'out.zip', data_dir=tmp_path)


# ---------------------------------------------------------------------------
# Lorebook sync: uid collisions and ST position values
# ---------------------------------------------------------------------------

def test_book_to_st_preserves_every_entry_when_uids_collide():
    """Regression: the uid fell back to the list index and entries vanished.

    Inserting a new entry at the top of an ST-pulled book gave it index 0,
    colliding with the real uid 0; the dict assignment then silently dropped it.
    """
    raw = {'entries': {
        '0': {'uid': 0, 'key': ['a'], 'content': 'A', 'position': 0},
        '5': {'uid': 5, 'key': ['b'], 'content': 'B', 'position': 1},
    }}
    book = st_world_info_to_book(raw)
    book.entries.insert(0, BookEntry(name='NEW', keys=['new'], content='N'))

    out = book_to_st_world_info(book)['entries']
    assert len(out) == 3, 'no entry may be dropped'
    assert sorted(int(k) for k in out) == [0, 1, 5]
    comments = sorted(v['comment'] for v in out.values())
    assert 'NEW' in comments


def test_book_to_st_reassigns_an_explicit_duplicate_uid():
    book = st_world_info_to_book({'entries': {
        '0': {'uid': 0, 'key': ['a'], 'content': 'A'},
    }})
    book.entries.append(BookEntry(name='DUP', keys=['d'], content='D',
                                  extensions={'uid': 0}))
    out = book_to_st_world_info(book)['entries']
    assert len(out) == 2
    assert sorted(v['comment'] for v in out.values()) == ['', 'DUP']


@pytest.mark.parametrize('st_position, expected', [
    (0, 0), (1, 1), (2, 2), (3, 3), (4, 4),
])
def test_extended_st_positions_round_trip(st_position, expected):
    """Regression: positions 2/3/4 collapsed to before_char, then to 0.

    Any pull-then-push of an ST lorebook rewrote every entry's insertion point.
    """
    raw = {'entries': {'0': {'uid': 0, 'key': ['k'], 'content': 'c',
                             'position': st_position}}}
    book = st_world_info_to_book(raw)
    out = book_to_st_world_info(book)['entries']
    assert out['0']['position'] == expected


def test_lorebook_conversion_is_idempotent():
    raw = {'entries': {
        '0': {'uid': 0, 'key': ['a'], 'content': 'A', 'position': 3},
        '7': {'uid': 7, 'key': ['b'], 'content': 'B', 'position': 4},
    }}
    once = book_to_st_world_info(st_world_info_to_book(raw))['entries']
    twice = book_to_st_world_info(st_world_info_to_book({'entries': once}))['entries']
    assert sorted(once, key=int) == sorted(twice, key=int)
    assert [e['position'] for e in once.values()] == [e['position'] for e in twice.values()]


def test_delete_lorebook_clears_its_sync_baseline():
    """Regression: the baseline survived, so the state file grew forever."""
    from src.lorebook_sync import forget_pair, load_sync_state

    book = CharacterBook(name='Doomed')
    lorebook_store.save_lorebook('doomed.json', book)
    forget_pair('doomed.json')
    assert 'doomed.json' not in load_sync_state()

    assert lorebook_store.delete_lorebook('doomed.json')
    assert 'doomed.json' not in load_sync_state()


# ---------------------------------------------------------------------------
# Tag handling: non-string values and non-ASCII matching
# ---------------------------------------------------------------------------

@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    database = LibraryDatabase(db_path=str(tmp_path / 'library.db'))
    yield database


def _insert(db, name, tags, creator='ann', spec='2.0', date='2024-01-01'):
    with db._conn() as conn:
        conn.execute(
            'INSERT INTO characters (name, creator, spec_version, tags, '
            'source_path, date_added) VALUES (?,?,?,?,?,?)',
            (name, creator, spec, json.dumps(tags, ensure_ascii=False),
             f'/x/{name}.png', date),
        )


def test_tag_views_survive_non_string_tags(db):
    """Regression: normalize_tag(1) raised AttributeError library-wide.

    One third-party card with ``"tags": [1, 2]`` broke the tag filter dialog
    and the tag manager for every card.
    """
    _insert(db, 'a', [1, 2, 'ok', None])
    assert db.get_all_tags() == ['1', '2', 'ok']
    assert db.get_tag_counts()['ok'] == 1


@pytest.mark.parametrize('stored, queried', [
    ('École', 'école'),      # non-ASCII: SQLite LIKE only folds ASCII
    ('Fantasy', 'fantasy'),  # ASCII case
])
def test_tag_filter_matches_regardless_of_case_and_script(db, stored, queried):
    _insert(db, 'a', [stored])
    assert [r['name'] for r in db.search(tags=[queried])] == ['a']


def test_tag_filter_matches_tags_containing_quotes_and_percent(db):
    """Regression: substring matching on the raw JSON blob missed escaped
    quotes, so such a tag could never be found."""
    tricky = ['say "hi"', '100%', 'a_b', 'back\\slash']
    _insert(db, 'a', tricky)
    for tag in tricky:
        assert [r['name'] for r in db.search(tags=[tag])] == ['a'], tag


def test_tag_filter_still_requires_a_full_element_match(db):
    """A partial tag must not match: 'test' must not match 'testing'."""
    _insert(db, 'a', ['testing'])
    assert db.search(tags=['test']) == []


# ---------------------------------------------------------------------------
# Stats aggregations
# ---------------------------------------------------------------------------

def test_unknown_creator_counts_are_merged(db):
    """Regression: GROUP BY the raw column made NULL and '' two 'Unknown'
    rows, so the creator chart showed Unknown twice."""
    _insert(db, 'a', [], creator='')
    _insert(db, 'b', [], creator='ann')
    with db._conn() as conn:
        # Exercise a genuine SQL NULL alongside the empty string.
        conn.execute("UPDATE characters SET creator = NULL WHERE name = 'b'")

    rows = db.get_creator_counts()
    assert rows == [('Unknown', 2)]


def test_unknown_spec_version_counts_are_merged(db):
    _insert(db, 'a', [], spec='')
    with db._conn() as conn:
        conn.execute("UPDATE characters SET spec_version = NULL WHERE name = 'a'")
    _insert(db, 'b', [], spec='2.0')
    assert db.get_spec_version_counts() == {'2.0': 1, 'Unknown': 1}


def test_cards_per_week_never_yields_a_none_key(db):
    with db._conn() as conn:
        conn.execute(
            'INSERT INTO characters (name, source_path, date_added) '
            "VALUES ('x', '/x.png', 'not-a-date')"
        )
    weeks = db.get_cards_per_week()
    assert weeks and all(w is not None for w, _ in weeks)


# ---------------------------------------------------------------------------
# Card parsing
# ---------------------------------------------------------------------------

def _inject_text_chunk(png: Path, keyword: str, payload: bytes) -> None:
    import struct
    import zlib

    raw = png.read_bytes()
    data = keyword.encode('latin-1') + b'\x00' + payload
    crc = zlib.crc32(b'tEXt' + data) & 0xFFFFFFFF
    chunk = struct.pack('>I', len(data)) + b'tEXt' + data + struct.pack('>I', crc)
    iend = raw.rfind(b'IEND') - 4
    png.write_bytes(raw[:iend] + chunk + raw[iend:])


def test_read_card_survives_non_ascii_bytes_in_the_chunk(tmp_png: Path):
    """Regression: base64.b64decode(str) raised a plain ValueError on a byte
    above 0x7f, aborting a whole batch import."""
    _inject_text_chunk(tmp_png, 'chara', b'QUJD\xff\xfeZZ')
    assert read_chara_card(tmp_png) is None      # no exception escapes


def test_read_card_rejects_a_json_array_payload(tmp_png: Path):
    """Regression: a list payload produced a blank nameless library entry."""
    import base64

    payload = base64.b64encode(b'[1,2,3]')
    _inject_text_chunk(tmp_png, 'chara', payload)
    assert read_chara_card(tmp_png) is None


def test_read_card_rejects_a_json_null_payload(tmp_png: Path):
    import base64

    _inject_text_chunk(tmp_png, 'chara', base64.b64encode(b'null'))
    assert read_chara_card(tmp_png) is None


# ---------------------------------------------------------------------------
# Chat sessions
# ---------------------------------------------------------------------------

def test_session_listing_survives_a_non_utf8_file(tmp_path: Path):
    """Regression: UnicodeDecodeError is a ValueError, not an OSError, so one
    bad file hid every session for that card."""
    store = ChatSessionStore(tmp_path / 'sessions')
    char_dir = tmp_path / 'sessions' / '1'
    char_dir.mkdir(parents=True)
    (char_dir / 'bad.json').write_bytes(b'\xff\xfe not utf8')
    (char_dir / 'good.json').write_text(
        json.dumps({'id': 'good', 'title': 'ok', 'messages': []}), encoding='utf-8',
    )
    assert [s['id'] for s in store.list_sessions(1)] == ['good']


def test_session_listing_survives_a_non_numeric_end_index(tmp_path: Path):
    store = ChatSessionStore(tmp_path / 'sessions')
    char_dir = tmp_path / 'sessions' / '1'
    char_dir.mkdir(parents=True)
    (char_dir / 's.json').write_text(json.dumps({
        'id': 's', 'title': 't', 'messages': [],
        'memories': [{'content': 'm', 'end_index': 'abc'}],
    }), encoding='utf-8')
    sessions = store.list_sessions(1)
    assert sessions[0]['memory_count'] == 1


def test_bad_end_index_is_treated_as_a_manual_memory():
    """An unparsable end_index must not drop the entry on the next delete."""
    kept = drop_memories_from([{'content': 'm', 'end_index': 'abc'}], 5)
    assert [m['content'] for m in kept] == ['m']


def test_valid_end_index_is_still_honoured():
    assert drop_memories_from([{'content': 'm', 'end_index': 7}], 5) == []


# ---------------------------------------------------------------------------
# V1 cards lost every non-required field on the first open
# ---------------------------------------------------------------------------

def test_v1_card_retains_all_its_fields():
    """Regression: only 9 of the fields were read, so opening and saving a V1
    card destroyed creator_notes, system_prompt, alternate_greetings, fav,
    extensions and its character book."""
    v1 = {
        'name': 'V1', 'description': 'd',
        'creator_notes': 'MY NOTES', 'system_prompt': 'SYS',
        'post_history_instructions': 'PHI',
        'alternate_greetings': ['hey', 'yo'], 'character_version': '9.9',
        'fav': True, 'extensions': {'foo': 'bar'},
        'character_book': {'name': 'book', 'entries': []},
        'talkativeness': 0.9,
    }
    card = CharacterCard.from_spec_dict(v1)
    assert card.spec == 'chara_card_v1'
    assert card.creator_notes == 'MY NOTES'
    assert card.system_prompt == 'SYS'
    assert card.post_history_instructions == 'PHI'
    assert card.alternate_greetings == ['hey', 'yo']
    assert card.character_version == '9.9'
    assert card.fav is True
    assert card.extensions['foo'] == 'bar'
    assert card.character_book == {'name': 'book', 'entries': []}
    assert card.talkativeness == 0.9

    # And the values survive a save/reload cycle.
    again = CharacterCard.from_spec_dict(card.to_spec_dict())
    assert again.alternate_greetings == ['hey', 'yo']
    assert again.creator_notes == 'MY NOTES'


def test_single_keyword_write_replaces_a_ccv3_chunk(tmp_png: Path, card_data_v2):
    """Regression: writing only the 'chara' keyword left a stale 'ccv3' chunk,
    which read_chara_card prefers - so the write silently did nothing."""
    from src.card_parser import extract_chunks, write_chara_card

    write_chara_card_dual(tmp_png, tmp_png, card_data_v2)
    edited = dict(card_data_v2)
    edited['data'] = {**card_data_v2['data'], 'name': 'EDITED'}
    write_chara_card(tmp_png, tmp_png, edited, keyword='chara')

    keywords = [
        c['data'].split(b'\x00', 1)[0].decode()
        for c in extract_chunks(tmp_png.read_bytes()) if c['name'] == 'tEXt'
    ]
    assert 'ccv3' not in keywords
    assert read_chara_card(tmp_png)['data']['name'] == 'EDITED'


def test_text_chunks_are_written_before_the_image_data(tmp_png: Path, card_data_v2):
    """PNG requires tEXt before IDAT; SillyTavern writes them there too."""
    from src.card_parser import encode_chunks, extract_chunks

    write_chara_card_dual(tmp_png, tmp_png, card_data_v2)
    order = [c['name'] for c in extract_chunks(tmp_png.read_bytes())]
    assert order.index('tEXt') < order.index('IDAT')


def test_v3_only_keys_do_not_leak_into_the_legacy_chunk(tmp_png: Path):
    import base64

    payload = {
        'spec': 'chara_card_v3', 'spec_version': '3.0',
        'data': {'name': 'X'},
        'assets': [{'type': 'avatar', 'id': 'a'}],
    }
    write_chara_card_dual(tmp_png, tmp_png, payload)

    from src.card_parser import extract_chunks
    by_keyword = {}
    for chunk in extract_chunks(tmp_png.read_bytes()):
        if chunk['name'] == 'tEXt':
            kw, text = chunk['data'].split(b'\x00', 1)
            by_keyword[kw.decode()] = json.loads(base64.b64decode(text))
    assert 'assets' in by_keyword['ccv3']
    assert 'assets' not in by_keyword['chara']


def test_card_with_a_lone_surrogate_can_be_written(tmp_png: Path):
    """Regression: ensure_ascii=False raised UnicodeEncodeError on save, so
    such a card could never be written back."""
    payload = {'spec': 'chara_card_v2', 'data': {'name': '\ud800bad'}}
    write_chara_card_dual(tmp_png, tmp_png, payload)
    assert read_chara_card(tmp_png)['data']['name'] == '\ud800bad'


def test_non_finite_numbers_never_reach_the_written_json():
    """NaN/Infinity are accepted by json.loads but rejected by every strict
    parser, which would make the card unreadable to SillyTavern."""
    card = CharacterCard(name='X', talkativeness=float('nan'))
    blob = json.dumps(card.to_spec_dict())
    assert 'NaN' not in blob and 'Infinity' not in blob
    json.loads(blob, parse_constant=_reject_constant)


def _reject_constant(name):  # pragma: no cover - only runs on failure
    raise AssertionError(f'non-standard JSON constant in output: {name}')


def test_replace_card_image_preserves_the_source_colour_mode(tmp_path: Path):
    """Regression: a blanket convert('RGBA') inflated every image to 8-bit."""
    from src.card_parser import replace_card_image

    card = tmp_path / 'card.png'
    Image.new('RGBA', (16, 16), (5, 6, 7, 255)).save(card, 'PNG')
    write_chara_card_dual(card, card, {'spec': 'chara_card_v2', 'data': {'name': 'A'}})
    grey = tmp_path / 'grey.png'
    Image.new('L', (16, 16), 128).save(grey, 'PNG')

    replace_card_image(card, grey, card)
    with Image.open(card) as img:
        assert img.mode == 'L'


def test_deleting_a_card_removes_its_chat_sessions(db: LibraryDatabase, tmp_path: Path):
    """Regression: sessions/<card_id>/ was never cleaned up, so it grew without
    bound and was archived into every backup."""
    src = tmp_path / 'library' / 'x_aaaaaaaa.png'
    src.parent.mkdir(parents=True)
    Image.new('RGB', (8, 8), (1, 2, 3)).save(src, 'PNG')
    card = CharacterCard(name='X')
    card.source_path = str(src)
    write_chara_card_dual(src, src, card.to_spec_dict())
    card_id = db.add_card(card)

    sessions = tmp_path / 'sessions' / str(card_id)
    sessions.mkdir(parents=True)
    (sessions / 's.json').write_text('{}', encoding='utf-8')

    db.remove_card(card_id, delete_files=True)
    assert not sessions.exists()