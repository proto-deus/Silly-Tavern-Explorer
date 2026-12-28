from __future__ import annotations

import pytest

from src.settings_manager import load_api_settings, save_provider_models
from tests.test_settings_manager import _FakeSettings


@pytest.fixture
def fake_settings(monkeypatch) -> _FakeSettings:
    fake = _FakeSettings({
        'api/active_provider': 'LM Studio',
        'api/providers/LM Studio/base_url': 'http://localhost:1234/v1',
        'api/providers/LM Studio/model': 'model-b',
        'api/providers/LM Studio/context_size': 4096,
        'api/providers/LM Studio/temperature': 0.7,
        'api/providers/LM Studio/min_p': 0.1,
    })
    monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
    return fake


@pytest.fixture
def tab(qapp, tmp_path, fake_settings):
    from src.database import LibraryDatabase
    from src.ui.test_tab import TestTab

    save_provider_models(
        'LM Studio', ['model-a', 'model-b', 'model-c'], 'http://localhost:1234/v1',
    )
    db = LibraryDatabase(str(tmp_path / 'lib.db'))
    t = TestTab(db)
    yield t
    t._sampling_save_timer.stop()
    t.deleteLater()


class TestModelCombo:
    def test_lists_cached_models_with_preset_selected(self, tab):
        items = [tab._model_combo.itemText(i) for i in range(tab._model_combo.count())]
        assert items == ['model-a', 'model-b', 'model-c']
        assert tab._model_combo.currentText() == 'model-b'

    def test_is_editable_for_uncached_models(self, tab):
        assert tab._model_combo.isEditable()

    def test_current_model_kept_when_not_in_cache(self, qapp, tmp_path, fake_settings):
        from src.database import LibraryDatabase
        from src.ui.test_tab import TestTab

        save_provider_models(
            'LM Studio', ['model-a', 'model-b', 'model-c'], 'http://localhost:1234/v1',
        )
        fake_settings.values['api/providers/LM Studio/model'] = 'typed-model'
        db = LibraryDatabase(str(tmp_path / 'lib.db'))
        t = TestTab(db)
        try:
            items = [t._model_combo.itemText(i) for i in range(t._model_combo.count())]
            assert items == ['model-a', 'model-b', 'model-c', 'typed-model']
            assert t._model_combo.currentText() == 'typed-model'
        finally:
            t._sampling_save_timer.stop()
            t.deleteLater()

    def test_stale_cache_for_other_url_is_not_listed(self, qapp, tmp_path, fake_settings):
        from src.database import LibraryDatabase
        from src.ui.test_tab import TestTab

        save_provider_models(
            'LM Studio', ['old-a', 'old-b'], 'http://other-host:9999/v1',
        )
        db = LibraryDatabase(str(tmp_path / 'lib.db'))
        t = TestTab(db)
        try:
            items = [t._model_combo.itemText(i) for i in range(t._model_combo.count())]
            assert items == ['model-b']
        finally:
            t._sampling_save_timer.stop()
            t.deleteLater()

    def test_repopulated_on_reload_preset(self, tab):
        save_provider_models(
            'LM Studio', ['model-z'], 'http://localhost:1234/v1',
        )
        tab.reload_preset()
        items = [tab._model_combo.itemText(i) for i in range(tab._model_combo.count())]
        assert items == ['model-z', 'model-b']


class TestContextSpinbox:
    def test_tracks_preset_context_size(self, tab):
        assert tab._context_override.value() == 4096

    def test_range_matches_settings_dialog(self, tab):
        assert tab._context_override.minimum() == 512
        assert tab._context_override.maximum() == 200000


class TestEffectivePreset:
    def test_applies_widget_overrides(self, tab):
        tab._model_combo.setCurrentText('model-c')
        tab._context_override.setValue(8192)
        eff = tab._effective_preset()
        assert eff.model == 'model-c'
        assert eff.context_size == 8192

    def test_applies_sampling_overrides(self, tab):
        tab._temp_override.setValue(0.3)
        tab._minp_override.setValue(0.2)
        eff = tab._effective_preset()
        assert eff.temperature == 0.3
        assert eff.min_p == 0.2

    def test_context_size_feeds_token_budgeting(self, tab):
        tab._context_override.setValue(16384)
        assert tab._effective_context_size() == 16384


class TestOverrideWriteThrough:
    def test_flush_persists_model_and_context(self, tab):
        tab._model_combo.setCurrentText('model-c')
        tab._context_override.setValue(8192)
        tab._flush_sampling_sync()
        result = load_api_settings()
        assert result['model'] == 'model-c'
        assert result['context_size'] == 8192

    def test_changes_schedule_debounced_save(self, tab):
        assert not tab._sampling_save_timer.isActive()
        tab._temp_override.setValue(0.5)
        assert tab._sampling_save_timer.isActive()
        tab._sampling_save_timer.stop()

    def test_programmatic_reload_skips_save(self, tab):
        tab._set_sampling_widgets(0.2, 0.03, context_size=2048)
        assert not tab._sampling_save_timer.isActive()
        assert tab._temp_override.value() == 0.2
        assert tab._context_override.value() == 2048


def _row_containing(tab, needle):
    seen: set[int] = set()
    stack = [tab.layout()]
    while stack:
        lay = stack.pop()
        for i in range(lay.count()):
            item = lay.itemAt(i)
            w = item.widget()
            if w is needle:
                return lay
            sub = item.layout()
            if sub is None and w is not None:
                sub = w.layout()
            if sub is not None and id(sub) not in seen:
                seen.add(id(sub))
                stack.append(sub)
    raise AssertionError('control row not found')


class TestControlRowLayout:
    def test_llm_widgets_share_the_settings_row(self, tab):
        from PyQt6.QtWidgets import QLabel

        row = _row_containing(tab, tab._temp_override)
        tracked = [
            tab._model_combo, tab._context_override,
            tab._temp_override, tab._minp_override,
            tab._vary_check,
        ]
        # Exactly these controls (labels aside) - no template combos.
        widgets = [
            w for w in (row.itemAt(i).widget() for i in range(row.count()))
            if w is not None and not isinstance(w, QLabel)
        ]
        assert widgets == tracked

    def test_message_buttons_share_the_button_row(self, tab):
        row = _row_containing(tab, tab._send_btn)
        tracked = [
            tab._impersonate_btn, tab._continue_btn, tab._attach_btn,
            tab._send_btn, tab._cancel_btn,
        ]
        order = [i for i in range(row.count()) if row.itemAt(i).widget() in tracked]
        widgets = [row.itemAt(i).widget() for i in order]
        assert widgets == tracked

    def test_llm_settings_row_sits_under_the_button_row(self, tab):
        buttons = _row_containing(tab, tab._send_btn)
        settings = _row_containing(tab, tab._temp_override)
        assert buttons is not settings
        parent = settings.parent()
        assert parent is not None
        assert parent is buttons.parent()
        assert parent.indexOf(buttons) < parent.indexOf(settings)
