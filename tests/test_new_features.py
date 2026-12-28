"""Tests for the newly added features and their UI wiring."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.card_models import CharacterCard
from src.database import LibraryDatabase


# --------------------------------------------------------------------------
# The action registry knows about the new commands
# --------------------------------------------------------------------------

def test_new_actions_are_registered():
    from src.ui.shortcuts import ACTIONS, get_action, unique_ids
    ids = {a.action_id for a in ACTIONS}
    for expected in (
        'view.lint_card', 'view.batch_edit', 'view.semantic_search',
        'view.usage_stats', 'file.backup_encrypted', 'help.crash_report',
    ):
        assert expected in ids, f'{expected} is missing from the action registry'
    assert unique_ids()


def test_the_new_actions_have_unique_shortcuts():
    from src.ui.shortcuts import ACTIONS
    shortcuts = [a.shortcut for a in ACTIONS if a.shortcut]
    assert len(shortcuts) == len(set(shortcuts))


def test_the_font_size_dialog_offers_a_theme():
    from src.settings_manager import load_theme, save_theme
    save_theme('light')
    assert load_theme() == 'light'
    save_theme('dark')
    assert load_theme() == 'dark'


def test_an_unknown_theme_falls_back_to_dark():
    from src.settings_manager import load_theme, save_theme
    save_theme('neon')
    assert load_theme() == 'dark'
    save_theme('dark')


# --------------------------------------------------------------------------
# The light theme
# --------------------------------------------------------------------------

def test_both_themes_render():
    from src.ui.styles import available_themes, get_theme
    assert 'dark' in available_themes()
    assert 'light' in available_themes()
    for name in available_themes():
        css = get_theme(name, 13)
        assert 'QMainWindow' in css
        assert '__FONT_SIZE__' not in css
        assert '$' not in css.replace('__', '')


def test_the_light_theme_is_actually_light():
    from src.ui.styles import get_theme
    light = get_theme('light', 13)
    assert 'background-color: #f4f4f4' in light
    dark = get_theme('dark', 13)
    assert 'background-color: #1e1e1e' in dark


# --------------------------------------------------------------------------
# The Doctor dry run
# --------------------------------------------------------------------------

def test_the_repair_plan_describes_what_would_happen(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    from src import doctor
    home = Path(tmp_path)
    db = LibraryDatabase()
    (home / 'library').mkdir(parents=True, exist_ok=True)
    (home / 'library' / 'Hero.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    card_id = db.add_card(CharacterCard(
        name='Hero', source_path=str(home / 'library' / 'Hero.png'),
    ))
    assert card_id > 0
    # An orphan session folder for a card that does not exist.
    orphan = home / 'sessions' / '999'
    orphan.mkdir(parents=True, exist_ok=True)

    report = doctor.run_all(db)
    plans = doctor.plan_repairs(report)
    assert plans, 'the plan is empty although there is an orphan session'
    destructive = [p for p in plans if p.destructive]
    assert destructive, 'the plan does not mention the deletion'
    assert '999' in destructive[0].targets
    # The plan is a dry run: nothing was deleted.
    assert orphan.exists()
    assert 'folder' in doctor.plan_summary(plans)


def test_the_repair_plan_reports_a_skipped_deletion():
    from src import doctor
    report = doctor.DoctorReport(characters_listed=False)
    report.add(doctor.Finding(
        'orphan-sessions', 'warning', 'x', detail='x', fixable=True, items=['1'],
    ))
    plans = doctor.plan_repairs(report)
    assert plans
    assert plans[0].action == 'skip'
    assert not plans[0].destructive
    assert 'left alone' in plans[0].description


def test_the_doctor_dialog_offers_a_preview(qapp):
    from src.ui.widgets.doctor_dialog import DoctorDialog
    db = LibraryDatabase()
    dlg = DoctorDialog(db)
    try:
        assert dlg._preview_btn is not None
        # The check runs in a worker thread; wait for its report.
        assert dlg.wait_for_check(15000) is True
        dlg._on_preview()
        # The preview tree is populated from the repair plan.
        assert dlg._preview.topLevelItemCount() == len(dlg._plans)
    finally:
        dlg.deleteLater()


# --------------------------------------------------------------------------
# Batch editing
# --------------------------------------------------------------------------

def test_update_card_fields_changes_a_single_field(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    from PIL import Image

    from src.card_parser import read_card_data
    home = Path(tmp_path)
    db = LibraryDatabase()
    (home / 'library').mkdir(parents=True, exist_ok=True)
    source = home / 'library' / 'Hero.png'
    Image.new('RGBA', (8, 8), (10, 20, 30, 255)).save(source, 'PNG')
    card_id = db.add_card(CharacterCard(
        name='Hero', creator='Old', source_path=str(source),
    ))
    assert db.update_card_fields(card_id, {'creator': 'New'})
    assert db.get_by_id(card_id)['creator'] == 'New'
    data = read_card_data(db.get_by_id(card_id)['source_path'])
    assert data['data']['creator'] == 'New'


def test_update_card_fields_rejects_an_unknown_field(tmp_path, monkeypatch):
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    from PIL import Image

    home = Path(tmp_path)
    db = LibraryDatabase()
    (home / 'library').mkdir(parents=True, exist_ok=True)
    source = home / 'library' / 'Hero.png'
    Image.new('RGBA', (8, 8), (10, 20, 30, 255)).save(source, 'PNG')
    card_id = db.add_card(CharacterCard(
        name='Hero', source_path=str(source),
    ))
    assert not db.update_card_fields(card_id, {'not_a_field': 'x'})


# --------------------------------------------------------------------------
# The feature dialogs construct
# --------------------------------------------------------------------------

def test_the_card_linter_dialog_lists_the_issues(qapp):
    from src.ui.widgets.feature_dialogs import CardLinterDialog
    card = CharacterCard(name='', description='')
    dlg = CardLinterDialog(card)
    try:
        assert dlg._tree.topLevelItemCount() > 0
    finally:
        dlg.deleteLater()


def test_the_usage_dialog_opens(qapp):
    from src.ui.widgets.feature_dialogs import UsageStatsDialog
    dlg = UsageStatsDialog()
    try:
        assert dlg._tree is not None
    finally:
        dlg.deleteLater()


def test_the_semantic_search_dialog_opens(qapp):
    from src.ui.widgets.feature_dialogs import SemanticSearchDialog
    dlg = SemanticSearchDialog(LibraryDatabase())
    try:
        assert dlg._list is not None
    finally:
        dlg.deleteLater()


def test_the_pairings_dialog_opens(qapp):
    from src.ui.widgets.feature_dialogs import PairingsDialog
    dlg = PairingsDialog(LibraryDatabase())
    try:
        assert dlg._list is not None
    finally:
        dlg.deleteLater()


def test_the_crash_report_dialog_opens(qapp):
    from src.ui.widgets.feature_dialogs import CrashReportDialog
    dlg = CrashReportDialog()
    try:
        assert dlg._btn is not None
    finally:
        dlg.deleteLater()


# --------------------------------------------------------------------------
# The chat export formats
# --------------------------------------------------------------------------

def test_the_export_filter_offers_markdown_and_html():
    from src.ui.test_tab import _EXPORT_FILTERS
    formats = {ext for _, ext in _EXPORT_FILTERS}
    assert '.md' in formats
    assert '.html' in formats


def test_the_export_format_resolver_maps_the_new_suffixes():
    from src.ui.test_tab import _resolve_export_format
    path, fmt = _resolve_export_format('chat', 'Markdown (*.md)')
    assert fmt == 'md'
    assert path.endswith('.md')
    path, fmt = _resolve_export_format('chat', 'HTML (*.html)')
    assert fmt == 'html'
    assert path.endswith('.html')


def test_a_chat_exports_to_markdown_and_html(tmp_path):
    from src.chat_export import export_session, session_to_html, session_to_markdown
    messages = [
        {'role': 'user', 'content': 'Hello <b>there</b>'},
        {'role': 'assistant', 'content': 'Hi & welcome'},
    ]
    md = session_to_markdown(messages, card_name='Aria', title='Test chat')
    assert 'Hello' in md
    assert '<b>there</b>' in md
    html = session_to_html(messages, card_name='Aria', title='Test chat')
    assert '&lt;b&gt;there&lt;/b&gt;' in html
    assert 'Hi &amp; welcome' in html
    out = export_session(messages, tmp_path / 'chat.md', 'md', card_name='Aria')
    assert out.exists()


def test_an_unknown_export_format_is_rejected(tmp_path):
    from src.chat_export import export_session
    with pytest.raises(ValueError):
        export_session([], tmp_path / 'chat.xyz', 'xyz')
