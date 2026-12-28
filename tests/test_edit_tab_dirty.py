from __future__ import annotations

from src.ui.edit_tab import DirtyState


class TestDirtyState:
    def test_initially_clean(self):
        ds = DirtyState()
        assert ds.is_dirty is False
        assert ds.is_loading is False

    def test_mark_dirty(self):
        ds = DirtyState()
        ds.mark_dirty()
        assert ds.is_dirty is True

    def test_clear(self):
        ds = DirtyState()
        ds.mark_dirty()
        assert ds.is_dirty is True
        ds.clear()
        assert ds.is_dirty is False

    def test_begin_load_suppresses_mark(self):
        ds = DirtyState()
        ds.begin_load()
        assert ds.is_loading is True
        ds.mark_dirty()
        assert ds.is_dirty is False

    def test_end_load_clears_dirty_and_loading(self):
        ds = DirtyState()
        ds.mark_dirty()
        ds.begin_load()
        ds.end_load()
        assert ds.is_dirty is False
        assert ds.is_loading is False

    def test_mark_after_end_load_works(self):
        ds = DirtyState()
        ds.begin_load()
        ds.end_load()
        ds.mark_dirty()
        assert ds.is_dirty is True

    def test_double_begin_load(self):
        ds = DirtyState()
        ds.begin_load()
        ds.begin_load()
        ds.mark_dirty()
        assert ds.is_dirty is False
        ds.end_load()
        assert ds.is_dirty is False

    def test_clear_does_not_affect_loading(self):
        ds = DirtyState()
        ds.begin_load()
        ds.clear()
        assert ds.is_loading is True

    def test_end_load_after_no_begin(self):
        ds = DirtyState()
        ds.mark_dirty()
        ds.end_load()
        assert ds.is_dirty is False

    def test_mark_dirty_is_idempotent(self):
        ds = DirtyState()
        ds.mark_dirty()
        ds.mark_dirty()
        assert ds.is_dirty is True
