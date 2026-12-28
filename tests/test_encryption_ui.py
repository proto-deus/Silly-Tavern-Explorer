"""Tests for the encryption UI: unlock prompt, management dialogs, settings tab."""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox


@pytest.fixture(autouse=True)
def auto_dismiss_message_boxes():
    """Modal message boxes block forever in offscreen tests; record + dismiss."""
    shown: list[str] = []

    def _record(_parent, _title, text, *args, **kwargs):
        shown.append(text)
        return QMessageBox.StandardButton.Ok

    with patch.object(QMessageBox, 'warning', staticmethod(_record)), \
         patch.object(QMessageBox, 'critical', staticmethod(_record)), \
         patch.object(QMessageBox, 'information', staticmethod(_record)):
        yield shown


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def unlocked_vault(tmp_path):
    from src import vault
    v = vault.Vault(root=tmp_path)
    vault.set_vault(v)
    v.enable('correct-horse')
    yield v
    vault.set_vault(None)


class TestUnlockDialog:
    def _dialog(self, qapp):
        from src.ui.widgets.unlock_dialog import UnlockDialog
        return UnlockDialog()

    def test_correct_password_accepts(self, qapp, unlocked_vault):
        dlg = self._dialog(qapp)
        dlg._password.setText('correct-horse')
        dlg._try_unlock()
        assert dlg.result() == QDialog.DialogCode.Accepted

    def test_wrong_password_rejected(self, qapp, unlocked_vault):
        dlg = self._dialog(qapp)
        dlg._password.setText('wrong')
        dlg._try_unlock()
        assert dlg.result() != QDialog.DialogCode.Accepted
        assert dlg._error.isVisibleTo(dlg)
        assert 'Incorrect password' in dlg._error.text()

    def test_empty_password_shows_error(self, qapp, unlocked_vault):
        dlg = self._dialog(qapp)
        dlg._try_unlock()
        assert dlg._error.isVisibleTo(dlg)

    def test_recovery_toggle_hidden_without_recovery(self, qapp, unlocked_vault):
        dlg = self._dialog(qapp)
        assert not dlg._recovery_toggle.isVisibleTo(dlg)

    def test_recovery_toggle_visible_with_recovery(self, qapp, tmp_path):
        from src import vault
        from src.ui.widgets.unlock_dialog import UnlockDialog
        v = vault.Vault(root=tmp_path / 'b')
        (tmp_path / 'b').mkdir()
        vault.set_vault(v)
        recovery = v.enable('password', with_recovery=True)
        dlg = UnlockDialog()
        assert dlg._recovery_toggle.isVisibleTo(dlg)
        dlg._recovery_toggle.setChecked(True)
        dlg._password.setText(recovery)
        dlg._try_unlock()
        assert dlg.result() == QDialog.DialogCode.Accepted


class TestEnableEncryptionDialog:
    def test_mismatched_passwords_do_not_accept(self, qapp):
        from src.ui.widgets.encryption_dialogs import EnableEncryptionDialog
        dlg = EnableEncryptionDialog()
        dlg._password.setText('one-password')
        dlg._confirm.setText('different')
        dlg._validate()
        assert dlg.result() != QDialog.DialogCode.Accepted

    def test_empty_password_rejected(self, qapp):
        from src.ui.widgets.encryption_dialogs import EnableEncryptionDialog
        dlg = EnableEncryptionDialog()
        dlg._validate()
        assert dlg.result() != QDialog.DialogCode.Accepted

    def test_matching_passwords_accept(self, qapp):
        from src.ui.widgets.encryption_dialogs import EnableEncryptionDialog
        dlg = EnableEncryptionDialog()
        dlg._password.setText('one-password')
        dlg._confirm.setText('one-password')
        dlg._recovery.setChecked(False)
        dlg._validate()
        assert dlg.result() == QDialog.DialogCode.Accepted
        assert dlg.get_values() == ('one-password', False)


class TestRecoveryKeyDialog:
    def test_requires_confirmation(self, qapp):
        from src.ui.widgets.encryption_dialogs import RecoveryKeyDialog
        dlg = RecoveryKeyDialog('ABCD-EFGH')
        dlg._validate()
        assert dlg.result() != QDialog.DialogCode.Accepted

    def test_confirmed_accepts(self, qapp):
        from src.ui.widgets.encryption_dialogs import RecoveryKeyDialog
        dlg = RecoveryKeyDialog('ABCD-EFGH')
        dlg._saved.setChecked(True)
        dlg._validate()
        assert dlg.result() == QDialog.DialogCode.Accepted


