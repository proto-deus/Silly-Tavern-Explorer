"""Quality tests for the improved default prompts and structured sampling.

The default prompts are tuned for small local models: numbered short rules,
concrete output examples (few-shot), a strict "JSON starts here, ends here"
anchor, and a format reminder at the *end* of the user prompt where a small
model attends most.  These tests pin those properties so a rewrite cannot
silently drop them, plus the sampling clamp that keeps JSON replies
machine-readable.
"""
from __future__ import annotations

import json

import pytest

from src import ai_prompts
from src.ai_client import (
    AIClient,
    APIPreset,
    STRUCTURED_TASK_MAX_TEMPERATURE,
    _parse_tags,
    for_structured_output,
)
from src.ai_output import clean_tag, clean_tags
from src.card_models import CharacterCard


def _sample_card() -> CharacterCard:
    return CharacterCard(
        name='Aria',
        description='An elven mage.',
        personality='Curious',
        scenario='The Academy',
        first_mes='Hello there!',
    )


class TestJsonOnlyRule:
    def test_names_the_first_and_last_character(self):
        rendered = ai_prompts.substitute(ai_prompts.JSON_ONLY_RULE)
        assert '{ or [' in rendered
        assert '} or ]' in rendered
        assert 'code fences' in rendered

    def test_is_format_safe(self):
        # The literal braces are doubled so every template that embeds the
        # rule survives str.format.
        ai_prompts.JSON_ONLY_RULE.format_map({})


class TestSmallModelAnchors:
    """Examples and end-of-prompt reminders that keep small models on-schema."""

    def test_tags_prompt_shows_the_output_format(self):
        system, user = ai_prompts.build_tags_prompts(_sample_card())
        assert '["fantasy", "mage", "wise", "mentor"]' in system
        assert user.rstrip().endswith('Reply with only the JSON array of tags.')

    def test_missing_tags_prompt_shows_the_empty_case(self):
        system, user = ai_prompts.build_missing_tags_prompts(_sample_card())
        assert '[]' in system
        assert user.rstrip().endswith('(or [] if none).')

    def test_summary_prompt_reminds_output_shape(self):
        _system, user = ai_prompts.build_summary_prompts(_sample_card())
        assert 'Reply with the summary text only.' in user

    def test_alt_greetings_prompt_reminds_output_shape(self):
        _system, user = ai_prompts.build_alt_greetings_prompts(_sample_card())
        assert 'Reply with only the greeting text.' in user

    def test_fill_prompt_shows_a_concrete_example(self):
        system, user = ai_prompts.build_fill_prompts(
            _sample_card(), ['description', 'tags'],
        )
        assert '"description":' in system
        assert '"tags": ["fantasy", "explorer", "cartographer"]' in system
        assert user.rstrip().endswith(
            'Reply with only the JSON object containing these fields.',
        )

    def test_character_prompt_reminds_output_shape(self):
        _system, user = ai_prompts.build_character_prompts('a dwarf')
        assert 'Reply with only the JSON object.' in user

    def test_lorebook_prompt_shows_an_example_entry(self):
        system, user = ai_prompts.build_lorebook_prompts('a kingdom')
        assert '"The Sunken Gate"' in system
        assert '"insertion_order": 100' in system
        assert user.rstrip().endswith('Reply with only the JSON object of entries.')

    def test_lorebook_entry_prompt_reminds_output_shape(self):
        _system, user = ai_prompts.build_lorebook_entry_prompts(
            'The Keep', ['keep'],
        )
        assert 'Reply with only the entry text.' in user

    def test_attribute_update_prompt_shows_an_example(self):
        system, _user = ai_prompts.build_attribute_update_prompts(
            [{'name': 'Setting', 'value': 'the tavern'}], 'hi',
        )
        assert 'Setting: the old mill' in system
        assert 'NO CHANGES' in system

    def test_expression_classifier_prompt_shows_an_example(self):
        system, _user = ai_prompts.build_expression_classify_prompts(
            ['happy', 'sad'], 'text',
        )
        assert 'Example reply:' in system
        assert system.rstrip().endswith('happy')

    def test_reminders_survive_empty_optional_fields(self):
        """No length/extra values must leave dangling separator lines."""
        _system, user = ai_prompts.build_tags_prompts(_sample_card())
        assert 'approximately' not in user
        assert 'Additional instructions' not in user
        assert '</card_data>' in user

    def test_rules_are_numbered_for_scanability(self):
        system, _user = ai_prompts.build_tags_prompts(_sample_card())
        assert '\n1. ' in system
        assert '\n2. ' in system


