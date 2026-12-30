from __future__ import annotations

import json

from src.chat_sessions import (
    DEFAULT_ATTRIBUTE_NAMES,
    FLAGS_VERSION,
    ChatSessionStore,
    apply_attribute_updates,
    auto_title,
    default_attributes,
    drop_memories_from,
    new_attribute_entry,
    new_memory_entry,
    new_objective_entry,
    normalize_attributes,
    normalize_author_note,
    normalize_memories,
    normalize_objectives,
    parse_attribute_updates,
    parse_objectives_reply,
    parse_objectives_status_reply,
    session_flags,
)


class TestChatSessionStore:
    def test_save_and_load_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        sid = 'abc123'
        messages = [{'role': 'user', 'content': 'hi'}, {'role': 'assistant', 'content': 'hello'}]
        store.save_session(1, sid, 'Greeting', messages)
        data = store.load_session(1, sid)
        assert data is not None
        assert data['id'] == sid
        assert data['char_id'] == 1
        assert data['title'] == 'Greeting'
        assert data['messages'] == messages

    def test_created_at_preserved_across_saves(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'One', [])
        first = store.load_session(1, 's')
        store.save_session(1, 's', 'Two', [{'role': 'user', 'content': 'x'}])
        second = store.load_session(1, 's')
        assert second['created_at'] == first['created_at']
        assert second['title'] == 'Two'

    def test_list_sessions_newest_first(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 'a', 'Older', [])
        store.save_session(1, 'b', 'Newer', [])
        store.save_session(2, 'c', 'Other card', [])
        ids = [s['id'] for s in store.list_sessions(1)]
        assert ids == ['b', 'a']
        assert [s['id'] for s in store.list_sessions(2)] == ['c']

    def test_delete_session(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [])
        assert store.delete_session(1, 's') is True
        assert store.load_session(1, 's') is None
        assert store.delete_session(1, 'missing') is False

    def test_load_missing_returns_none(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        assert store.load_session(1, 'nope') is None

    def test_list_sessions_ignores_corrupt_files(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 'good', 'T', [])
        (tmp_path / '1' / 'bad.json').write_text('{not json', encoding='utf-8')
        assert [s['id'] for s in store.list_sessions(1)] == ['good']

    def test_memories_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        mem = new_memory_entry('Met Bob.')
        store.save_session(1, 's', 'T', [], memories=[mem])
        data = store.load_session(1, 's')
        assert data is not None
        assert len(data['memories']) == 1
        assert data['memories'][0]['content'] == 'Met Bob.'

    def test_memories_defaults_empty(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [])
        data = store.load_session(1, 's')
        assert data is not None
        assert data['memories'] == []

    def test_legacy_memory_migration(self, tmp_path):
        import json
        # Write a file with the old 'memory' string field.
        char_dir = tmp_path / '1'
        char_dir.mkdir(parents=True, exist_ok=True)
        legacy = {
            'id': 'legacy', 'title': 'Old', 'messages': [],
            'memory': 'Remember this.', 'created_at': '', 'updated_at': '',
        }
        (char_dir / 'legacy.json').write_text(
            json.dumps(legacy), encoding='utf-8',
        )
        store = ChatSessionStore(tmp_path)
        data = store.load_session(1, 'legacy')
        memories = normalize_memories(data)
        assert len(memories) == 1
        assert memories[0]['content'] == 'Remember this.'
        assert memories[0]['source'] == 'manual'

    def test_auto_summarize_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [], auto_summarize=True)
        data = store.load_session(1, 's')
        assert data is not None
        assert data['auto_summarize'] is True

    def test_list_includes_created_at_and_memory_count(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 'a', 'T1', [], memories=[new_memory_entry('x')])
        sessions = store.list_sessions(1)
        assert sessions[0]['created_at']
        assert sessions[0]['memory_count'] == 1

    def test_memory_end_index_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        mem = new_memory_entry('Bob likes cake.', source='auto', end_index=3)
        store.save_session(1, 's', 'T', [], memories=[mem])
        data = store.load_session(1, 's')
        assert data is not None
        assert data['memories'][0]['end_index'] == 3

    def test_memory_end_index_omitted_when_none(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [], memories=[new_memory_entry('manual note')])
        data = store.load_session(1, 's')
        assert data is not None
        assert 'end_index' not in data['memories'][0]


