from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture(autouse=True)
def isolated_app_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect all app-data writes (lorebooks, DB, settings) to a temp dir.

    Without this, tests that call ``lorebook_store.save_lorebook`` or similar
    filesystem helpers leak files into the user's real ``~/.st-explorer``.
    """
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))


@pytest.fixture(autouse=True)
def fresh_vault_state():
    """Reset the process-wide vault so encryption state cannot leak between tests.

    The vault root resolves ``data_dir()`` lazily (honouring ST_EXPLORER_HOME),
    but an unlocked key would otherwise survive into the next test.
    """
    from src import vault
    vault.set_vault(None)
    yield
    vault.set_vault(None)


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Route settings access through an in-memory fake.

    The real QSettings backend (registry / plist / INI) holds the developer's
    own configuration, so tests reading prompts, provider settings, or the
    active system prompt template would otherwise depend on machine state.
    Tests that need specific values patch ``_get_settings`` themselves and
    override this fixture's patch.
    """
    from tests.test_settings_manager import _FakeSettings

    fake = _FakeSettings()
    monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)


@pytest.fixture(scope='session')
def qapp():
    """A single QApplication for the whole session.

    Qt allows only one per process, so this is session-scoped; tests that need
    their own widgets just create them under this app.
    """
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app



def make_test_png(path: Path) -> Path:
    """Create a minimal valid PNG file at *path* (no card data)."""
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    img.save(path, 'PNG')
    return path


@pytest.fixture
def tmp_png(tmp_path: Path) -> Path:
    """Create a minimal valid PNG file (no card data) in tmp_path."""
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    png_path = tmp_path / 'test_card.png'
    img.save(png_path, 'PNG')
    return png_path


@pytest.fixture
def card_data_v2() -> dict:
    """A minimal valid V2 character card spec dict."""
    return {
        'spec': 'chara_card_v2',
        'spec_version': '2.0',
        'name': 'Test Hero',
        'description': 'A brave warrior for testing.',
        'personality': 'Bold and curious',
        'scenario': 'In a test dungeon',
        'first_mes': 'Hello, I am Test Hero.',
        'mes_example': '<START>\n{{user}}: Hi\n{{char}}: Greetings!',
        'creator_notes': 'Made for unit tests.',
        'system_prompt': '',
        'post_history_instructions': '',
        'alternate_greetings': ['Greetings, traveler.', 'Line one\nLine two'],
        'tags': ['fantasy', 'warrior', 'test'],
        'creator': 'TestSuite',
        'character_version': '1.0',
        'extensions': {
            'talkativeness': 0.7,
            'fav': True,
        },
        'data': {
            'name': 'Test Hero',
            'description': 'A brave warrior for testing.',
            'personality': 'Bold and curious',
            'scenario': 'In a test dungeon',
            'first_mes': 'Hello, I am Test Hero.',
            'mes_example': '<START>\n{{user}}: Hi\n{{char}}: Greetings!',
            'creator_notes': 'Made for unit tests.',
            'system_prompt': '',
            'post_history_instructions': '',
            'alternate_greetings': ['Greetings, traveler.', 'Line one\nLine two'],
            'tags': ['fantasy', 'warrior', 'test'],
            'creator': 'TestSuite',
            'character_version': '1.0',
            'extensions': {
                'talkativeness': 0.7,
                'fav': True,
            },
        },
    }


@pytest.fixture
def png_with_card(tmp_png: Path, card_data_v2: dict) -> Path:
    """Create a PNG with embedded V2 character card data."""
    from src.card_parser import write_chara_card_dual
    write_chara_card_dual(tmp_png, tmp_png, card_data_v2)
    return tmp_png