class TestChatPrompts:
    def test_chat_system_keeps_identity_and_macros(self):
        system = ai_prompts.substitute(
            ai_prompts.DEFAULT_CHAT_SYSTEM, name='Aria',
        )
        assert 'You are roleplaying as Aria' in system
        assert '{{user}}' in system

    def test_chat_system_matches_conversation_language(self):
        assert 'language the conversation is already using' in (
            ai_prompts.DEFAULT_CHAT_SYSTEM
        )

    def test_chat_system_demands_character_agency_and_scene_movement(self):
        prompt = ai_prompts.DEFAULT_CHAT_SYSTEM
        assert 'not an assistant performing helpfulness' in prompt
        assert 'meaningful beat' in prompt
        assert 'never force a random twist' in prompt
        assert 'no paragraph quota' in prompt
        assert 'feelings or decisions for' in prompt

    def test_alternate_greeting_does_not_clone_the_original_format(self):
        prompt = ai_prompts.DEFAULT_ALT_GREETINGS_SYSTEM
        assert 'do not copy the original greeting' in prompt
        assert 'paragraph shape' in prompt
        assert 'emotional register' in prompt
        assert 'immediate want' in prompt

    def test_detailed_style_adds_depth_without_purple_prose(self):
        detail = ai_prompts.style_instruction('Detailed')
        assert 'relevant detail' in detail
        assert 'not padding' in detail
        poetic = ai_prompts.style_instruction('Poetic')
        assert 'precise, fresh images' in poetic
        assert 'avoid piling on metaphors' in poetic

    def test_impersonate_matches_user_style(self):
        assert 'mirror the length and style' in (
            ai_prompts.DEFAULT_IMPERSONATE_USER
        )

    def test_memory_summary_targets_chat_language(self):
        assert 'same language as the conversation' in (
            ai_prompts.DEFAULT_MEMORY_SUMMARY_SYSTEM
        )


class TestCompletePromptContracts:
    def test_every_default_template_uses_only_supported_placeholders(self):
        for key in ai_prompts.PROMPT_KEYS:
            assert ai_prompts.unknown_placeholders(
                key, ai_prompts.default_prompt(key),
            ) == [], key

    def test_every_system_prompt_has_an_explicit_output_contract(self):
        contracts = {
            'tags_system': 'JSON array',
            'missing_tags_system': 'JSON array',
            'summary_system': 'Output only the summary',
            'alt_greetings_system': 'Output only the greeting text',
            'character_system': 'Return syntactically valid JSON',
            'chat_system': 'Output only the roleplay reply itself',
            'fill_system': 'exactly the requested field keys',
            'wizard_system': 'Output only the question itself',
            'memory_summary_system': 'Output only the bullets',
            'objectives_system': 'Return exactly the requested number',
            'objectives_status_system': 'Output only the completion lines',
            'attribute_update_system': 'Output only the update lines',
            'expression_classify_system': 'Output only the label',
            'lorebook_system': 'Complete example of the required JSON shape',
            'lorebook_entry_system': 'Output ONLY the entry content',
        }
        system_keys = {
            key for key in ai_prompts.PROMPT_KEYS if key.endswith('_system')
        }
        assert set(contracts) == system_keys
        for key, marker in contracts.items():
            assert marker in ai_prompts.default_prompt(key), key

    def test_character_schema_example_is_valid_json(self):
        system, _user = ai_prompts.build_character_prompts(
            'a grumpy lighthouse keeper',
        )
        start = system.index('{\n  "spec": "chara_card_v2"')
        example, _end = json.JSONDecoder().raw_decode(system[start:])
        assert example['spec'] == 'chara_card_v2'
        assert example['data']['alternate_greetings']
        assert example['data']['extensions'] == {
            'talkativeness': 0.5, 'fav': False,
        }

    def test_lorebook_schema_example_is_valid_json(self):
        system, _user = ai_prompts.build_lorebook_prompts('a harbour')
        start = system.index('{"name": "Harbour Lore"')
        example, _end = json.JSONDecoder().raw_decode(system[start:])
        assert set(example) == {'name', 'description', 'entries'}
        entry = example['entries'][0]
        assert set(entry) == {'name', 'keys', 'content', 'insertion_order'}
        assert not {'gate', 'magic', 'king'} & set(entry['keys'])

    def test_fill_guide_covers_every_generatable_field(self):
        fields = (
            'description', 'personality', 'scenario', 'first_mes',
            'mes_example', 'creator_notes', 'system_prompt',
            'post_history_instructions', 'tags', 'alternate_greetings',
        )
        for field in fields:
            assert f'- {field}:' in ai_prompts.DEFAULT_FILL_SYSTEM

    def test_guided_character_path_renders_schema_and_macros(self):
        system, _user = ai_prompts.build_character_from_answers(
            {'name': 'Aria'},
            templates={'character_system': ai_prompts.DEFAULT_CHARACTER_SYSTEM},
        )
        assert system == ai_prompts.substitute(ai_prompts.DEFAULT_CHARACTER_SYSTEM)
        assert '\n{\n  "spec": "chara_card_v2"' in system
        assert '\n{{\n  "spec"' not in system
        assert '{{user}}: ' in system
        assert '{{{{user}}}}' not in system

    def test_character_styles_do_not_add_double_punctuation(self):
        for style in ai_prompts.WRITING_STYLES:
            _system, user = ai_prompts.build_character_prompts(
                'a cartographer', style=style,
                templates={
                    'character_system': 'SYS',
                    'character_user': '{extra}',
                },
            )
            assert '..' not in user, style
            _system, wizard_user = ai_prompts.build_character_from_answers(
                {'name': 'Aria'}, templates={'character_system': 'SYS'},
                style=style,
            )
            assert '..' not in wizard_user, style

    def test_mode_prompts_explicitly_override_normal_reply_role(self):
        assert 'explicit exception' in ai_prompts.DEFAULT_IMPERSONATE_USER
        assert 'next user-role message' in ai_prompts.DEFAULT_IMPERSONATE_USER
        assert 'explicit exception' in ai_prompts.DEFAULT_CONTINUE_USER
        assert 'most recent assistant message' in ai_prompts.DEFAULT_CONTINUE_USER


