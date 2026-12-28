from __future__ import annotations

from pathlib import Path
from unittest.mock import patch


from src.ui.widgets.import_worker import (
    FileImportResult,
    ImportSummary,
    ImportWorker,
    import_single_file,
    run_import_loop,
)


class FakeDB:
    """Minimal db stub exposing the two methods import_single_file needs."""

    def __init__(
        self,
        duplicate: dict | None = None,
        add_card_result: int | None = 1,
        add_card_raises: Exception | None = None,
    ) -> None:
        self._duplicate = duplicate
        self._add_card_result = add_card_result
        self._add_card_raises = add_card_raises
        self.add_card_calls = 0
        self.find_duplicate_calls = 0

    def find_duplicate(self, card):
        self.find_duplicate_calls += 1
        return self._duplicate

    def add_card(self, card):
        self.add_card_calls += 1
        if self._add_card_raises is not None:
            raise self._add_card_raises
        return self._add_card_result


class TestFileImportResult:
    def test_succeeded_with_char_id(self):
        r = FileImportResult(path='x.png', char_id=5)
        assert r.succeeded

    def test_not_succeeded_without_char_id(self):
        r = FileImportResult(path='x.png', error='boom')
        assert not r.succeeded

    def test_duplicate_not_succeeded(self):
        r = FileImportResult(path='x.png', is_duplicate=True, error='Duplicate')
        assert not r.succeeded


class TestImportSummary:
    def test_empty_defaults(self):
        s = ImportSummary()
        assert s.imported == 0
        assert s.skipped == 0
        assert s.errors == []
        assert s.skipped_paths == []
        assert s.error_count == 0

    def test_add_imported_increments(self):
        s = ImportSummary()
        s.add_imported(1)
        s.add_imported(2)
        assert s.imported == 2

    def test_add_skipped_tracks_paths(self, tmp_path: Path):
        p = str(tmp_path / 'a.png')
        s = ImportSummary()
        s.add_skipped(p, 'Duplicate of X')
        assert s.skipped == 1
        assert p in s.skipped_paths

    def test_add_error_records_filename(self, tmp_path: Path):
        p = str(tmp_path / 'card.png')
        s = ImportSummary()
        s.add_error(p, 'disk full')
        assert s.error_count == 1
        assert 'card.png' in s.errors[0]
        assert 'disk full' in s.errors[0]

    def test_message_no_errors(self):
        s = ImportSummary()
        for _ in range(3):
            s.add_imported(1)
        assert s.message() == 'Imported 3 card(s).'

    def test_message_with_skipped(self):
        s = ImportSummary()
        for _ in range(2):
            s.add_imported(1)
        s.add_skipped('x.png')
        assert s.message() == 'Imported 2 card(s). Skipped 1 duplicate(s).'

    def test_message_with_errors(self):
        s = ImportSummary()
        s.add_imported(1)
        s.add_error('x.png', 'fail')
        assert '1 error(s)' in s.message()

    def test_message_zero(self):
        s = ImportSummary()
        assert s.message() == 'Imported 0 card(s).'


class TestImportSingleFile:
    """Tests for the per-file import logic with a mocked db + parser."""

    def test_success(self, tmp_path: Path, card_data_v2: dict):
        db = FakeDB(duplicate=None, add_card_result=42)
        with patch('src.ui.widgets.import_worker.read_card_data', return_value=card_data_v2), \
                patch('src.ui.widgets.import_worker.count_card_tokens', return_value=100):
            res = import_single_file(str(tmp_path / 'x.png'), db)
        assert res.succeeded
        assert res.char_id == 42
        assert res.error is None
        assert not res.is_duplicate
        assert db.add_card_calls == 1
        assert db.find_duplicate_calls == 1

    def test_duplicate_skipped_by_default(self, tmp_path: Path, card_data_v2: dict):
        db = FakeDB(duplicate={'name': 'Existing'}, add_card_result=42)
        with patch('src.ui.widgets.import_worker.read_card_data', return_value=card_data_v2), \
                patch('src.ui.widgets.import_worker.count_card_tokens', return_value=100):
            res = import_single_file(str(tmp_path / 'x.png'), db, force_duplicates=False)
        assert not res.succeeded
        assert res.is_duplicate
        assert res.char_id is None
        # add_card must not be called when skipping a duplicate.
        assert db.add_card_calls == 0

    def test_duplicate_forced_imports(self, tmp_path: Path, card_data_v2: dict):
        db = FakeDB(duplicate={'name': 'Existing'}, add_card_result=42)
        with patch('src.ui.widgets.import_worker.read_card_data', return_value=card_data_v2), \
                patch('src.ui.widgets.import_worker.count_card_tokens', return_value=100):
            res = import_single_file(str(tmp_path / 'x.png'), db, force_duplicates=True)
        assert res.succeeded
        assert res.char_id == 42
        assert db.add_card_calls == 1
        # find_duplicate is skipped entirely when force is True.
        assert db.find_duplicate_calls == 0

    def test_no_card_data(self, tmp_path: Path):
        db = FakeDB()
        with patch('src.ui.widgets.import_worker.read_card_data', return_value=None):
            res = import_single_file(str(tmp_path / 'x.png'), db)
        assert not res.succeeded
        assert res.error is not None
        assert 'No character data' in res.error
        assert db.add_card_calls == 0

    def test_add_card_exception_captured(self, tmp_path: Path, card_data_v2: dict):
        db = FakeDB(add_card_raises=RuntimeError('disk full'))
        with patch('src.ui.widgets.import_worker.read_card_data', return_value=card_data_v2), \
                patch('src.ui.widgets.import_worker.count_card_tokens', return_value=100):
            res = import_single_file(str(tmp_path / 'x.png'), db)
        assert not res.succeeded
        assert 'disk full' in (res.error or '')

    def test_add_card_returns_none(self, tmp_path: Path, card_data_v2: dict):
        db = FakeDB(duplicate=None, add_card_result=None)
        with patch('src.ui.widgets.import_worker.read_card_data', return_value=card_data_v2), \
                patch('src.ui.widgets.import_worker.count_card_tokens', return_value=100):
            res = import_single_file(str(tmp_path / 'x.png'), db)
        assert not res.succeeded
        assert 'Import failed' in (res.error or '')