class TestChangePasswordDialog:
    def test_mismatch_rejected(self, qapp):
        from src.ui.widgets.encryption_dialogs import ChangePasswordDialog
        dlg = ChangePasswordDialog()
        dlg._current.setText('old')
        dlg._new.setText('new-one')
        dlg._confirm.setText('new-two')
        dlg._validate()
        assert dlg.result() != QDialog.DialogCode.Accepted

    def test_empty_new_rejected(self, qapp):
        from src.ui.widgets.encryption_dialogs import ChangePasswordDialog
        dlg = ChangePasswordDialog()
        dlg._validate()
        assert dlg.result() != QDialog.DialogCode.Accepted

    def test_valid_accepts(self, qapp):
        from src.ui.widgets.encryption_dialogs import ChangePasswordDialog
        dlg = ChangePasswordDialog()
        dlg._current.setText('old')
        dlg._new.setText('new-one')
        dlg._confirm.setText('new-one')
        dlg._validate()
        assert dlg.result() == QDialog.DialogCode.Accepted
        assert dlg.get_values() == ('old', 'new-one')


class TestDisableEncryptionDialog:
    def test_wrong_password_rejected(self, qapp, unlocked_vault):
        from src.ui.widgets.encryption_dialogs import DisableEncryptionDialog
        dlg = DisableEncryptionDialog()
        dlg._password.setText('not-it')
        dlg._validate()
        assert dlg.result() != QDialog.DialogCode.Accepted

    def test_correct_password_accepts(self, qapp, unlocked_vault):
        from src.ui.widgets.encryption_dialogs import DisableEncryptionDialog
        dlg = DisableEncryptionDialog()
        dlg._password.setText('correct-horse')
        dlg._validate()
        assert dlg.result() == QDialog.DialogCode.Accepted
        assert dlg.get_password() == 'correct-horse'


class TestEncryptionPanel:
    def _panel(self, qapp):
        from src.ui.widgets.settings_dialog import _EncryptionPanel
        return _EncryptionPanel()

    def test_status_disabled_by_default(self, qapp, tmp_path):
        panel = self._panel(qapp)
        assert panel._status_label.text() == 'Disabled'
        assert panel._enable_btn.isEnabled()
        assert not panel._change_btn.isEnabled()
        assert not panel._disable_btn.isEnabled()

    def test_status_enabled(self, qapp, unlocked_vault):
        panel = self._panel(qapp)
        assert panel._status_label.text() == 'Enabled'
        assert not panel._enable_btn.isEnabled()
        assert panel._change_btn.isEnabled()
        assert panel._disable_btn.isEnabled()

    def test_recovery_label(self, qapp, tmp_path):
        from src import vault
        from src.ui.widgets.settings_dialog import _EncryptionPanel
        v = vault.Vault(root=tmp_path)
        vault.set_vault(v)
        v.enable('password', with_recovery=True)
        panel = _EncryptionPanel()
        assert panel._recovery_label.text() == 'Configured'


class TestSettingsDialogTab:
    def test_encryption_tab_present(self, qapp, tmp_path):
        from src.ui.widgets.settings_dialog import SettingsDialog
        dlg = SettingsDialog()
        labels = [dlg._tabs.tabText(i) for i in range(dlg._tabs.count())]
        assert 'Encryption' in labels
        dlg.deleteLater()


class TestMigrationDialog:
    def test_seal_migration_runs(self, qapp, tmp_path, unlocked_vault):
        """A tiny library migrates and reports counts."""
        from src import vault
        (tmp_path / 'library').mkdir()
        target = tmp_path / 'library' / 'card.png'
        vault.write_bytes(target, b'png-bytes')

        from src.ui.widgets.encryption_dialogs import MigrationDialog
        dlg = MigrationDialog(seal=True)
        dlg.start()
        # Wait for the worker synchronously (small library).
        assert dlg._worker.wait(10000)
        from src.vault import is_encrypted_blob
        assert is_encrypted_blob(target.read_bytes())
        dlg.cleanup()

    def test_unseal_migration_runs(self, qapp, tmp_path, unlocked_vault):
        from src import vault
        (tmp_path / 'sessions').mkdir()
        target = tmp_path / 'sessions' / 'a.json'
        vault.write_bytes(target, b'{"x": 1}')

        from src.ui.widgets.encryption_dialogs import MigrationDialog
        dlg = MigrationDialog(seal=False)
        dlg.start()
        assert dlg._worker.wait(10000)
        assert target.read_bytes() == b'{"x": 1}'
        dlg.cleanup()
