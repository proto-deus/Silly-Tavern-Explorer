"""Tests for the per-provider capability table and the settings warnings.

The app talks to every backend through the same OpenAI-compatible
``/chat/completions`` endpoint, but the backends do not agree on which
parameters they implement.  ``src.provider_capabilities`` holds that
knowledge, and the settings dialog uses it to flag the settings the
selected provider will not honour.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


# ---------------------------------------------------------------------------
# The provider list
# ---------------------------------------------------------------------------

class TestProviderList:
    def test_the_common_local_servers_are_profiles(self):
        from src.ai_client import PRESETS

        for name in (
            'LM Studio', 'Ollama', 'text-generation-webui', 'KoboldCpp',
            'llama.cpp', 'vLLM', 'Jan', 'GPT4All', 'LocalAI',
        ):
            assert name in PRESETS, name
            assert PRESETS[name].base_url, name

    def test_the_common_remote_apis_are_profiles(self):
        from src.ai_client import PRESETS

        for name in (
            'OpenRouter', 'OpenAI', 'Gemini', 'Mistral', 'DeepSeek',
            'Groq', 'xAI Grok',
        ):
            assert name in PRESETS, name
            assert PRESETS[name].base_url.startswith('https://'), name

    def test_the_local_servers_point_at_loopback(self):
        from src.ai_client import PRESETS, is_cleartext_remote

        for name in (
            'LM Studio', 'Ollama', 'text-generation-webui', 'KoboldCpp',
            'llama.cpp', 'vLLM', 'Jan', 'GPT4All', 'LocalAI',
        ):
            assert not is_cleartext_remote(PRESETS[name].base_url), name

    def test_the_local_servers_carry_a_placeholder_key(self):
        """A dummy key makes the server send "Authorization: Bearer"."""
        from src.ai_client import PRESETS

        for name in (
            'LM Studio', 'Ollama', 'text-generation-webui', 'KoboldCpp',
            'llama.cpp', 'vLLM', 'Jan', 'GPT4All', 'LocalAI',
        ):
            assert PRESETS[name].api_key, name

    def test_every_profile_is_in_the_capability_table(self):
        """A profile without an entry would be flagged as "supports everything"."""
        from src.ai_client import PRESETS
        from src.provider_capabilities import PROVIDER_SUPPORT

        for name in PRESETS:
            if name == 'Custom':
                continue
            assert name in PROVIDER_SUPPORT, name

    def test_custom_is_the_escape_hatch(self):
        """An unknown endpoint cannot be judged, so nothing is flagged."""
        from src.provider_capabilities import unsupported_settings

        assert unsupported_settings('Custom') == set()


# ---------------------------------------------------------------------------
# The capability table
# ---------------------------------------------------------------------------

class TestUnsupportedSettings:
    def test_ollama_has_no_llama_cpp_samplers(self):
        from src.provider_capabilities import unsupported_settings

        unsupported = unsupported_settings('Ollama')
        assert 'top_k' in unsupported
        assert 'min_p' in unsupported
        assert 'repeat_penalty' in unsupported
        assert 'mirostat' in unsupported
        assert 'dry_multiplier' in unsupported

    def test_openai_rejects_the_extra_samplers(self):
        from src.provider_capabilities import unsupported_settings

        unsupported = unsupported_settings('OpenAI')
        for key in ('top_k', 'min_p', 'repeat_penalty', 'mirostat',
                    'dry_multiplier', 'xtc_probability', 'typical_p',
                    'dynatemp_range', 'smoothing_factor', 'min_tokens_to_keep'):
            assert key in unsupported, key

    def test_lm_studio_only_lacks_min_p(self):
        from src.provider_capabilities import unsupported_settings

        unsupported = unsupported_settings('LM Studio')
        assert 'min_p' in unsupported
        # It documents top_k and repeat_penalty.
        assert 'top_k' not in unsupported
        assert 'repeat_penalty' not in unsupported

    def test_llama_cpp_supports_everything(self):
        from src.provider_capabilities import unsupported_settings

        assert unsupported_settings('llama.cpp') == set()

    def test_koboldcpp_supports_almost_everything(self):
        from src.provider_capabilities import unsupported_settings

        assert unsupported_settings('KoboldCpp') == {'min_tokens_to_keep'}

    def test_textgen_supports_most_of_them(self):
        from src.provider_capabilities import unsupported_settings

        assert unsupported_settings('text-generation-webui') == {
            'dynatemp_range', 'dry_penalty_range', 'min_tokens_to_keep',
        }

    def test_gpt4all_rejects_the_penalties_and_the_seed(self):
        from src.provider_capabilities import unsupported_settings

        unsupported = unsupported_settings('GPT4All')
        for key in ('frequency_penalty', 'presence_penalty', 'seed', 'stop',
                    'top_k', 'repeat_penalty', 'mirostat'):
            assert key in unsupported, key

    def test_mistral_calls_the_seed_random_seed(self):
        from src.provider_capabilities import request_key, unsupported_settings

        assert request_key('Mistral', 'seed') == 'random_seed'
        assert 'seed' not in unsupported_settings('Mistral')

    def test_the_repetition_penalty_spelling_follows_the_backend(self):
        from src.provider_capabilities import request_key

        # The llama.cpp family calls it repeat_penalty...
        for name in ('LM Studio', 'llama.cpp', 'LocalAI', 'KoboldCpp'):
            assert request_key(name, 'repeat_penalty') == 'repeat_penalty', name
        # ...everyone else repetition_penalty.
        for name in ('OpenRouter', 'Mistral', 'vLLM', 'text-generation-webui'):
            assert request_key(name, 'repeat_penalty') == 'repetition_penalty', name

    def test_the_advanced_samplers_use_each_servers_own_names(self):
        from src.provider_capabilities import request_key

        # Mirostat: llama.cpp calls it mirostat, the others mirostat_mode.
        assert request_key('llama.cpp', 'mirostat') == 'mirostat'
        for name in ('KoboldCpp', 'text-generation-webui'):
            assert request_key(name, 'mirostat') == 'mirostat_mode', name
        # Typical P: KoboldCpp calls it "typical".
        assert request_key('KoboldCpp', 'typical_p') == 'typical'
        assert request_key('llama.cpp', 'typical_p') == 'typical_p'
        # The DRY look-back and the kept tokens.
        assert request_key('llama.cpp', 'dry_penalty_range') == 'dry_penalty_last_n'
        assert request_key('KoboldCpp', 'dry_penalty_range') == 'dry_penalty_last_n'
        assert request_key('llama.cpp', 'min_tokens_to_keep') == 'min_keep'
        assert request_key('LocalAI', 'min_tokens_to_keep') == 'n_keep'

    def test_the_strict_providers_are_known(self):
        from src.provider_capabilities import rejects_unknown_parameters

        for name in ('OpenAI', 'Mistral', 'GPT4All'):
            assert rejects_unknown_parameters(name) is True, name
        for name in ('Ollama', 'LM Studio', 'llama.cpp', 'DeepSeek'):
            assert rejects_unknown_parameters(name) is False, name


# ---------------------------------------------------------------------------
# The request body
# ---------------------------------------------------------------------------

class TestPayloadFollowsTheProvider:
    def _payload(self, provider: str, **kwargs):
        from src.ai_client import AIClient, APIPreset

        preset = APIPreset(name=provider, base_url='u', api_key='', model='m',
                            **kwargs)
        client = AIClient(preset)
        return client._build_payload([{'role': 'user', 'content': 'x'}], stream=False)

    def test_an_unsupported_sampler_is_left_out(self):
        payload = self._payload(
            'Ollama', top_k=40, min_p=0.05, repeat_penalty=1.1,
        )
        assert 'top_k' not in payload
        assert 'min_p' not in payload
        assert 'repeat_penalty' not in payload

    def test_the_supported_samplers_still_go_out(self):
        payload = self._payload(
            'Ollama', seed=7, stop=['<|end|>'], frequency_penalty=0.2,
            presence_penalty=0.3,
        )
        assert payload['seed'] == 7
        assert payload['stop'] == ['<|end|>']
        assert payload['frequency_penalty'] == 0.2
        assert payload['presence_penalty'] == 0.3

    def test_the_repetition_penalty_uses_the_backends_spelling(self):
        payload = self._payload('OpenRouter', repeat_penalty=1.1)
        assert payload['repetition_penalty'] == 1.1
        assert 'repeat_penalty' not in payload

    def test_mistral_gets_a_random_seed(self):
        payload = self._payload('Mistral', seed=7)
        assert payload['random_seed'] == 7
        assert 'seed' not in payload

    def test_gpt4all_never_gets_a_rejected_parameter(self):
        """GPT4All answers an unknown parameter with a 400."""
        payload = self._payload(
            'GPT4All', seed=7, stop=['x'], frequency_penalty=0.5,
            presence_penalty=0.5, top_k=40, repeat_penalty=1.1,
        )
        for key in (
            'seed', 'stop', 'frequency_penalty', 'presence_penalty',
            'top_k', 'repeat_penalty',
        ):
            assert key not in payload

    def test_custom_keeps_sending_everything(self):
        """An unknown endpoint keeps the old behaviour: send and let it decide."""
        payload = self._payload(
            'Custom', top_k=40, min_p=0.05, repeat_penalty=1.1, seed=7,
        )
        assert payload['top_k'] == 40
        assert payload['min_p'] == 0.05
        assert payload['repeat_penalty'] == 1.1
        assert payload['seed'] == 7


# ---------------------------------------------------------------------------
# The settings dialog
# ---------------------------------------------------------------------------

class TestSettingsWarnings:
    def _panel(self, qapp):
        from src.ui.widgets.settings_dialog import _LLMPanel

        return _LLMPanel({})

    def _flagged(self, panel) -> set[str]:
        return {
            key for key, (label, _w, _text, _tip) in panel._rows.items()
            if 'not supported' in label.text()
        }

    def _greyed(self, panel) -> set[str]:
        return {
            key for key, (_label, widget, _text, _tip) in panel._rows.items()
            if not widget.isEnabled()
        }

    def test_the_rows_are_flagged_for_the_provider(self, qapp):
        panel = self._panel(qapp)
        try:
            panel.set_provider('Ollama')
            flagged = self._flagged(panel)
            assert 'top_k' in flagged
            assert 'min_p' in flagged
            assert 'mirostat' in flagged
            assert 'Ollama' in panel._rows['top_k'][0].text()

            panel.set_provider('LM Studio')
            flagged = self._flagged(panel)
            assert 'min_p' in flagged
            # It has no llama.cpp-only samplers either.
            assert 'mirostat' in flagged

            panel.set_provider('Custom')
            assert self._flagged(panel) == set()
        finally:
            panel.deleteLater()

    def test_llama_cpp_supports_everything(self, qapp):
        panel = self._panel(qapp)
        try:
            panel.set_provider('llama.cpp')
            assert self._flagged(panel) == set()
            assert self._greyed(panel) == set()
        finally:
            panel.deleteLater()

    def test_the_unsupported_settings_are_greyed_out(self, qapp):
        panel = self._panel(qapp)
        try:
            panel.set_provider('OpenAI')
            greyed = self._greyed(panel)
            assert 'mirostat' in greyed
            assert 'dry_multiplier' in greyed
            assert 'xtc_probability' in greyed
            # The OpenAI standard settings stay editable.
            assert 'top_p' not in greyed
            assert 'temperature' not in greyed
            assert 'seed' not in greyed
        finally:
            panel.deleteLater()

    def test_unchecking_the_box_enables_them_again(self, qapp):
        panel = self._panel(qapp)
        try:
            panel.set_provider('OpenAI')
            assert 'mirostat' in self._greyed(panel)

            panel._grey_unsupported.setChecked(False)
            assert self._greyed(panel) == set()
            # The warning is still there.
            assert 'mirostat' in self._flagged(panel)
        finally:
            panel.deleteLater()

    def test_the_box_is_untouched_by_a_provider_change(self, qapp):
        panel = self._panel(qapp)
        try:
            panel._grey_unsupported.setChecked(False)
            panel.set_provider('OpenAI')
            assert panel._grey_unsupported.isChecked() is False
            assert self._greyed(panel) == set()
        finally:
            panel.deleteLater()

    def test_switching_providers_clears_the_previous_flags(self, qapp):
        panel = self._panel(qapp)
        try:
            panel.set_provider('GPT4All')
            assert 'seed' in self._flagged(panel)
            panel.set_provider('LM Studio')
            assert 'seed' not in self._flagged(panel)
            assert 'Seed (-1 = random):' == panel._rows['seed'][0].text()
        finally:
            panel.deleteLater()

    def test_the_banner_sums_up_the_unsupported_settings(self, qapp):
        panel = self._panel(qapp)
        try:
            panel.set_provider('Ollama')
            assert not panel._provider_note.isHidden()
            note = panel._provider_note.text()
            assert 'Ollama' in note
            assert 'Top K' in note
            assert 'Min P' in note
            # A whole feature is named by its name, not by its four rows.
            assert 'DRY' in note
            assert 'Mirostat' in note
            assert 'XTC' in note
        finally:
            panel.deleteLater()

    def test_no_banner_for_a_provider_that_supports_everything(self, qapp):
        panel = self._panel(qapp)
        try:
            panel.set_provider('llama.cpp')
            assert panel._provider_note.isHidden()
        finally:
            panel.deleteLater()

    def test_the_strict_providers_warn_about_a_rejection(self, qapp):
        panel = self._panel(qapp)
        try:
            panel.set_provider('OpenAI')
            tooltip = panel._rows['top_k'][1].toolTip()
            assert 'rejected' in tooltip
        finally:
            panel.deleteLater()

    def test_the_lenient_providers_warn_about_being_ignored(self, qapp):
        panel = self._panel(qapp)
        try:
            panel.set_provider('Ollama')
            tooltip = panel._rows['top_k'][1].toolTip()
            assert 'ignore' in tooltip
        finally:
            panel.deleteLater()

    def test_the_original_tooltip_is_restored(self, qapp):
        panel = self._panel(qapp)
        try:
            original = panel._rows['stop'][1].toolTip()
            assert 'stopping strings' in original
            panel.set_provider('GPT4All')
            assert panel._rows['stop'][1].toolTip() != original
            panel.set_provider('Ollama')
            assert panel._rows['stop'][1].toolTip() == original
        finally:
            panel.deleteLater()

    def test_the_greyed_settings_keep_their_value(self, qapp):
        panel = self._panel(qapp)
        try:
            panel._mirostat.setValue(2)
            panel.set_provider('OpenAI')
            assert panel._mirostat.value() == 2
        finally:
            panel.deleteLater()