class TestDropMemoriesFrom:
    def test_drops_entries_at_or_after_index(self):
        memories = [
            new_memory_entry('old', source='auto', end_index=1),
            new_memory_entry('newer', source='auto', end_index=3),
        ]
        kept = drop_memories_from(memories, 2)
        assert [m['content'] for m in kept] == ['old']

    def test_keeps_manual_entries_without_index(self):
        memories = [
            new_memory_entry('manual note'),
            new_memory_entry('summarized', source='auto', end_index=5),
        ]
        kept = drop_memories_from(memories, 0)
        assert [m['content'] for m in kept] == ['manual note']

    def test_no_change_when_nothing_to_drop(self):
        memories = [new_memory_entry('old', source='auto', end_index=1)]
        kept = drop_memories_from(memories, 2)
        assert kept == memories

    def test_empty(self):
        assert drop_memories_from([], 0) == []


class TestAutoTitle:
    def test_uses_first_user_message(self):
        messages = [
            {'role': 'assistant', 'content': 'hi'},
            {'role': 'user', 'content': 'Tell me about yourself'},
        ]
        assert auto_title(messages) == 'Tell me about yourself'

    def test_truncates_long_message(self):
        messages = [{'role': 'user', 'content': 'x' * 100}]
        assert len(auto_title(messages)) == 60

    def test_fallback_when_no_user_message(self):
        assert auto_title([{'role': 'assistant', 'content': 'hi'}]) == 'New chat'
        assert auto_title([], fallback='Empty') == 'Empty'


class TestSessionPromptKnobs:
    """Author's Note / jailbreak / persona persistence (ST feature parity)."""

    def test_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        note = {'text': 'Slow pace.', 'depth': 6, 'role': 'user'}
        store.save_session(
            1, 's', 'T', [],
            author_note=note, jailbreak='Stay evil.', persona_id='p1',
            system_template='st:Roleplay - Simple',
        )
        data = store.load_session(1, 's')
        assert data is not None
        assert data['author_note'] == note
        assert data['jailbreak'] == 'Stay evil.'
        assert data['persona_id'] == 'p1'
        assert data['system_template'] == 'st:Roleplay - Simple'

    def test_none_keeps_existing_values(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(
            1, 's', 'T', [],
            author_note={'text': 'Keep me', 'depth': 4, 'role': 'system'},
            jailbreak='JB', persona_id='p9', system_template='user:tpl',
        )
        store.save_session(1, 's', 'T', [])
        data = store.load_session(1, 's')
        assert data['author_note']['text'] == 'Keep me'
        assert data['jailbreak'] == 'JB'
        assert data['persona_id'] == 'p9'
        assert data['system_template'] == 'user:tpl'

    def test_explicit_empty_clears(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [], jailbreak='JB')
        store.save_session(1, 's', 'T', [], author_note={'text': '', 'depth': 4, 'role': 'system'}, jailbreak='')
        data = store.load_session(1, 's')
        assert data['author_note']['text'] == ''
        assert data['jailbreak'] == ''

    def test_defaults_present_on_plain_sessions(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [])
        data = store.load_session(1, 's')
        assert data['author_note'] == {'text': '', 'depth': 4, 'role': 'system'}
        assert data['jailbreak'] == ''
        assert data['persona_id'] == ''
        assert data['system_template'] == ''


class TestVnBackdropState:
    """Per-chat visual-novel backdrop persistence."""

    def test_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [], vn_backdrop='beach.png')
        data = store.load_session(1, 's')
        assert data['vn_backdrop'] == 'beach.png'

    def test_none_keeps_the_existing_backdrop(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [], vn_backdrop='beach.png')
        store.save_session(1, 's', 'T', [])
        assert store.load_session(1, 's')['vn_backdrop'] == 'beach.png'

    def test_explicit_empty_clears(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [], vn_backdrop='beach.png')
        store.save_session(1, 's', 'T', [], vn_backdrop='')
        assert store.load_session(1, 's')['vn_backdrop'] == ''

    def test_default_on_plain_sessions(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [])
        assert store.load_session(1, 's')['vn_backdrop'] == ''


