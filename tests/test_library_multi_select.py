from __future__ import annotations

from src.ui.library_tab import SelectionModel


class TestSelectionModelSingle:
    def test_initially_empty(self):
        sm = SelectionModel()
        assert len(sm) == 0
        assert sm.selected_ids == []
        assert sm.anchor is None

    def test_select_single(self):
        sm = SelectionModel()
        sm.select_single(5)
        assert sm.selected_ids == [5]
        assert sm.anchor == 5
        assert sm.is_selected(5)

    def test_select_single_replaces_previous(self):
        sm = SelectionModel()
        sm.select_single(1)
        sm.select_single(2)
        assert sm.selected_ids == [2]
        assert sm.anchor == 2


class TestSelectionModelToggle:
    def test_toggle_adds(self):
        sm = SelectionModel()
        sm.select_single(1)
        sm.toggle(2)
        assert sm.selected_ids == [1, 2]
        assert sm.anchor == 2

    def test_toggle_removes(self):
        sm = SelectionModel()
        sm.select_single(1)
        sm.toggle(2)
        sm.toggle(1)
        assert sm.selected_ids == [2]
        assert sm.anchor == 1

    def test_toggle_idempotent(self):
        sm = SelectionModel()
        sm.toggle(1)
        sm.toggle(1)
        assert sm.selected_ids == []
        assert sm.anchor == 1


class TestSelectionModelRange:
    def test_extend_range_forward(self):
        sm = SelectionModel()
        sm.select_single(1)
        all_ids = [1, 2, 3, 4, 5]
        sm.extend_range(5, all_ids)
        assert set(sm.selected_ids) == {1, 2, 3, 4, 5}

    def test_extend_range_backward(self):
        sm = SelectionModel()
        sm.select_single(5)
        all_ids = [1, 2, 3, 4, 5]
        sm.extend_range(1, all_ids)
        assert set(sm.selected_ids) == {1, 2, 3, 4, 5}

    def test_extend_range_additive(self):
        sm = SelectionModel()
        sm.select_single(1)
        all_ids = [1, 2, 3, 4, 5]
        sm.extend_range(2, all_ids)
        assert set(sm.selected_ids) == {1, 2}
        # A second shift-click extends further, keeping prior selections.
        sm.extend_range(4, all_ids)
        assert set(sm.selected_ids) == {1, 2, 3, 4}

    def test_extend_range_no_anchor_selects_single(self):
        sm = SelectionModel()
        all_ids = [1, 2, 3]
        sm.extend_range(2, all_ids)
        assert sm.selected_ids == [2]

    def test_extend_range_anchor_not_in_all_ids_falls_back(self):
        sm = SelectionModel()
        sm.select_single(99)  # anchor not in all_ids
        all_ids = [1, 2, 3]
        sm.extend_range(2, all_ids)
        # Falls back to single-select of the clicked id.
        assert sm.selected_ids == [2]

    def test_extend_range_clicked_not_in_all_ids_no_op(self):
        sm = SelectionModel()
        sm.select_single(1)
        all_ids = [1, 2, 3]
        sm.extend_range(50, all_ids)
        assert sm.selected_ids == [1]


class TestSelectionModelPrune:
    def test_prune_drops_missing(self):
        sm = SelectionModel()
        sm.set_selection([1, 2, 3])
        sm.prune({1, 3})
        assert sm.selected_ids == [1, 3]

    def test_prune_updates_anchor_when_missing(self):
        sm = SelectionModel()
        sm.set_selection([1, 2, 3])  # anchor = 3
        sm.prune({1, 2})
        assert sm.anchor == 2
        assert sm.selected_ids == [1, 2]

    def test_prune_keeps_anchor_when_present(self):
        sm = SelectionModel()
        sm.set_selection([1, 2, 3])
        sm.prune({2, 3})
        assert sm.anchor == 3

    def test_prune_empty_clears_anchor(self):
        sm = SelectionModel()
        sm.set_selection([1, 2])
        sm.prune(set())
        assert sm.selected_ids == []
        assert sm.anchor is None


class TestSelectionModelClear:
    def test_clear(self):
        sm = SelectionModel()
        sm.set_selection([1, 2, 3])
        sm.clear()
        assert len(sm) == 0
        assert sm.selected_ids == []
        assert sm.anchor is None


class TestSelectionModelSetSelection:
    def test_set_selection_anchor_is_last(self):
        sm = SelectionModel()
        sm.set_selection([7, 8, 9])
        assert sm.selected_ids == [7, 8, 9]
        assert sm.anchor == 9

    def test_set_selection_empty(self):
        sm = SelectionModel()
        sm.set_selection([])
        assert sm.selected_ids == []
        assert sm.anchor is None
