from __future__ import annotations

from src.ui.shortcuts import (
    ACTIONS,
    action_ids,
    get_action,
    get_shortcut,
    unique_ids,
)


class TestShortcutRegistry:
    def test_all_ids_unique(self):
        assert unique_ids()

    def test_registry_non_empty(self):
        assert len(ACTIONS) > 0

    def test_expected_action_ids_present(self):
        ids = set(action_ids())
        expected = {
            'file.import', 'file.export_png', 'file.backup', 'file.quit',
            'edit.save', 'edit.revert', 'edit.duplicate', 'edit.delete',
            'edit.find',
            'view.favorites', 'view.sort_name', 'view.sort_date',
            'view.sort_tokens', 'view.sort_favorites', 'view.sort_random',
            'view.refresh',
            'view.font_size',
            'view.find_duplicates', 'view.statistics',
            'st.configure', 'st.sync', 'st.push_all',
            'st.pull_all', 'st.refresh',
            'help.about', 'help.view_log',
        }
        assert expected <= ids

    def test_get_action_returns_definition(self):
        action = get_action('file.import')
        assert action is not None
        assert action.label == 'Import Cards...'
        assert action.shortcut == 'Ctrl+I'
        assert action.menu_path == 'File'

    def test_get_action_unknown_returns_none(self):
        assert get_action('does.not.exist') is None

    def test_get_shortcut_known(self):
        assert get_shortcut('edit.save') == 'Ctrl+S'
        assert get_shortcut('view.refresh') == 'F5'
        assert get_shortcut('file.quit') == 'Ctrl+Q'

    def test_get_shortcut_no_shortcut(self):
        assert get_shortcut('file.backup') == ''
        assert get_shortcut('help.about') == ''

    def test_get_shortcut_unknown(self):
        assert get_shortcut('nope') == ''


class TestShortcutAssignments:
    """Verify the key shortcuts that the plan specifies are wired up."""

    def test_file_shortcuts(self):
        assert get_shortcut('file.import') == 'Ctrl+I'
        assert get_shortcut('file.export_png') == 'Ctrl+E'
        assert get_shortcut('file.quit') == 'Ctrl+Q'

    def test_edit_shortcuts(self):
        assert get_shortcut('edit.save') == 'Ctrl+S'
        assert get_shortcut('edit.revert') == 'Ctrl+R'
        assert get_shortcut('edit.duplicate') == 'Ctrl+D'
        assert get_shortcut('edit.delete') == 'Del'
        assert get_shortcut('edit.find') == 'Ctrl+F'

    def test_view_shortcuts(self):
        assert get_shortcut('view.favorites') == 'F'
        assert get_shortcut('view.refresh') == 'F5'

    def test_sort_actions_in_submenu(self):
        for aid in ('view.sort_name', 'view.sort_date', 'view.sort_tokens',
                    'view.sort_favorites', 'view.sort_random'):
            action = get_action(aid)
            assert action is not None
            assert action.menu_path == 'View/Sort'


class TestMenuStructure:
    def test_top_level_menus_present(self):
        menus = {a.menu_path.split('/')[0] for a in ACTIONS}
        assert menus == {'File', 'Edit', 'View', 'SillyTavern', 'Settings', 'Help'}

    def test_separator_before_quit(self):
        assert get_action('file.quit').separator_before is True

    def test_separator_before_delete(self):
        assert get_action('edit.delete').separator_before is True

    def test_separator_before_sort_submenu_first(self):
        assert get_action('view.sort_name').separator_before is True

    def test_separator_before_refresh(self):
        assert get_action('view.refresh').separator_before is True

    def test_separator_before_find_duplicates(self):
        assert get_action('view.find_duplicates').separator_before is True

    def test_separator_before_backup(self):
        assert get_action('file.backup').separator_before is True

    def test_separator_before_find(self):
        assert get_action('edit.find').separator_before is True

    def test_separator_before_st_sync(self):
        assert get_action('st.sync').separator_before is True

    def test_separator_before_st_push(self):
        assert get_action('st.push_all').separator_before is True

    def test_separator_before_st_refresh(self):
        assert get_action('st.refresh').separator_before is True


class TestStShortcuts:
    def test_sync_shortcut(self):
        assert get_shortcut('st.sync') == 'Ctrl+Shift+L'

    def test_st_actions_in_menu(self):
        for aid in ('st.configure', 'st.sync', 'st.push_all', 'st.pull_all', 'st.refresh'):
            action = get_action(aid)
            assert action is not None
            assert action.menu_path == 'SillyTavern'