class TestNormalizeAuthorNote:
    def test_none(self):
        assert normalize_author_note(None) == {'text': '', 'depth': 4, 'role': 'system'}

    def test_string_becomes_text(self):
        assert normalize_author_note('Note.') == {'text': 'Note.', 'depth': 4, 'role': 'system'}

    def test_full_dict(self):
        note = normalize_author_note({'text': 'x', 'depth': 2, 'role': 'assistant'})
        assert note == {'text': 'x', 'depth': 2, 'role': 'assistant'}

    def test_out_of_range_and_bad_role(self):
        note = normalize_author_note({'text': 'x', 'depth': 500, 'role': 'narrator'})
        assert note['depth'] == 99
        assert note['role'] == 'system'

    def test_corrupt_values(self):
        note = normalize_author_note({'text': 5, 'depth': 'lots', 'role': None})
        assert note['depth'] == 4
        assert note['role'] == 'system'


class TestAttributeHelpers:
    def test_default_attributes(self):
        attrs = default_attributes()
        assert [a['name'] for a in attrs] == list(DEFAULT_ATTRIBUTE_NAMES)
        assert all(a['value'] == '' for a in attrs)
        assert all(a['id'] for a in attrs)
        assert all(a['description'] for a in attrs)
        assert all(a['enabled'] for a in attrs)
        assert attrs[1]['description'] == "{{char}}'s current emotional state."

    def test_default_names_use_char_macros(self):
        # Names follow the app-wide {{char}} / {{user}} macro convention.
        assert '{{char}} mood' in DEFAULT_ATTRIBUTE_NAMES
        assert not any(n.startswith('Char ') for n in DEFAULT_ATTRIBUTE_NAMES)

    def test_new_attribute_entry(self):
        entry = new_attribute_entry('  Char mood ', ' smug ', '  mood notes ')
        assert entry['name'] == 'Char mood'
        assert entry['value'] == ' smug '
        assert entry['description'] == '  mood notes '
        assert entry['id']
        assert entry['enabled'] is True
        assert entry['updated_at'] == ''

    def test_new_attribute_entry_can_start_disabled(self):
        entry = new_attribute_entry('Setting', enabled=False)
        assert entry['enabled'] is False

    def test_description_defaults_empty(self):
        entry = new_attribute_entry('Custom')
        assert entry['description'] == ''

    def test_normalize_skips_garbage(self):
        attrs = normalize_attributes({'attributes': [
            'nope', {'value': 'x'}, {'name': 'Setting', 'value': 'tavern'},
            {'name': 'Setting', 'value': 'dup'}, None,
        ]})
        assert [a['name'] for a in attrs] == ['Setting']
        assert attrs[0]['value'] == 'tavern'

    def test_normalize_missing_key(self):
        assert normalize_attributes({}) == []
        assert normalize_attributes(None) == []
        assert normalize_attributes({'attributes': 'oops'}) == []

    def test_normalize_keeps_enabled_flag(self):
        attrs = normalize_attributes({'attributes': [
            {'name': 'Setting', 'value': 'x'},
            {'name': 'Char mood', 'value': 'y', 'enabled': False},
        ]})
        assert [a['enabled'] for a in attrs] == [True, False]


