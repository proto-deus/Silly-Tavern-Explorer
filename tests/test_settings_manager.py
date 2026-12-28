from __future__ import annotations

from unittest.mock import patch

import pytest

from src.settings_manager import (
    DEFAULT_TEST_SETTINGS,
    _safe_float,
    _safe_int,
    get_persona,
    load_active_context_template,
    load_active_persona_id,
    load_active_system_template,
    load_context_templates,
    load_font_size,
    load_logging_enabled,
    load_spellcheck_enabled,
    load_system_templates,
    load_api_settings,
    load_macro_settings,
    load_personas,
    load_provider_models,
    load_provider_settings,
    load_test_settings,
    load_user_persona,
    reset_all_settings,
    save_active_context_template,
    save_active_persona_id,
    save_active_sampling,
    save_active_system_template,
    save_context_templates,
    save_macro_settings,
    save_personas,
    save_provider_models,
    save_provider_settings,
    save_system_templates,
    save_test_settings,
    save_font_size,
    save_logging_enabled,
    save_spellcheck_enabled,
    save_user_persona,
)


class _FakeSettings:
    """Minimal in-memory stand-in for QSettings."""

    def __init__(self, values: dict | None = None):
        self.values = dict(values or {})
        self.removed: list[str] = []

    def value(self, key, default=None, type=None):
        """Mimic QSettings.value() including its ``type=`` coercion kwarg."""
        val = self.values.get(key, default)
        if type is not None and val is not None:
            if type is bool and isinstance(val, str):
                return val.strip().lower() in ('true', '1', 'yes')
            return type(val)
        return val

    def setValue(self, key, value):
        self.values[key] = value

    def remove(self, key):
        self.removed.append(key)
        self.values.pop(key, None)
        # Real QSettings removes the key *and* everything below it.
        prefix = key + '/'
        for existing in [k for k in self.values if k.startswith(prefix)]:
            del self.values[existing]



class TestSafeFloat:
    def test_valid_float(self):
        assert _safe_float(0.8, 0.5) == 0.8

    def test_valid_string(self):
        assert _safe_float('0.9', 0.5) == 0.9

    def test_corrupted_string(self):
        assert _safe_float('not_a_number', 0.5) == 0.5

    def test_none(self):
        assert _safe_float(None, 0.5) == 0.5

    def test_int(self):
        assert _safe_float(1, 0.5) == 1.0


class TestSafeInt:
    def test_valid_int(self):
        assert _safe_int(2048, 1024) == 2048

    def test_valid_string(self):
        assert _safe_int('1024', 2048) == 1024

    def test_corrupted_string(self):
        assert _safe_int('not_a_number', 2048) == 2048

    def test_none(self):
        assert _safe_int(None, 2048) == 2048

    def test_float(self):
        assert _safe_int(2.0, 2048) == 2


