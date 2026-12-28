"""Regression tests for the security and data-loss fixes."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import ai_client, card_parser, doctor, gallery_store, image_safety, safe_json
from src.card_models import CharacterCard
from src.database import LibraryDatabase


# --------------------------------------------------------------------------
# RecursionError no longer escapes the JSON guards (#6)
# --------------------------------------------------------------------------

DEEP_JSON = '[' * 5000 + ']' * 5000


def test_deeply_nested_json_is_rejected_not_crashed():
    with pytest.raises(ValueError):
        safe_json.loads_safe(DEEP_JSON)


def test_deeply_nested_card_json_does_not_raise_recursion_error(tmp_path):
    """A crafted card must not escape as RecursionError (an unhandled slot
    exception aborts the whole PyQt6 process)."""
    path = tmp_path / 'evil.json'
    path.write_text(DEEP_JSON, encoding='utf-8')
    assert card_parser.read_card_data(path) is None


def test_deeply_nested_card_json_with_a_name_is_rejected(tmp_path):
    payload = '{"name": "x", "data": ' + DEEP_JSON + '}'
    path = tmp_path / 'evil2.json'
    path.write_text(payload, encoding='utf-8')
    assert card_parser.read_card_data(path) is None


def test_safe_json_accepts_normal_documents():
    assert safe_json.loads_safe('{"a": 1}') == {'a': 1}
    assert safe_json.loads_safe(b'[1, 2, 3]') == [1, 2, 3]
    assert safe_json.loads_safe_or_none('{oops', default={}) == {}


def test_safe_json_depth_guard_is_bounded():
    deep = '[' * 1000 + ']' * 1000
    with pytest.raises(ValueError):
        safe_json.loads_safe(deep, max_depth=10)


# --------------------------------------------------------------------------
# Pillow CVE-2026-137940 (ImageMath integer overflow, DoS)
# --------------------------------------------------------------------------

def test_pillow_imagemath_is_never_imported():
    """Pillow < 13.1.0 has CVE-2026-137940: an integer overflow in the
    ImageMath division/modulo operators crashes the process (denial of
    service).

    No fixed release is on PyPI yet, so the app must not touch
    ``PIL.ImageMath`` at all.  This guard fails the build if a future
    change starts using it while the dependency is still unfixed -
    revisit once Pillow >= 13.1.0 is published and pinned in
    requirements.txt.
    """
    import re

    root = Path(__file__).resolve().parents[1]
    pattern = re.compile(r'\bImageMath\b')
    offenders: list[Path] = []
    candidates = [root / 'main.py', root / 'src']
    for base in candidates:
        files = [base] if base.is_file() else sorted(base.rglob('*.py'))
        for py in files:
            text = py.read_text(encoding='utf-8', errors='replace')
            if pattern.search(text):
                offenders.append(py.relative_to(root))
    assert offenders == [], (
        f'Pillow is vulnerable to CVE-2026-137940 (no fixed release yet) '
        f'and these files import PIL.ImageMath: {offenders}'
    )


# --------------------------------------------------------------------------
# Image decompression bombs (#7)
# --------------------------------------------------------------------------

def test_image_size_limit_rejects_an_oversized_image():
    with pytest.raises(image_safety.ImageTooLargeError):
        image_safety.check_size(10_000, 10_000, limit=40_000_000)


def test_image_size_limit_allows_a_normal_image():
    image_safety.check_size(1024, 1024, limit=40_000_000)


def test_pillow_ceiling_is_aligned_with_ours():
    from PIL import Image
    assert Image.MAX_IMAGE_PIXELS == image_safety.max_image_pixels()


def test_open_checked_refuses_an_oversized_png(tmp_path, monkeypatch):
    from PIL import Image
    monkeypatch.setenv('ST_EXPLORER_MAX_IMAGE_PIXELS', '1000')
    image_safety.apply_limits()
    try:
        path = tmp_path / 'big.png'
        Image.new('RGB', (100, 100), 'red').save(path)
        with pytest.raises(image_safety.ImageTooLargeError):
            image_safety.open_checked(path)
    finally:
        monkeypatch.delenv('ST_EXPLORER_MAX_IMAGE_PIXELS', raising=False)
        image_safety.apply_limits()


# --------------------------------------------------------------------------
# Arbitrary file read through a card-controlled asset uri (#2)
# --------------------------------------------------------------------------

def test_asset_uri_cannot_escape_the_card_folder(tmp_path):
    secret = tmp_path / 'secret.txt'
    secret.write_text('TOP SECRET', encoding='utf-8')
    card_dir = tmp_path / 'library'
    card_dir.mkdir()
    resolved = gallery_store.resolve_asset_path(
        {'uri': str(secret).replace('\\', '/')}, card_dir, None, '',
    )
    assert resolved is None


def test_asset_uri_cannot_read_a_windows_system_file(tmp_path):
    card_dir = tmp_path / 'library'
    card_dir.mkdir()
    resolved = gallery_store.resolve_asset_path(
        {'uri': 'C:/Windows/win.ini'}, card_dir, None, '',
    )
    assert resolved is None


def test_asset_name_cannot_traverse_out_of_the_card_folder(tmp_path):
    outside = tmp_path / 'outside.png'
    outside.write_bytes(b'\x89PNG\r\n\x1a\n')
    card_dir = tmp_path / 'library'
    card_dir.mkdir()
    resolved = gallery_store.resolve_asset_path(
        {'name': '../outside', 'ext': 'png'}, card_dir, None, '',
    )
    assert resolved is None


def test_a_legitimate_asset_still_resolves(tmp_path):
    card_dir = tmp_path / 'library'
    card_dir.mkdir()
    (card_dir / 'assets').mkdir()
    (card_dir / 'assets' / 'bg.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    resolved = gallery_store.resolve_asset_path(
        {'uri': 'bg.png', 'ext': 'png'}, card_dir, None, '',
    )
    assert resolved is not None
    assert resolved.name == 'bg.png'


# --------------------------------------------------------------------------
# API key redaction (#3)
# --------------------------------------------------------------------------

SECRET = 'gsk_9xYzAbCdEf0123456789ABCDEFGHIJKLMNOP'


@pytest.mark.parametrize('template', [
    'Invalid API key provided: {key}',
    'Incorrect API key provided: {key}',
    'Your key {key} is invalid',
    'api_key={key}',
    'the value {key} was rejected',
])
def test_redaction_removes_a_server_echoed_key(template):
    assert SECRET not in ai_client.redact_secrets(template.format(key=SECRET))


def test_redaction_removes_a_literal_secret_it_is_told_about():
    text = f'some opaque failure mentioning {SECRET}'
    assert SECRET not in ai_client.redact_secrets(text, [SECRET])


def test_client_redaction_uses_its_own_key():
    preset = ai_client.APIPreset(
        name='T', base_url='http://localhost', api_key=SECRET, model='m',
    )
    client = ai_client.AIClient(preset)
    assert SECRET not in client._redact(f'Invalid API key provided: {SECRET}')


def test_sse_error_text_is_redacted():
    preset = ai_client.APIPreset(
        name='T', base_url='http://localhost', api_key=SECRET, model='m',
    )
    client = ai_client.AIClient(preset)
    payload = json.dumps({'error': {'message': f'Invalid API key: {SECRET}'}})
    with pytest.raises(RuntimeError) as excinfo:
        list(client._emit_sse_event(payload))
    assert SECRET not in str(excinfo.value)


def test_redaction_keeps_ordinary_words():
    text = 'The model was not found; try another one.'
    assert ai_client.redact_secrets(text) == text


# --------------------------------------------------------------------------
# Doctor: a failed listing must not look like an empty library (#1)
# --------------------------------------------------------------------------

class _BrokenDB:
    """A database whose character listing fails (locked / corrupt)."""

    def get_all(self, *args, **kwargs):
        raise RuntimeError('database is locked')

    def list_all_gallery_images(self, *args, **kwargs):
        return []


def test_doctor_never_deletes_data_when_the_listing_fails(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    home = Path(tmp_path)
    db = LibraryDatabase()
    (home / 'library').mkdir(parents=True, exist_ok=True)
    (home / 'library' / 'Hero.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    card_id = db.add_card(CharacterCard(
        name='Hero', source_path=str(home / 'library' / 'Hero.png'),
    ))
    sessions = home / 'sessions' / str(card_id)
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / 'chat.json').write_text('{}', encoding='utf-8')
    gallery = home / 'gallery' / str(card_id)
    gallery.mkdir(parents=True, exist_ok=True)
    (gallery / 'pic.png').write_bytes(b'\x89PNG\r\n\x1a\n')

    report = doctor.run_all(_BrokenDB())
    assert report.characters_listed is False
    categories = {f.category for f in report.findings}
    assert 'orphan-sessions' not in categories
    assert 'orphan-gallery' not in categories

    doctor.repair(_BrokenDB(), report)
    assert sessions.exists(), 'the chat sessions were deleted!'
    assert gallery.exists(), 'the gallery folder was deleted!'


def test_doctor_repair_refuses_orphan_fixes_without_a_listing():
    report = doctor.DoctorReport(characters_listed=False)
    report.add(doctor.Finding(
        'orphan-sessions', 'warning', 'x', detail='x', fixable=True, items=['1'],
    ))
    applied = doctor.repair(None, report)
    assert applied and 'left alone' in applied[0]


# --------------------------------------------------------------------------
# Doctor: a missing file must not destroy the gallery / chats (#5)
# --------------------------------------------------------------------------

def test_missing_file_repair_keeps_the_gallery_and_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    home = Path(tmp_path)
    db = LibraryDatabase()
    (home / 'library').mkdir(parents=True, exist_ok=True)
    (home / 'library' / 'Ghost.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    card_id = db.add_card(CharacterCard(
        name='Ghost', source_path=str(home / 'library' / 'Ghost.png'),
    ))
    real = Path(db.get_by_id(card_id)['source_path'])
    real.write_bytes(b'\x89PNG\r\n\x1a\n')
    sessions = home / 'sessions' / str(card_id)
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / 'chat.json').write_text('{}', encoding='utf-8')
    gallery = home / 'gallery' / str(card_id)
    gallery.mkdir(parents=True, exist_ok=True)
    (gallery / 'img.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    db.add_gallery_image(card_id, 'img.png')

    real.unlink()
    report = doctor.run_all(db)
    assert 'missing-file' in {f.category for f in report.findings}
    doctor.repair(db, report)

    assert db.get_by_id(card_id) is None, 'the ghost row should be gone'
    assert sessions.exists(), 'the chat sessions were destroyed!'
    assert gallery.exists(), 'the gallery folder was destroyed!'
    assert str(card_id) in doctor.load_preserved_ids()


def test_preserved_data_survives_a_second_doctor_run(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    home = Path(tmp_path)
    db = LibraryDatabase()
    (home / 'library').mkdir(parents=True, exist_ok=True)
    (home / 'library' / 'Ghost.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    card_id = db.add_card(CharacterCard(
        name='Ghost', source_path=str(home / 'library' / 'Ghost.png'),
    ))
    real = Path(db.get_by_id(card_id)['source_path'])
    real.write_bytes(b'\x89PNG\r\n\x1a\n')
    gallery = home / 'gallery' / str(card_id)
    gallery.mkdir(parents=True, exist_ok=True)
    (gallery / 'img.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    real.unlink()

    doctor.repair(db, doctor.run_all(db))
    assert gallery.exists()

    report = doctor.run_all(db)
    doctor.repair(db, report)
    assert gallery.exists(), 'the preserved gallery was deleted on the next run!'


def test_file_status_distinguishes_missing_from_unreachable(tmp_path, monkeypatch):
    path = tmp_path / 'x.txt'
    path.write_text('x', encoding='utf-8')
    assert doctor._file_status(path) == 'ok'
    path.unlink()
    assert doctor._file_status(path) == 'missing'

    def _boom(*args, **kwargs):
        raise PermissionError('denied')
    monkeypatch.setattr(os, 'stat', _boom)
    assert doctor._file_status(tmp_path / 'other') == 'unreachable'