class TestAttributeSessionStore:
    def test_attributes_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        attrs = [
            new_attribute_entry('Setting', 'the tavern', 'Where the scene takes place.'),
            new_attribute_entry('Char mood', 'happy'),
        ]
        store.save_session(1, 's', 'T', [], attributes=attrs)
        data = store.load_session(1, 's')
        assert [(a['name'], a['value']) for a in data['attributes']] == [
            ('Setting', 'the tavern'), ('Char mood', 'happy'),
        ]
        assert data['attributes'][0]['description'] == 'Where the scene takes place.'
        assert data['attributes'][1]['description'] == ''

    def test_attributes_default_empty(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [])
        data = store.load_session(1, 's')
        assert data['attributes'] == []
        assert data['auto_update_attributes'] is True
        assert data['auto_summarize'] is True

    def test_attributes_enabled_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        attrs = [
            new_attribute_entry('Setting', 'tavern'),
            new_attribute_entry('Char mood', 'smug', enabled=False),
        ]
        store.save_session(1, 's', 'T', [], attributes=attrs)
        data = store.load_session(1, 's')
        assert [a['enabled'] for a in data['attributes']] == [True, False]

    def test_none_keeps_existing_attributes(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        attrs = [new_attribute_entry('Char mood', 'grumpy')]
        store.save_session(1, 's', 'T', [], attributes=attrs, auto_update_attributes=True)
        store.save_session(1, 's', 'T', [{'role': 'user', 'content': 'hi'}])
        data = store.load_session(1, 's')
        assert [(a['name'], a['value']) for a in data['attributes']] == [('Char mood', 'grumpy')]
        assert data['auto_update_attributes'] is True

    def test_explicit_empty_clears(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [], attributes=[new_attribute_entry('Setting', 'x')])
        store.save_session(1, 's', 'T', [], attributes=[], auto_update_attributes=False)
        data = store.load_session(1, 's')
        assert data['attributes'] == []
        assert data['auto_update_attributes'] is False


class TestObjectiveHelpers:
    def test_new_objective_entry(self):
        entry = new_objective_entry('  Win the duel ', source='auto')
        assert entry['text'] == 'Win the duel'
        assert entry['enabled'] is True
        assert entry['source'] == 'auto'
        assert entry['id']
        assert entry['created_at']

    def test_new_objective_entry_can_start_disabled(self):
        entry = new_objective_entry('Hidden agenda', enabled=False)
        assert entry['enabled'] is False

    def test_new_objective_entry_can_start_completed(self):
        entry = new_objective_entry('Already done', completed=True)
        assert entry['completed'] is True

    def test_new_objective_entry_source_defaults_manual(self):
        # A stored None source must read back as 'manual', never 'None'.
        assert new_objective_entry('x', source=None)['source'] == 'manual'

    def test_normalize_skips_garbage(self):
        objectives = normalize_objectives({'objectives': [
            'nope', {'text': ''}, {'text': 'Find the map'}, None, 5,
        ]})
        assert [o['text'] for o in objectives] == ['Find the map']

    def test_normalize_missing_key(self):
        assert normalize_objectives({}) == []
        assert normalize_objectives(None) == []
        assert normalize_objectives({'objectives': 'oops'}) == []

    def test_normalize_keeps_enabled_flag(self):
        objectives = normalize_objectives({'objectives': [
            {'text': 'A'},
            {'text': 'B', 'enabled': False},
        ]})
        assert [o['enabled'] for o in objectives] == [True, False]

    def test_normalize_keeps_completed_flag(self):
        objectives = normalize_objectives({'objectives': [
            {'text': 'A'},
            {'text': 'B', 'completed': True},
            {'text': 'C', 'completed': 'false'},
            {'text': 'D', 'completed': 'nonsense'},
        ]})
        assert [o['completed'] for o in objectives] == [False, True, False, False]

    def test_normalize_collapses_duplicates(self):
        objectives = normalize_objectives({'objectives': [
            {'text': 'Find the map'},
            {'text': 'find THE MAP'},
            {'text': 'Escape the city'},
        ]})
        assert [o['text'] for o in objectives] == ['Find the map', 'Escape the city']


class TestParseObjectivesReply:
    def test_numbered_list(self):
        assert parse_objectives_reply('1. One\n2. Two\n3. Three') == [
            'One', 'Two', 'Three',
        ]

    def test_bullets_and_fences(self):
        reply = '```\n- Alpha\n* Beta\n```'
        assert parse_objectives_reply(reply) == ['Alpha', 'Beta']

    def test_strips_numbering_variants(self):
        reply = '1) One\n2] Two\n3: Three\n- Four'
        assert parse_objectives_reply(reply) == ['One', 'Two', 'Three', 'Four']

    def test_skips_headers_and_empty_lines(self):
        reply = 'Objectives:\n\n1. One\n\n2. Two'
        assert parse_objectives_reply(reply) == ['One', 'Two']

    def test_skips_preamble_header(self):
        reply = 'Here are the objectives for Aria:\n1. One'
        assert parse_objectives_reply(reply) == ['One']

    def test_collapses_duplicate_lines(self):
        reply = '1. One\n2. one\n3. ONE!'
        assert parse_objectives_reply(reply) == ['One', 'ONE!']

    def test_limit_caps_the_result(self):
        reply = '1. A\n2. B\n3. C'
        assert parse_objectives_reply(reply, limit=2) == ['A', 'B']

    def test_empty_and_none(self):
        assert parse_objectives_reply('') == []
        assert parse_objectives_reply(None) == []
        assert parse_objectives_reply('   ') == []


class TestParseObjectivesStatusReply:
    def test_completed_lines(self):
        reply = 'COMPLETED: 1\nCOMPLETED: 3'
        assert parse_objectives_status_reply(reply) == [1, 3]

    def test_none_reply(self):
        assert parse_objectives_status_reply('NONE') == []
        assert parse_objectives_status_reply('**none**') == []

    def test_marker_and_bare_number_forms(self):
        reply = 'DONE: 2\n3.\n✓ 4'
        assert parse_objectives_status_reply(reply) == [2, 3, 4]

    def test_several_numbers_on_one_line(self):
        assert parse_objectives_status_reply('COMPLETED: 1, 2') == [1, 2]

    def test_fences_are_tolerated(self):
        reply = '```\nCOMPLETED: 2\n```'
        assert parse_objectives_status_reply(reply) == [2]

    def test_duplicates_collapse_in_first_seen_order(self):
        reply = 'COMPLETED: 3\nCOMPLETED: 1\n3. again'
        assert parse_objectives_status_reply(reply) == [3, 1]

    def test_prose_lines_are_ignored(self):
        reply = (
            'Objective 1 is nearly done but not yet complete.\n'
            'COMPLETED: 2'
        )
        assert parse_objectives_status_reply(reply) == [2]

    def test_empty_and_none(self):
        assert parse_objectives_status_reply('') == []
        assert parse_objectives_status_reply(None) == []
        assert parse_objectives_status_reply('   ') == []
        # A marker line without numbers reports nothing.
        assert parse_objectives_status_reply('completed: none') == []


class TestObjectiveSessionStore:
    def test_objectives_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        objectives = [
            new_objective_entry('Find the lost map'),
            new_objective_entry('Earn the captain\'s trust', enabled=False),
        ]
        store.save_session(1, 's', 'T', [], objectives=objectives)
        data = store.load_session(1, 's')
        assert [(o['text'], o['enabled']) for o in data['objectives']] == [
            ('Find the lost map', True),
            ("Earn the captain's trust", False),
        ]

    def test_completed_objectives_roundtrip(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        objectives = [
            new_objective_entry('Find the lost map', completed=True),
            new_objective_entry('Earn the captain\'s trust'),
        ]
        store.save_session(1, 's', 'T', [], objectives=objectives)
        data = store.load_session(1, 's')
        # Completed entries survive the save/load cycle - completing an
        # objective never removes it from the session.
        assert [(o['text'], o['completed']) for o in data['objectives']] == [
            ('Find the lost map', True),
            ("Earn the captain's trust", False),
        ]

    def test_objectives_default_empty(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [])
        data = store.load_session(1, 's')
        assert data['objectives'] == []

    def test_none_keeps_existing_objectives(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(
            1, 's', 'T', [], objectives=[new_objective_entry('Keep this')],
        )
        store.save_session(1, 's', 'T', [{'role': 'user', 'content': 'hi'}])
        data = store.load_session(1, 's')
        assert [o['text'] for o in data['objectives']] == ['Keep this']

    def test_explicit_empty_clears(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(
            1, 's', 'T', [], objectives=[new_objective_entry('Temp')],
        )
        store.save_session(1, 's', 'T', [], objectives=[])
        data = store.load_session(1, 's')
        assert data['objectives'] == []


class TestSessionFlags:
    def test_missing_marker_flips_flags_on(self):
        # Files from before FLAGS_VERSION never persisted the toggles
        # faithfully, so their stored values are ignored.
        assert session_flags({'auto_summarize': False, 'auto_update_attributes': False}) == (True, True)
        assert session_flags({'auto_summarize': True, 'auto_update_attributes': False}) == (True, True)
        assert session_flags({}) == (True, True)
        assert session_flags(None) == (True, True)

    def test_stamped_file_honours_values(self):
        data = {
            'flags_version': FLAGS_VERSION,
            'auto_summarize': False,
            'auto_update_attributes': True,
        }
        assert session_flags(data) == (False, True)

    def test_stamped_file_defaults_on_when_keys_missing(self):
        assert session_flags({'flags_version': FLAGS_VERSION}) == (True, True)

    def test_save_stamps_version_and_keeps_off_flags(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [], auto_summarize=False, auto_update_attributes=False)
        data = store.load_session(1, 's')
        assert data['flags_version'] == FLAGS_VERSION
        assert session_flags(data) == (False, False)
        # A later save that doesn't manage the flags keeps the user's choice.
        store.save_session(1, 's', 'T', [{'role': 'user', 'content': 'hi'}])
        assert session_flags(store.load_session(1, 's')) == (False, False)

    def test_legacy_file_comes_back_on(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        store._path(1, 's').write_text(json.dumps({
            'id': 's',
            'char_id': 1,
            'title': 'T',
            'messages': [],
            'memories': [],
            'auto_summarize': False,
            'auto_update_attributes': False,
        }), encoding='utf-8')
        assert session_flags(store.load_session(1, 's')) == (True, True)
        store.save_session(1, 's', 'T', [{'role': 'user', 'content': 'hi'}])
        data = store.load_session(1, 's')
        assert data['flags_version'] == FLAGS_VERSION
        assert session_flags(data) == (True, True)


class TestParseAttributeUpdates:
    def test_empty(self):
        assert parse_attribute_updates('', ['Setting']) == {}
        assert parse_attribute_updates('   ', ['Setting']) == {}

    def test_no_changes(self):
        assert parse_attribute_updates('NO CHANGES', ['Setting']) == {}
        assert parse_attribute_updates('no change.', ['Setting']) == {}
        assert parse_attribute_updates('None', ['Setting']) == {}

    def test_single_and_multi(self):
        updates = parse_attribute_updates(
            'Setting: the docks\nChar mood: nervous',
            ['Setting', 'Char mood', 'Char clothing'],
        )
        assert updates == {'Setting': 'the docks', 'Char mood': 'nervous'}

    def test_case_insensitive_name_maps_to_canonical(self):
        updates = parse_attribute_updates('CHAR MOOD: smug', ['Char mood'])
        assert updates == {'Char mood': 'smug'}

    def test_unknown_names_and_empty_values_ignored(self):
        updates = parse_attribute_updates(
            'Hair color: red\nChar clothing:',
            ['Char mood', 'Char clothing'],
        )
        assert updates == {}

    def test_value_may_contain_colons(self):
        updates = parse_attribute_updates('Setting: tavern: back room', ['Setting'])
        assert updates == {'Setting': 'tavern: back room'}

    def test_fenced_reply(self):
        updates = parse_attribute_updates(
            '```yaml\nChar mood: calm\n```',
            ['Char mood'],
        )
        assert updates == {'Char mood': 'calm'}

    def test_bullet_lines(self):
        updates = parse_attribute_updates('- Setting: the road', ['Setting'])
        assert updates == {'Setting': 'the road'}


class TestApplyAttributeUpdates:
    def test_updates_matching_names(self):
        attrs = [
            new_attribute_entry('Setting', 'tavern', 'The place.'),
            new_attribute_entry('Char mood', 'calm'),
        ]
        result = apply_attribute_updates(attrs, {'char mood': 'angry'})
        assert result[0]['value'] == 'tavern'
        assert result[0]['updated_at'] == ''
        assert result[0]['description'] == 'The place.'
        assert result[1]['value'] == 'angry'
        assert result[1]['updated_at']

    def test_unknown_names_ignored(self):
        attrs = [new_attribute_entry('Setting', 'tavern')]
        result = apply_attribute_updates(attrs, {'Hair': 'red'})
        assert result == [{
            'id': attrs[0]['id'], 'name': 'Setting', 'value': 'tavern',
            'description': '', 'enabled': True, 'updated_at': '',
        }]

    def test_empty_updates_returns_copy(self):
        attrs = [new_attribute_entry('Setting', 'tavern')]
        result = apply_attribute_updates(attrs, {})
        assert result == attrs
        assert result[0] is not attrs[0]

    def test_input_list_not_mutated(self):
        attrs = [new_attribute_entry('Setting', 'tavern')]
        apply_attribute_updates(attrs, {'Setting': 'docks'})
        assert attrs[0]['value'] == 'tavern'