class TestRunImportLoop:
    """Tests for the cancellation-aware loop (the worker's testable core)."""

    def _patches(self, card_data_v2: dict):
        return (
            patch('src.ui.widgets.import_worker.read_card_data', return_value=card_data_v2),
            patch('src.ui.widgets.import_worker.count_card_tokens', return_value=10),
        )

    def test_all_success(self, tmp_path: Path, card_data_v2: dict):
        db = FakeDB(duplicate=None, add_card_result=1)
        paths = [str(tmp_path / 'a.png'), str(tmp_path / 'b.png'), str(tmp_path / 'c.png')]
        progress: list[tuple[int, int, str]] = []
        with self._patches(card_data_v2)[0], self._patches(card_data_v2)[1]:
            summary = run_import_loop(
                paths, db, on_progress=lambda c, t, n: progress.append((c, t, n)),
            )
        assert summary.imported == 3
        assert summary.skipped == 0
        assert summary.error_count == 0
        assert len(progress) == 3
        assert progress[0] == (1, 3, 'a.png')
        assert progress[-1] == (3, 3, 'c.png')

    def test_cancellation_stops_loop(self, tmp_path: Path, card_data_v2: dict):
        db = FakeDB(duplicate=None, add_card_result=1)
        paths = [str(tmp_path / f'{i}.png') for i in range(5)]
        state = {'n': 0}

        def is_cancelled():
            state['n'] += 1
            return state['n'] > 2

        p1, p2 = self._patches(card_data_v2)
        with p1, p2:
            summary = run_import_loop(paths, db, is_cancelled=is_cancelled)
        # Cancelled on the 3rd check (before processing the 3rd file).
        assert summary.imported == 2

    def test_mixed_outcomes(self, tmp_path: Path, card_data_v2: dict):
        # File 1: success, File 2: duplicate (skipped), File 3: no card data (error).
        raw_returns = [card_data_v2, card_data_v2, None]
        raw_idx = {'i': 0}

        def fake_read(path):
            r = raw_returns[raw_idx['i']] if raw_idx['i'] < len(raw_returns) else None
            raw_idx['i'] += 1
            return r

        # find_duplicate is called for files 1 and 2 (file 3 has no raw data).
        dup_returns = [None, {'name': 'Dup'}]
        dup_idx = {'i': 0}

        class StatefulDB(FakeDB):
            def find_duplicate(self, card):
                r = dup_returns[dup_idx['i']] if dup_idx['i'] < len(dup_returns) else None
                dup_idx['i'] += 1
                return r

        db = StatefulDB(add_card_result=7)
        paths = [
            str(tmp_path / 'ok.png'),
            str(tmp_path / 'dup.png'),
            str(tmp_path / 'bad.png'),
        ]
        with patch('src.ui.widgets.import_worker.read_card_data', side_effect=fake_read), \
                patch('src.ui.widgets.import_worker.count_card_tokens', return_value=10):
            summary = run_import_loop(paths, db)
        assert summary.imported == 1
        assert summary.skipped == 1
        assert summary.error_count == 1
        assert len(summary.skipped_paths) == 1

    def test_empty_paths(self):
        db = FakeDB()
        summary = run_import_loop([], db)
        assert summary.imported == 0
        assert summary.skipped == 0
        assert summary.error_count == 0

    def test_force_duplicates_passes_through(self, tmp_path: Path, card_data_v2: dict):
        db = FakeDB(duplicate={'name': 'Dup'}, add_card_result=5)
        paths = [str(tmp_path / 'a.png')]
        with self._patches(card_data_v2)[0], self._patches(card_data_v2)[1]:
            summary = run_import_loop(paths, db, force_duplicates=True)
        assert summary.imported == 1
        assert summary.skipped == 0

    def test_on_result_callback_fires(self, tmp_path: Path, card_data_v2: dict):
        db = FakeDB(duplicate=None, add_card_result=9)
        paths = [str(tmp_path / 'a.png')]
        results: list[FileImportResult] = []
        with self._patches(card_data_v2)[0], self._patches(card_data_v2)[1]:
            run_import_loop(paths, db, on_result=results.append)
        assert len(results) == 1
        assert results[0].succeeded
        assert results[0].char_id == 9


class TestImportWorkerClass:
    """Smoke tests for the QThread worker (importable without a Qt event loop)."""

    def test_class_importable(self):
        assert ImportWorker is not None

    def test_construct_and_cancel(self, tmp_path: Path):
        db = FakeDB()
        worker = ImportWorker(db, [str(tmp_path / 'x.png')])
        assert worker.paths == [str(tmp_path / 'x.png')]
        assert worker.force_duplicates is False
        assert worker._cancel is False
        worker.cancel()
        assert worker._cancel is True

    def test_force_duplicates_flag(self, tmp_path: Path):
        db = FakeDB()
        worker = ImportWorker(db, [str(tmp_path / 'x.png')], force_duplicates=True)
        assert worker.force_duplicates is True