class TestLoadApiSettings:
    def test_defaults_for_new_llm_fields(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_api_settings()
        assert result['top_p'] == 1.0
        assert result['top_k'] == 0
        assert result['min_p'] == 0.0
        assert result['context_size'] == 8192
        assert result['frequency_penalty'] == 0.0
        assert result['presence_penalty'] == 0.0
        assert result['seed'] == -1

    def test_reads_stored_llm_fields(self):
        fake = _FakeSettings({
            'api/top_p': 0.5,
            'api/top_k': 40,
            'api/min_p': 0.1,
            'api/context_size': 4096,
            'api/frequency_penalty': 0.3,
            'api/presence_penalty': -0.2,
            'api/seed': 42,
        })
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_api_settings()
        assert result['top_p'] == 0.5
        assert result['top_k'] == 40
        assert result['min_p'] == 0.1
        assert result['context_size'] == 4096
        assert result['frequency_penalty'] == 0.3
        assert result['presence_penalty'] == -0.2
        assert result['seed'] == 42


class TestActiveSampling:
    def test_writes_temperature_and_min_p(self):
        fake = _FakeSettings({
            'api/active_provider': 'KoboldCpp',
            'api/providers/KoboldCpp/max_tokens': 1024,
        })
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_active_sampling(1.25, 0.07)
            result = load_api_settings()
        assert result['preset_name'] == 'KoboldCpp'
        assert result['temperature'] == 1.25
        assert result['min_p'] == 0.07
        assert result['max_tokens'] == 1024

    def test_leaves_other_providers_untouched(self):
        fake = _FakeSettings({
            'api/active_provider': 'LM Studio',
        })
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_active_sampling(0.3, 0.05)
        assert 'api/providers/KoboldCpp/temperature' not in fake.values

    def test_writes_model_and_context_size(self):
        fake = _FakeSettings({
            'api/active_provider': 'KoboldCpp',
            'api/providers/KoboldCpp/model': 'old-model',
            'api/providers/KoboldCpp/context_size': 8192,
        })
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_active_sampling(1.0, 0.05, model='new-model', context_size=4096)
            result = load_api_settings()
        assert result['model'] == 'new-model'
        assert result['context_size'] == 4096

    def test_omitted_model_and_context_keep_saved_values(self):
        fake = _FakeSettings({
            'api/active_provider': 'KoboldCpp',
            'api/providers/KoboldCpp/model': 'kept-model',
            'api/providers/KoboldCpp/context_size': 4096,
        })
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_active_sampling(0.5, 0.02)
            result = load_api_settings()
        assert result['model'] == 'kept-model'
        assert result['context_size'] == 4096


class TestProviderModelCache:
    def test_save_and_load_roundtrip(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_models('LM Studio', ['alpha', 'beta'], 'http://localhost:1234/v1')
            result = load_provider_models('LM Studio')
        assert result == ['alpha', 'beta']

    def test_missing_cache_is_empty(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            assert load_provider_models('Ollama') == []

    def test_providers_are_independent(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_models('LM Studio', ['alpha'], 'http://localhost:1234/v1')
            assert load_provider_models('Ollama') == []

    def test_stale_url_discards_cache(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_models('Custom', ['alpha', 'beta'], 'http://old:5000/v1')
            result = load_provider_models('Custom', 'http://new:5000/v1')
        assert result == []

    def test_matching_url_ignores_trailing_slash(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_models('Custom', ['alpha'], 'http://localhost:5000/v1/')
            result = load_provider_models('Custom', 'http://localhost:5000/v1')
        assert result == ['alpha']

    def test_no_url_check_without_base_url(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_models('Custom', ['alpha'], 'http://old:5000/v1')
            assert load_provider_models('Custom') == ['alpha']

    def test_corrupt_cache_resets(self):
        fake = _FakeSettings({'api/providers/Ollama/models': 'not-json'})
        with patch('src.settings_manager._get_settings', return_value=fake):
            assert load_provider_models('Ollama') == []

    def test_empty_fetch_clears_previous_list(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_models('LM Studio', ['alpha'], 'http://localhost:1234/v1')
            save_provider_models('LM Studio', [], 'http://localhost:1234/v1')
            assert load_provider_models('LM Studio') == []


class TestMacroSettings:
    def test_load_defaults(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_macro_settings()
        assert result == {'user_name': 'User', 'macros': {}}

    def test_save_and_load_roundtrip(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_macro_settings('Alice', {'time': 'midnight', 'place': 'tavern'})
            result = load_macro_settings()
        assert result['user_name'] == 'Alice'
        assert result['macros'] == {'time': 'midnight', 'place': 'tavern'}

    def test_load_corrupt_macros_resets(self):
        fake = _FakeSettings({'macros/custom': 'not-json'})
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_macro_settings()
        assert result['macros'] == {}


class TestTestSettings:
    def test_load_defaults(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_test_settings()
        assert result['dialogue_color'] == '#9ad8ff'
        assert result['show_timestamps'] is False
        assert result['auto_scroll'] is True
        assert result['include_first_message'] is True

    def test_save_and_load_roundtrip(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_test_settings({'dialogue_color': '#ffffff'})
            result = load_test_settings()
        assert result['dialogue_color'] == '#ffffff'
        # Unspecified keys fall back to defaults.
        assert result['auto_scroll'] is True


class TestExamplePlacement:
    def test_default(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            assert load_test_settings()['example_placement'] == 'system'

    def test_roundtrip(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_test_settings({'example_placement': 'post_history'})
            assert load_test_settings()['example_placement'] == 'post_history'


class TestVisualNovelSettings:
    def test_defaults(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_test_settings()
        assert result['view_mode'] == 'chat'
        assert result['vn_image_source'] == 'first'
        assert result['vn_backdrop_pool'] == 'both'
        assert result['vn_image_fit'] == 'contain'
        assert result['vn_chat_height_pct'] == 30
        assert result['vn_overlay_opacity'] == 60
        assert result['vn_advance_on_reply'] is False
        assert result['vn_backdrop_keywords'] is False
        assert result['vn_show_caption'] is True
        assert result['vn_use_portrait_fallback'] is True
        assert result['vn_expression_auto'] is True
        assert result['vn_expression_llm'] is False
        assert result['vn_sprite_position'] == 'center'
        assert result['vn_sprite_height_pct'] == 75

    def test_roundtrip(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_test_settings({
                'view_mode': 'visual_novel',
                'vn_image_fit': 'cover',
                'vn_chat_height_pct': 45,
                'vn_expression_llm': True,
            })
            result = load_test_settings()
        assert result['view_mode'] == 'visual_novel'
        assert result['vn_image_fit'] == 'cover'
        assert result['vn_chat_height_pct'] == 45
        assert result['vn_expression_llm'] is True
        # Unspecified keys fall back to defaults.
        assert result['vn_sprite_position'] == 'center'


class TestPersonas:
    def test_migration_from_legacy_string(self):
        fake = _FakeSettings({'chat/user_persona': 'A knight.'})
        with patch('src.settings_manager._get_settings', return_value=fake):
            personas = load_personas()
            assert personas == [{'id': 'default', 'name': 'Default', 'text': 'A knight.'}]
            assert load_user_persona() == 'A knight.'

    def test_always_at_least_one(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            personas = load_personas()
            assert len(personas) == 1
            assert load_user_persona() == ''

    def test_save_and_load_personas(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_personas([
                {'id': 'a', 'name': 'Alice', 'text': 'T1'},
                {'id': 'b', 'name': 'Bob', 'text': 'T2'},
            ])
            assert load_personas() == [
                {'id': 'a', 'name': 'Alice', 'text': 'T1'},
                {'id': 'b', 'name': 'Bob', 'text': 'T2'},
            ]

    def test_active_persona_selection(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_personas([
                {'id': 'a', 'name': 'Alice', 'text': 'T1'},
                {'id': 'b', 'name': 'Bob', 'text': 'T2'},
            ])
            save_active_persona_id('b')
            assert load_active_persona_id() == 'b'
            assert load_user_persona() == 'T2'
            assert get_persona('a')['text'] == 'T1'

    def test_save_user_persona_updates_active(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_personas([
                {'id': 'a', 'name': 'Alice', 'text': 'T1'},
                {'id': 'b', 'name': 'Bob', 'text': 'T2'},
            ])
            save_active_persona_id('b')
            save_user_persona('Updated')
            assert load_user_persona() == 'Updated'
            assert get_persona('a')['text'] == 'T1'
            # Legacy key stays in sync for older builds.
            assert fake.values.get('chat/user_persona') == 'Updated'

    def test_unknown_active_id_falls_back(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_personas([{'id': 'a', 'name': 'Alice', 'text': 'T1'}])
            assert get_persona('missing')['id'] == 'a'


class TestStopSequences:
    def test_default_empty(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            assert load_api_settings()['stop'] == []

    def test_roundtrip_list(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_settings('Custom', {'stop': ['END', 'STOP']})
            result = load_provider_settings('Custom')
        assert result['stop'] == ['END', 'STOP']

    def test_reads_comma_string(self):
        fake = _FakeSettings({
            'api/providers/Custom/stop': 'a, b;c',
        })
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_provider_settings('Custom')
        assert result['stop'] == ['a', 'b', 'c']


class TestStPaths:
    def test_user_images_path_roundtrip(self):
        from src.settings_manager import (
            load_st_user_images_path, save_st_user_images_path,
        )
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            assert load_st_user_images_path() == ''
            save_st_user_images_path('/st/user/images')
            assert load_st_user_images_path() == '/st/user/images'

    def test_clear_st_settings_removes_the_user_images_key(self):
        from src.settings_manager import (
            clear_st_settings, load_st_user_images_path,
        )
        fake = _FakeSettings({'st/user_images_path': '/st/user/images'})
        with patch('src.settings_manager._get_settings', return_value=fake):
            clear_st_settings()
            assert load_st_user_images_path() == ''
            assert 'st/user_images_path' in fake.removed


class TestOptionalSamplingSettings:
    def test_defaults(self):
        fake = _FakeSettings()
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_api_settings()
        assert result['top_k'] == 0
        assert result['min_p'] == 0.0
        assert result['repeat_penalty'] == 1.0
        assert result['mirostat'] == 0
        assert result['mirostat_tau'] == 5.0
        assert result['mirostat_eta'] == 0.1
        assert result['dry_multiplier'] == 0.0
        assert result['dry_base'] == 1.75
        assert result['dry_allowed_length'] == 2
        assert result['dry_penalty_range'] == 0
        assert result['xtc_threshold'] == 0.1
        assert result['xtc_probability'] == 0.0
        assert result['typical_p'] == 1.0
        assert result['dynatemp_range'] == 0.0
        assert result['dynatemp_exponent'] == 1.0
        assert result['smoothing_factor'] == 0.0
        assert result['min_tokens_to_keep'] == 1

    def test_reads_stored_values(self):
        fake = _FakeSettings({
            'api/providers/Custom/top_k': 40,
            'api/providers/Custom/min_p': 0.08,
            'api/providers/Custom/repeat_penalty': 1.15,
            'api/providers/Custom/mirostat': 2,
            'api/providers/Custom/mirostat_tau': 3.0,
            'api/providers/Custom/dry_multiplier': 0.8,
            'api/providers/Custom/dry_base': 2.0,
            'api/providers/Custom/dry_allowed_length': 4,
            'api/providers/Custom/dry_penalty_range': 512,
            'api/providers/Custom/xtc_threshold': 0.15,
            'api/providers/Custom/xtc_probability': 0.5,
            'api/providers/Custom/typical_p': 0.9,
            'api/providers/Custom/dynatemp_range': 1.5,
            'api/providers/Custom/dynatemp_exponent': 2.0,
            'api/providers/Custom/smoothing_factor': 0.3,
            'api/providers/Custom/min_tokens_to_keep': 2,
        })
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_provider_settings('Custom')
        assert result['top_k'] == 40
        assert result['min_p'] == 0.08
        assert result['repeat_penalty'] == 1.15
        assert result['mirostat'] == 2
        assert result['mirostat_tau'] == 3.0
        assert result['dry_multiplier'] == 0.8
        assert result['dry_base'] == 2.0
        assert result['dry_allowed_length'] == 4
        assert result['dry_penalty_range'] == 512
        assert result['xtc_threshold'] == 0.15
        assert result['xtc_probability'] == 0.5
        assert result['typical_p'] == 0.9
        assert result['dynatemp_range'] == 1.5
        assert result['dynatemp_exponent'] == 2.0
        assert result['smoothing_factor'] == 0.3
        assert result['min_tokens_to_keep'] == 2

    def test_out_of_range_values_are_clamped(self):
        fake = _FakeSettings({
            'api/providers/Custom/top_k': 99999,
            'api/providers/Custom/min_p': 5.0,
            'api/providers/Custom/repeat_penalty': 9.0,
            'api/providers/Custom/mirostat': 99,
            'api/providers/Custom/mirostat_eta': 7.5,
            'api/providers/Custom/dry_base': 0.1,
            'api/providers/Custom/dry_allowed_length': -3,
            'api/providers/Custom/xtc_probability': 5,
            'api/providers/Custom/typical_p': 3.0,
            'api/providers/Custom/dynatemp_range': 99,
            'api/providers/Custom/min_tokens_to_keep': 0,
        })
        with patch('src.settings_manager._get_settings', return_value=fake):
            result = load_provider_settings('Custom')
        assert result['top_k'] == 10_000
        assert result['min_p'] == 1.0
        assert result['repeat_penalty'] == 3.0
        assert result['mirostat'] == 2
        assert result['mirostat_eta'] == 1.0
        assert result['dry_base'] == 1.0
        assert result['dry_allowed_length'] == 0
        assert result['xtc_probability'] == 1.0
        assert result['typical_p'] == 1.0
        assert result['dynatemp_range'] == 5.0
        assert result['min_tokens_to_keep'] == 1

    def test_save_does_not_reset_the_keys(self):
        fake = _FakeSettings()
        config = dict(load_provider_settings('Custom'))
        config['top_k'] = 40
        config['repeat_penalty'] = 1.2
        config['mirostat'] = 1
        with patch('src.settings_manager._get_settings', return_value=fake):
            save_provider_settings('Custom', config)
            result = load_provider_settings('Custom')
        assert result['top_k'] == 40
        assert result['repeat_penalty'] == 1.2
        assert result['mirostat'] == 1


class TestLLMPanelCoversAllKeys:
    def test_values_include_every_provider_key(self, qapp):
        """Missing keys are reset to defaults on save, so none may be absent.

        ``base_url``/``model`` live on the connection (API) panel instead.
        """
        from src.settings_manager import _PROVIDER_KEYS
        from src.ui.widgets.settings_dialog import _APIPanel, _LLMPanel

        panel = _LLMPanel({})
        try:
            values = panel.values()
        finally:
            panel.deleteLater()
        connection_keys = set(_APIPanel(['Custom'], 'Custom', {}).connection_values())
        missing = [
            k for k in _PROVIDER_KEYS
            if k not in values and k not in connection_keys
        ]
        assert missing == []

    def test_the_advanced_samplers_are_offered(self, qapp):
        from src.ui.widgets.settings_dialog import _LLMPanel

        panel = _LLMPanel({})
        try:
            values = panel.values()
        finally:
            panel.deleteLater()
        for key in (
            'mirostat', 'mirostat_tau', 'mirostat_eta',
            'dry_multiplier', 'dry_base', 'dry_allowed_length',
            'dry_penalty_range', 'xtc_threshold', 'xtc_probability',
            'typical_p', 'dynatemp_range', 'dynatemp_exponent',
            'smoothing_factor', 'min_tokens_to_keep',
        ):
            assert key in values, key

    def test_load_values_roundtrip(self, qapp):
        from src.ui.widgets.settings_dialog import _LLMPanel

        config = {
            'top_k': 40,
            'min_p': 0.08,
            'repeat_penalty': 1.15,
            'mirostat': 2,
            'mirostat_tau': 3.0,
            'mirostat_eta': 0.2,
            'dry_multiplier': 0.8,
            'dry_base': 2.0,
            'dry_allowed_length': 4,
            'dry_penalty_range': 512,
            'xtc_threshold': 0.15,
            'xtc_probability': 0.5,
            'typical_p': 0.9,
            'dynatemp_range': 1.5,
            'dynatemp_exponent': 2.0,
            'smoothing_factor': 0.3,
            'min_tokens_to_keep': 2,
        }
        panel = _LLMPanel({})
        try:
            panel.load_values(config)
            values = panel.values()
        finally:
            panel.deleteLater()
        for key, expected in config.items():
            assert values[key] == expected


class TestResetAllSettings:
    """reset_all_settings() must restore every dialog-managed setting."""

    @staticmethod
    def _dirty_all_settings() -> None:
        from src import ai_prompts

        save_provider_settings('LM Studio', {
            'base_url': 'http://changed:1234', 'api_key': 'sk-changed',
            'model': 'changed-model', 'temperature': 0.1, 'stop': ['a', 'b'],
        })
        save_provider_settings('Ollama', {'base_url': 'http://changed:5678'})
        save_provider_models('LM Studio', ['m1', 'm2'], 'http://changed:1234')
        save_macro_settings('Renamed', {'weather': 'rainy'})
        save_personas([
            {'id': 'p1', 'name': 'Other', 'text': 'other text'},
            {'id': 'p2', 'name': 'Second', 'text': 'second'},
        ])
        save_active_persona_id('p2')
        save_user_persona('persona text')
        ai_prompts.save_prompt('chat_system', 'custom chat prompt')
        save_system_templates([
            {'id': 'u1', 'name': 'Mine', 'content': 'c', 'post_history': 'ph'},
        ])
        save_active_system_template('u1')
        save_context_templates([{'id': 'c1', 'name': 'Ctx'}])
        save_active_context_template('c1')
        save_test_settings({'view_mode': 'visual_novel', 'auto_scroll': False})
        save_spellcheck_enabled(False)
        save_logging_enabled(False)
        save_font_size(20)

    def test_every_dialog_setting_returns_to_its_default(self, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src import ai_prompts
        from src.ai_client import PRESETS, preset_from_saved

        self._dirty_all_settings()
        reset_all_settings()

        # Provider state is back to a fresh install: the connection fields
        # fall back to the shipped preset, the numbers to the built-ins.
        cfg = preset_from_saved(load_provider_settings('LM Studio'))
        assert cfg.base_url == PRESETS['LM Studio'].base_url
        assert cfg.api_key == PRESETS['LM Studio'].api_key
        assert cfg.model == PRESETS['LM Studio'].model
        raw = load_provider_settings('LM Studio')
        assert raw['temperature'] == 1.0
        assert raw['stop'] == []
        assert load_provider_models('LM Studio') == []
        assert load_provider_settings('Ollama')['base_url'] == ''

        assert load_macro_settings() == {'user_name': 'User', 'macros': {}}
        personas = load_personas()
        assert len(personas) == 1
        assert personas[0]['id'] == 'default'
        assert personas[0]['text'] == ''
        assert load_active_persona_id() == 'default'
        assert load_user_persona() == ''

        assert ai_prompts.load_prompt('chat_system') == (
            ai_prompts.default_prompt('chat_system')
        )

        assert load_system_templates() == []
        assert load_active_system_template() == 'custom'
        assert load_context_templates() == []
        assert load_active_context_template() == 'default'

        assert load_test_settings() == DEFAULT_TEST_SETTINGS
        assert load_spellcheck_enabled() is True
        assert load_logging_enabled() is True
        assert load_font_size() == 13

    def test_reset_forgets_undecryptable_key_warnings(self, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.settings_manager import (
            _record_undecryptable_key,
            is_provider_undecryptable,
        )

        _record_undecryptable_key('LM Studio')
        assert is_provider_undecryptable('LM Studio')
        reset_all_settings()
        assert not is_provider_undecryptable('LM Studio')

    def test_reset_leaves_unrelated_settings_alone(self, monkeypatch):
        stored = {
            'ui/theme': 'light',
            'ui/window_geometry': 'abc123',
            'st/characters_path': 'C:/ST/characters',
            'test/active_lorebooks': '["book.json"]',
            'lorebooks/use_card_context': False,
        }
        fake = _FakeSettings(stored)
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        reset_all_settings()
        assert fake.values['ui/theme'] == 'light'
        assert fake.values['ui/window_geometry'] == 'abc123'
        assert fake.values['st/characters_path'] == 'C:/ST/characters'
        assert fake.values['test/active_lorebooks'] == '["book.json"]'
        assert fake.values['lorebooks/use_card_context'] is False


@pytest.fixture
def qapp():
    import os

    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app