class TestStructuredSampling:
    def test_high_temperature_is_clamped(self):
        preset = APIPreset(
            name='t', base_url='http://localhost:1/v1', api_key='', model='m',
            temperature=1.3,
        )
        clamped = for_structured_output(preset)
        assert clamped is not preset
        assert clamped.temperature == STRUCTURED_TASK_MAX_TEMPERATURE

    def test_low_temperature_is_untouched(self):
        preset = APIPreset(
            name='t', base_url='http://localhost:1/v1', api_key='', model='m',
            temperature=0.3,
        )
        assert for_structured_output(preset) is preset

    def test_exactly_at_the_ceiling_is_untouched(self):
        preset = APIPreset(
            name='t', base_url='http://localhost:1/v1', api_key='', model='m',
            temperature=STRUCTURED_TASK_MAX_TEMPERATURE,
        )
        assert for_structured_output(preset) is preset

    def test_clamp_only_touches_temperature(self):
        preset = APIPreset(
            name='t', base_url='http://localhost:1/v1', api_key='k', model='m',
            temperature=1.5, max_tokens=123, min_p=0.05,
        )
        clamped = for_structured_output(preset)
        assert clamped.max_tokens == 123
        assert clamped.min_p == 0.05
        assert clamped.model == 'm'
        assert clamped.api_key == 'k'

    def _client(self, temperature: float) -> AIClient:
        return AIClient(APIPreset(
            name='t', base_url='http://localhost:1/v1', api_key='', model='m',
            temperature=temperature,
        ))

    def test_context_manager_swaps_and_restores(self):
        client = self._client(1.2)
        with client._structured_sampling():
            assert client.preset.temperature == STRUCTURED_TASK_MAX_TEMPERATURE
        assert client.preset.temperature == 1.2

    def test_context_manager_restores_after_error(self):
        client = self._client(1.2)
        with pytest.raises(RuntimeError):
            with client._structured_sampling():
                raise RuntimeError('boom')
        assert client.preset.temperature == 1.2

    def test_generate_tags_generates_at_clamped_temperature(self, monkeypatch):
        client = self._client(1.4)
        seen = {}

        def fake_generate(self, system_prompt, user_prompt, stream=False):
            seen['temperature'] = self.preset.temperature
            return '["a", "b"]'

        monkeypatch.setattr(AIClient, 'generate', fake_generate)
        tags = client.generate_tags(_sample_card())
        assert tags == ['a', 'b']
        assert seen['temperature'] == STRUCTURED_TASK_MAX_TEMPERATURE
        # The creative preset is restored afterwards.
        assert client.preset.temperature == 1.4

    def test_generate_summary_keeps_creative_temperature(self, monkeypatch):
        client = self._client(1.4)
        seen = {}

        def fake_generate(self, system_prompt, user_prompt, stream=False):
            seen['temperature'] = self.preset.temperature
            return 'summary'

        monkeypatch.setattr(AIClient, 'generate', fake_generate)
        client.generate_summary(_sample_card())
        assert seen['temperature'] == 1.4


class TestSmallModelTagSalvage:
    """Small models wrap tags in quotes or list markers; keep the tag."""

    def test_quoted_tag_is_kept(self):
        assert clean_tag('"fantasy"') == 'fantasy'
        assert clean_tag("'mage'") == 'mage'

    def test_bulleted_tag_is_kept(self):
        assert clean_tag('- mage') == 'mage'
        assert clean_tag('* ranger') == 'ranger'

    def test_numbered_tag_is_kept(self):
        assert clean_tag('1. fantasy') == 'fantasy'
        assert clean_tag('12) dragon') == 'dragon'

    def test_tag_starting_with_a_number_survives(self):
        assert clean_tag('1984') == '1984'
        assert clean_tag('3d') == '3d'

    def test_marker_only_tag_is_dropped(self):
        assert clean_tag('-') == ''
        assert clean_tag('***') == ''
        assert clean_tag('...') == ''

    def test_numbered_list_reply_parses(self):
        assert _parse_tags('["1. fantasy", "- mage", \'"cleric"\']') == [
            'fantasy', 'mage', 'cleric',
        ]

    def test_clean_tags_dedupes_after_salvage(self):
        assert clean_tags(['"mage"', 'mage', '1. mage']) == ['mage']
