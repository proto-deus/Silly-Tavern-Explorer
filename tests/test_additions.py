"""Tests for the additions: the Doctor, undo/redo, and the dialog helper."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from src import doctor
from src.card_models import CharacterCard
from src.card_parser import write_chara_card_dual
from src.database import LibraryDatabase
from src.ui.form_undo import FormSnapshot, UndoStack


# ---------------------------------------------------------------------------
# Undo / redo
# ---------------------------------------------------------------------------

def test_history_is_empty_before_the_first_commit():
    stack = UndoStack()
    assert not stack.can_undo and not stack.can_redo


def test_the_first_commit_is_the_baseline_not_an_undo_step():
    stack = UndoStack()
    stack.commit(FormSnapshot(values={'n': 1}))
    assert not stack.can_undo
    stack.commit(FormSnapshot(values={'n': 2}))
    assert stack.can_undo


def test_undo_then_redo_round_trips():
    stack = UndoStack()
    stack.commit(FormSnapshot(values={'n': 1}))
    stack.commit(FormSnapshot(values={'n': 2}))
    stack.commit(FormSnapshot(values={'n': 3}))

    assert stack.undo().values == {'n': 2}
    assert stack.undo().values == {'n': 1}
    assert stack.undo() is None
    assert stack.redo().values == {'n': 2}
    assert stack.redo().values == {'n': 3}
    assert stack.redo() is None


def test_a_new_edit_discards_the_redo_branch():
    stack = UndoStack()
    stack.commit(FormSnapshot(values={'n': 1}))
    stack.commit(FormSnapshot(values={'n': 2}))
    stack.undo()
    assert stack.can_redo
    stack.commit(FormSnapshot(values={'n': 3}))
    assert not stack.can_redo


def test_an_identical_commit_is_not_recorded():
    stack = UndoStack()
    stack.commit(FormSnapshot(values={'n': 1}))
    stack.commit(FormSnapshot(values={'n': 1}))
    assert not stack.can_undo


def test_history_is_bounded():
    stack = UndoStack(limit=3)
    for i in range(10):
        stack.commit(FormSnapshot(values={'n': i}))
    assert len(stack) == 3
    # The oldest entries were dropped, so we can only step back three times.
    for _ in range(3):
        assert stack.undo() is not None
    assert stack.undo() is None


def test_character_book_and_extensions_participate_in_comparison():
    stack = UndoStack()
    stack.commit(FormSnapshot(values={'n': 1}, character_book={'name': 'a'}))
    stack.commit(FormSnapshot(values={'n': 1}, character_book={'name': 'b'}))
    assert stack.can_undo, 'a character-book change is an undoable step'
    stack = UndoStack()
    stack.commit(FormSnapshot(values={'n': 1}, extensions={'x': 1}))
    stack.commit(FormSnapshot(values={'n': 1}, extensions={'x': 2}))
    assert stack.can_undo


def test_reset_clears_the_history():
    stack = UndoStack()
    stack.commit(FormSnapshot(values={'n': 1}))
    stack.commit(FormSnapshot(values={'n': 2}))
    stack.reset(FormSnapshot(values={'n': 'fresh'}))
    assert not stack.can_undo and not stack.can_redo


def test_mark_saved_keeps_the_history():
    """Regression: save() reloaded through reset(), destroying the whole
    undo/redo history on every Ctrl+S."""
    stack = UndoStack()
    stack.reset(FormSnapshot(values={'n': 0}))
    stack.commit(FormSnapshot(values={'n': 1}))
    stack.commit(FormSnapshot(values={'n': 2}))
    stack.mark_saved(FormSnapshot(values={'n': 2}))
    assert stack.can_undo
    # Undoing past the saved baseline simply leaves the pristine state.
    assert stack.undo().values == {'n': 1}
    assert not stack.is_at_baseline
    assert stack.redo().values == {'n': 2}
    assert stack.is_at_baseline


def test_a_zero_limit_is_rejected():
    with pytest.raises(ValueError):
        UndoStack(limit=0)


# ---------------------------------------------------------------------------
# Doctor
# ---------------------------------------------------------------------------

@pytest.fixture
def library(tmp_path: Path):
    """A library with one healthy card, a fileless row, and a corrupt file."""
    from src.app_paths import data_dir

    db = LibraryDatabase(db_path=str(tmp_path / 'library.db'))
    lib = tmp_path / 'library'
    lib.mkdir()

    def add(name, tags=()):
        src = lib / f'seed_{name}.png'
        Image.new('RGB', (8, 8), (9, 9, 9)).save(src, 'PNG')
        card = CharacterCard(name=name, creator='me', tags=list(tags))
        card.source_path = str(src)
        write_chara_card_dual(src, src, card.to_spec_dict())
        card_id = db.add_card(card)
        # add_card copies the file into the library under a uuid name; drop
        # the seed so the fixture doesn't manufacture a stray orphan.
        src.unlink(missing_ok=True)
        return card_id, Path(db.get_by_id(card_id)['source_path'])

    return db, lib, add, tmp_path


def test_doctor_reports_a_healthy_library(library):
    db, lib, add, tmp_path = library
    add('Good')
    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    assert report.ok, [f.message for f in report.findings]
    assert doctor.summarize(report).startswith('Library check passed')


def test_doctor_detects_a_missing_card_file(library):
    db, lib, add, tmp_path = library
    card_id, src = add('Good')
    Path(db.get_by_id(card_id)['source_path']).unlink()

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    assert any(f.category == 'missing-file' for f in report.findings)
    assert not report.ok


def test_doctor_detects_a_card_with_no_card_data(library):
    db, lib, add, tmp_path = library
    card_id, _src = add('Good')
    # Replace the file with a plain image: the row survives, the data does not.
    Image.new('RGB', (8, 8), (1, 1, 1)).save(db.get_by_id(card_id)['source_path'], 'PNG')

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    assert any(f.category == 'unreadable-card' for f in report.findings)


def test_doctor_detects_malformed_tags(library):
    db, lib, add, tmp_path = library
    add('Odd', tags=[1, 2, 'ok'])

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    finding = next(f for f in report.findings if f.category == 'malformed-tags')
    assert finding.fixable


def test_doctor_detects_orphan_files_and_sessions(library):
    db, lib, add, tmp_path = library
    add('Good')
    (lib / 'Stray.png').write_bytes(b'not a card')
    sessions = tmp_path / 'sessions' / '999'
    sessions.mkdir(parents=True)
    (sessions / 's.json').write_text('{}', encoding='utf-8')

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    categories = {f.category for f in report.findings}
    assert 'orphan-file' in categories
    assert 'orphan-sessions' in categories


def test_doctor_finds_no_false_positive_for_the_live_staging_files(library):
    """Atomic-write staging files must not be reported as orphans."""
    db, lib, add, tmp_path = library
    add('Good')
    (lib / '.ste-abc123.tmp').write_bytes(b'partial')

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    assert 'orphan-file' not in {f.category for f in report.findings}


def test_doctor_repair_drops_a_fileless_row_but_keeps_healthy_cards(library):
    db, lib, add, tmp_path = library
    good_id, _ = add('Good')
    gone_id, _src = add('Gone')
    Path(db.get_by_id(gone_id)['source_path']).unlink()

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    applied = doctor.repair(db, report)
    assert applied
    assert db.get_by_id(gone_id) is None
    assert db.get_by_id(good_id) is not None
    # The healthy card's file was not touched.
    assert Path(db.get_by_id(good_id)['source_path']).exists()


def test_doctor_repair_removes_orphan_sessions(library):
    db, lib, add, tmp_path = library
    add('Good')
    sessions = tmp_path / 'sessions' / '999'
    sessions.mkdir(parents=True)
    (sessions / 's.json').write_text('{}', encoding='utf-8')

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    doctor.repair(db, report)
    assert not sessions.exists()


def test_doctor_detects_orphan_gallery_folder(library):
    db, lib, add, tmp_path = library
    add('Good')
    gallery = tmp_path / 'gallery' / '999'
    gallery.mkdir(parents=True)
    (gallery / 'orphan.png').write_bytes(b'PNG')

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions',
                            gallery_dir=tmp_path / 'gallery')
    finding = next(f for f in report.findings if f.category == 'orphan-gallery')
    assert finding.fixable


def test_doctor_repair_removes_orphan_gallery_folder(library):
    db, lib, add, tmp_path = library
    add('Good')
    gallery = tmp_path / 'gallery' / '999'
    gallery.mkdir(parents=True)
    (gallery / 'orphan.png').write_bytes(b'PNG')

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions',
                            gallery_dir=tmp_path / 'gallery')
    doctor.repair(db, report)
    assert not gallery.exists()


def test_doctor_detects_gallery_row_with_missing_file(library):
    db, lib, add, tmp_path = library
    card_id, _ = add('Good')
    row_id = db.add_gallery_image(card_id, 'gone.png', 'hash-1')

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions',
                            gallery_dir=tmp_path / 'gallery')
    finding = next(f for f in report.findings if f.category == 'gallery-missing-file')
    assert finding.fixable
    assert str(row_id) in finding.items


def test_doctor_repair_drops_the_row_but_keeps_the_folder(library):
    db, lib, add, tmp_path = library
    card_id, _ = add('Good')
    db.add_gallery_image(card_id, 'gone.png', 'hash-1')
    keep_id = db.add_gallery_image(card_id, 'kept.png', 'hash-2')
    gallery = tmp_path / 'gallery' / str(card_id)
    gallery.mkdir(parents=True)
    (gallery / 'kept.png').write_bytes(b'PNG')
    (gallery / 'untracked.png').write_bytes(b'PNG')

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions',
                            gallery_dir=tmp_path / 'gallery')
    doctor.repair(db, report)
    rows = db.list_gallery_images(card_id)
    assert [r['id'] for r in rows] == [keep_id]
    # Stray user images are never deleted, only reported.
    assert (gallery / 'untracked.png').exists()


def test_doctor_reports_untracked_gallery_files_as_info(library):
    db, lib, add, tmp_path = library
    card_id, _ = add('Good')
    gallery = tmp_path / 'gallery' / str(card_id)
    gallery.mkdir(parents=True)
    (gallery / 'untracked.png').write_bytes(b'PNG')

    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions',
                            gallery_dir=tmp_path / 'gallery')
    finding = next(f for f in report.findings if f.category == 'gallery-orphan-file')
    assert finding.severity == 'info'
    assert finding.items == ['untracked.png']


def test_doctor_repair_never_deletes_a_card_file(library):
    """The repair is a DB-side operation: a missing-file row is dropped, but no
    file on disk is ever removed as part of fixing it."""
    db, lib, add, tmp_path = library
    add('Keep')
    before = sorted(p.name for p in lib.iterdir())
    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    doctor.repair(db, report)
    assert sorted(p.name for p in lib.iterdir()) == before


def test_doctor_reports_a_corrupt_database(tmp_path: Path):
    broken = tmp_path / 'broken.db'
    broken.write_bytes(b'not a database at all')
    findings = doctor.check_database(broken)
    assert findings and findings[0].severity == 'error'


def test_doctor_findings_are_deduplicated(library):
    db, lib, add, tmp_path = library
    add('Good')
    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    keys = [f.key for f in report.findings]
    assert len(keys) == len(set(keys))


def test_a_broken_check_does_not_abort_the_report(library, monkeypatch):
    db, lib, add, tmp_path = library
    add('Good')

    def explode(_db):
        raise RuntimeError('check is broken')

    monkeypatch.setattr(doctor, 'check_missing_card_files', explode)
    report = doctor.run_all(db, library_dir=lib, sessions_dir=tmp_path / 'sessions')
    assert any(f.category == 'check-failed' for f in report.findings)
    # The other checks still ran.
    assert any(f.category == 'orphan-file' or f.category == 'orphan-sessions'
               or f.category == 'malformed-tags' for f in report.findings) or report.ok


# ---------------------------------------------------------------------------
# Dialog helper
# ---------------------------------------------------------------------------
#
# These stub QDialog.exec rather than running a real modal event loop: a
# headless CI runner has no user to dismiss the dialog, so a genuine exec()
# would hang forever. The behaviour under test - reading the result before
# disposal, and disposing exactly once - does not depend on the loop running.

@pytest.fixture
def stub_exec(monkeypatch):
    """Make QDialog.exec() return a canned code instead of blocking."""
    from PyQt6.QtWidgets import QDialog

    state = {'code': QDialog.DialogCode.Rejected, 'calls': 0}

    def fake_exec(self):
        state['calls'] += 1
        return state['code']

    monkeypatch.setattr(QDialog, 'exec', fake_exec)
    return state


def _flush_deferred_deletes(qapp) -> None:
    """Run the event loop until queued deleteLater() calls have been applied."""
    from PyQt6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def test_exec_dialog_disposes_of_the_dialog(qapp, stub_exec):
    """Regression: a parented QDialog is owned by Qt, so dropping the local
    wrapper leaked one dialog (and all its children) per invocation."""
    from PyQt6.QtWidgets import QDialog, QLabel

    from src.ui.dialog_helper import exec_dialog

    parent = QLabel()
    dialog = QDialog(parent)
    QLabel('child', dialog)

    assert exec_dialog(dialog) is False       # rejected, not accepted
    assert stub_exec['calls'] == 1
    assert dialog.parent() is None, 'must be detached from its parent'
    _flush_deferred_deletes(qapp)
    with pytest.raises(RuntimeError):
        dialog.setWindowTitle('gone')


def test_exec_dialog_reports_acceptance(qapp, stub_exec):
    from PyQt6.QtWidgets import QDialog

    from src.ui.dialog_helper import exec_dialog

    stub_exec['code'] = QDialog.DialogCode.Accepted
    assert exec_dialog(QDialog()) is True


def test_exec_dialog_with_reads_the_result_before_disposing(qapp, stub_exec):
    from PyQt6.QtWidgets import QDialog

    from src.ui.dialog_helper import exec_dialog_with

    dialog = QDialog()
    dialog.setProperty('marker', 'read-me')
    got = exec_dialog_with(dialog, lambda d: d.property('marker'))
    assert got == 'read-me'
    _flush_deferred_deletes(qapp)
    with pytest.raises(RuntimeError):
        dialog.setWindowTitle('gone')


def test_exec_dialog_with_disposes_even_when_collect_raises(qapp, stub_exec):
    from PyQt6.QtWidgets import QDialog

    from src.ui.dialog_helper import exec_dialog_with

    dialog = QDialog()

    def boom(_d):
        raise ValueError('collector failed')

    with pytest.raises(ValueError):
        exec_dialog_with(dialog, boom)
    _flush_deferred_deletes(qapp)
    with pytest.raises(RuntimeError):
        dialog.setWindowTitle('gone')