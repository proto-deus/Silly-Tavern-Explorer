"""Popup windows remember the size and position the user left them at.

Every sizable dialog (image viewer, chat memory, objectives, the wizard,
the duplicate scanner, ...) calls
:func:`src.ui.dialog_helper.remember_geometry` from its constructor: the
dialog restores the geometry saved under its key, and saves the current
geometry again when it finishes.  Nothing is written until the user has
actually opened and closed the window once.
"""
from __future__ import annotations

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

from PyQt6.QtWidgets import QApplication, QDialog


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def geometry_store(monkeypatch):
    """Route dialog-geometry settings into an in-memory dict."""
    store: dict[str, bytes] = {}

    import src.settings_manager as sm

    monkeypatch.setattr(
        sm, 'load_dialog_geometry', lambda key: store.get(key), raising=True,
    )

    def _save(key, geometry):
        store[key] = bytes(geometry)

    monkeypatch.setattr(sm, 'save_dialog_geometry', _save, raising=True)
    return store


class _RememberingDialog(QDialog):
    """A dialog wired like the app's sizable popups."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Remember me')
        self.resize(320, 240)
        from src.ui.dialog_helper import remember_geometry
        remember_geometry(self, 'test_window')


class TestRememberGeometry:
    def test_first_open_uses_the_builtin_size(self, qapp, geometry_store):
        dlg = _RememberingDialog()
        assert geometry_store == {}  # nothing saved yet
        assert dlg.size().width() == 320
        dlg.close()
        qapp.processEvents()
        dlg.deleteLater()

    def test_closing_saves_the_current_geometry(self, qapp, geometry_store):
        dlg = _RememberingDialog()
        dlg.resize(560, 430)
        dlg.show()
        qapp.processEvents()
        dlg.close()
        qapp.processEvents()
        assert 'test_window' in geometry_store
        dlg.deleteLater()

    def test_next_open_reuses_the_last_size(self, qapp, geometry_store):
        dlg = _RememberingDialog()
        dlg.resize(560, 430)
        dlg.show()
        qapp.processEvents()
        dlg.close()
        qapp.processEvents()
        dlg.deleteLater()

        reopened = _RememberingDialog()
        assert (reopened.width(), reopened.height()) == (560, 430)
        reopened.deleteLater()

    def test_each_key_is_independent(self, qapp, geometry_store):
        class _Other(QDialog):
            def __init__(self, parent=None):
                super().__init__(parent)
                self.resize(200, 200)
                from src.ui.dialog_helper import remember_geometry
                remember_geometry(self, 'other_window')

        dlg = _RememberingDialog()
        dlg.resize(560, 430)
        dlg.show()
        qapp.processEvents()
        dlg.close()
        qapp.processEvents()
        dlg.deleteLater()

        other = _Other()
        assert (other.width(), other.height()) == (200, 200)
        other.deleteLater()

    def test_saving_never_writes_before_the_dialog_finishes(
        self, qapp, geometry_store,
    ):
        dlg = _RememberingDialog()
        dlg.resize(560, 430)
        dlg.show()
        qapp.processEvents()
        assert geometry_store == {}
        dlg.close()
        qapp.processEvents()
        assert list(geometry_store) == ['test_window']
        dlg.deleteLater()


class TestSettingsRoundTrip:
    """save_dialog_geometry / load_dialog_geometry storage behaviour."""

    @staticmethod
    def _fake_settings(values=None):
        class _Fake:
            def __init__(self):
                self.values = dict(values or {})

            def value(self, key, default=None, type=None):
                return self.values.get(key, default)

            def setValue(self, key, value):
                self.values[key] = value

        return _Fake()

    def test_round_trip_bytes(self, monkeypatch):
        import src.settings_manager as sm

        fake = self._fake_settings()
        monkeypatch.setattr(sm, '_get_settings', lambda: fake, raising=True)
        sm.save_dialog_geometry('image_viewer', b'\x01\x02')
        assert sm.load_dialog_geometry('image_viewer') == b'\x01\x02'

    def test_missing_key_returns_none(self, monkeypatch):
        import src.settings_manager as sm

        fake = self._fake_settings()
        monkeypatch.setattr(sm, '_get_settings', lambda: fake, raising=True)
        assert sm.load_dialog_geometry('never_saved') is None

    def test_corrupted_hex_is_ignored(self, monkeypatch):
        import src.settings_manager as sm

        fake = self._fake_settings({'ui/dialog_geometry/broken': 'not-hex!'})
        monkeypatch.setattr(sm, '_get_settings', lambda: fake, raising=True)
        assert sm.load_dialog_geometry('broken') is None
