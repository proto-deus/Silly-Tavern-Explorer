"""Dialog managing a chat's objectives: goals the model pursues.

The list itself is plain data editing (add / edit / remove / toggle /
mark done).  The ``Generate`` button asks the parent for an LLM-generated
batch of objectives (``generate_requested`` carries the requested count),
the auto-generate checkbox mirrors the global "generate before the first
reply" setting, the auto-complete checkbox lets the model mark objectives
as completed as the chat progresses, and the dynamic-objectives checkbox
has it generate replacements when the active list shrinks.  The guidance
box carries the user's own steer (``guidance_changed``) which the parent
mixes into every objectives-generation prompt.  Like the
Memory dialog it is modeless: every edit emits its result immediately,
so there is no OK/Cancel split to keep in sync.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.chat_sessions import new_objective_entry
from src.ui.widgets.edit_message_dialog import TextEditDialog


class ObjectivesDialog(QDialog):
    objectives_changed = pyqtSignal(list)
    generate_requested = pyqtSignal(int)
    auto_generate_changed = pyqtSignal(bool)
    auto_complete_changed = pyqtSignal(bool)
    dynamic_changed = pyqtSignal(bool)
    guidance_changed = pyqtSignal(str)

    def __init__(
        self,
        objectives: list[dict] | None = None,
        auto_generate: bool = False,
        count: int = 3,
        auto_complete: bool = False,
        dynamic: bool = False,
        guidance: str = '',
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle('Chat Objectives')
        self.setMinimumSize(480, 420)
        self.resize(560, 520)
        # Reopen at the size and position the user last left it.
        from src.ui.dialog_helper import remember_geometry
        remember_geometry(self, 'objectives')
        self._objectives = [dict(o) for o in (objectives or [])]
        self._refreshing = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        hint = QLabel(
            'Goals the model works toward during this chat, sent as a '
            '"Chat objectives" block in the prompt. Uncheck an objective '
            'to leave it in the list but out of the prompt. Generate asks '
            'the model to propose objectives based on the character card '
            '(and your opening message once there is one). The Guide box '
            'adds your own steer to every generated batch. Done marks an '
            'objective as achieved: it stays in the list, shown with a '
            'strike-through, and is no longer sent as a goal.'
        )
        # Without wrapping, this label's size hint is the whole text on
        # one line, which drags the dialog out to that width.
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._list = QListWidget()
        self._list.itemChanged.connect(self._on_item_changed)
        self._list.itemDoubleClicked.connect(self._on_item_double_clicked)
        layout.addWidget(self._list, 1)

        btn_row = QHBoxLayout()
        add_btn = QPushButton('Add')
        add_btn.clicked.connect(self._on_add)
        btn_row.addWidget(add_btn)
        edit_btn = QPushButton('Edit')
        edit_btn.clicked.connect(self._on_edit)
        btn_row.addWidget(edit_btn)
        done_btn = QPushButton('Done')
        done_btn.clicked.connect(self._on_toggle_done)
        done_btn.setToolTip(
            'Toggle the selected objective between active and completed.\n'
            'Completed objectives stay in the list but are no longer sent '
            'as goals; the model marks them automatically when the '
            'completion check below is on.'
        )
        btn_row.addWidget(done_btn)
        delete_btn = QPushButton('Remove')
        delete_btn.clicked.connect(self._on_remove)
        btn_row.addWidget(delete_btn)
        btn_row.addStretch()
        close_btn = QPushButton('Close')
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        # The user's own steer for generated objectives ({{char}} /
        # {{user}} macros are substituted by the owner at prompt time).
        guid_row = QHBoxLayout()
        guid_row.addWidget(QLabel('Guide:'))
        self._guidance_edit = QLineEdit()
        self._guidance_edit.setPlaceholderText(
            "e.g. {{char}} plays the role of a supervillain..."
        )
        self._guidance_edit.setText(guidance)
        self._guidance_edit.setToolTip(
            'Optional steer for generated objectives: the Generate '
            'button, the before-first-reply auto-generation and the '
            'dynamic top-up all follow it.\n'
            'Supports {{char}} / {{user}} macros.\n'
            'Applies to every character (a global Test setting).'
        )
        self._guidance_edit.textChanged.connect(self._on_guidance_changed)
        guid_row.addWidget(self._guidance_edit, 1)
        layout.addLayout(guid_row)

        gen_row = QHBoxLayout()
        gen_row.addWidget(QLabel('How many:'))
        self._count_spin = QSpinBox()
        self._count_spin.setRange(1, 20)
        self._count_spin.setValue(max(1, int(count or 3)))
        self._count_spin.setToolTip(
            'How many objectives the Generate button asks the model for, '
            'and how many active objectives the dynamic mode keeps the '
            'list topped up to.'
        )
        gen_row.addWidget(self._count_spin)
        self._generate_btn = QPushButton('Generate')
        self._generate_btn.clicked.connect(self._on_generate)
        self._generate_btn.setToolTip(
            'Ask the model to propose objectives for this chat, based on '
            'the character card. They are added to the list (nothing is '
            'overwritten).'
        )
        gen_row.addWidget(self._generate_btn)
        gen_row.addStretch()
        layout.addLayout(gen_row)

        self._auto_check = QCheckBox(
            'Auto-generate objectives before the first message of a new chat'
        )
        self._auto_check.setChecked(auto_generate)
        self._auto_check.setToolTip(
            'When a new chat gets its first user message and has no '
            'objectives yet, one extra request asks the model for '
            'objectives before the reply is generated.\n'
            'Applies to every character (a global Test setting).'
        )
        self._auto_check.toggled.connect(self._on_auto_toggled)
        layout.addWidget(self._auto_check)

        self._complete_check = QCheckBox(
            'Let the model mark objectives completed as the chat progresses'
        )
        self._complete_check.setChecked(auto_complete)
        self._complete_check.setToolTip(
            'After every reply, one extra request shows the model the '
            'active objectives and the recent conversation, and it '
            'reports which goals the story has achieved. Completed '
            'objectives stay in the list, are shown with a strike-through '
            'and are no longer sent as goals.\n'
            'Applies to every character (a global Test setting).'
        )
        self._complete_check.toggled.connect(self._on_complete_toggled)
        layout.addWidget(self._complete_check)

        self._dynamic_check = QCheckBox(
            'Dynamic objectives: generate new ones as others complete or '
            'the chat changes'
        )
        self._dynamic_check.setChecked(dynamic)
        self._dynamic_check.setToolTip(
            'Keeps the objectives moving with the chat: whenever the '
            'active list drops below the "How many" target - because '
            'objectives were completed - the model generates replacements '
            'grounded in the character card, the current objectives and '
            'the recent conversation.\n'
            'Turns on the completion check after each reply.\n'
            'Applies to every character (a global Test setting).'
        )
        self._dynamic_check.toggled.connect(self._on_dynamic_toggled)
        layout.addWidget(self._dynamic_check)

        self._refresh()

    # ---- list editing ----

    def _refresh(self) -> None:
        self._refreshing = True
        try:
            self._list.clear()
            for i, o in enumerate(self._objectives):
                completed = bool(o.get('completed', False))
                text = o.get('text', '')
                item = QListWidgetItem(f'✓ {text}' if completed else text)
                item.setFlags(
                    Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                )
                item.setCheckState(
                    Qt.CheckState.Checked if o.get('enabled', True)
                    else Qt.CheckState.Unchecked
                )
                if completed:
                    font = QFont(item.font())
                    font.setStrikeOut(True)
                    item.setFont(font)
                    item.setForeground(Qt.GlobalColor.gray)
                # Long text stays readable on hover.
                item.setData(Qt.ItemDataRole.ToolTipRole, o.get('text', ''))
                item.setData(Qt.ItemDataRole.UserRole, i)
                self._list.addItem(item)
        finally:
            self._refreshing = False

    def _selected_index(self) -> int | None:
        item = self._list.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _emit_changed(self) -> None:
        self.objectives_changed.emit(self._objectives)

    def _on_add(self) -> None:
        dlg = TextEditDialog(
            title='Add Objective',
            placeholder='e.g. Convince {{user}} to stay the night...',
            parent=self,
        )
        accepted = dlg.exec() == self.DialogCode.Accepted
        text = dlg.text().strip()
        dlg.deleteLater()
        if accepted and text:
            self._objectives.append(new_objective_entry(text, source='manual'))
            self._refresh()
            self._emit_changed()

    def _on_edit(self) -> None:
        self._edit_at(self._selected_index())

    def _on_item_double_clicked(self, item) -> None:
        self._edit_at(item.data(Qt.ItemDataRole.UserRole))

    def _edit_at(self, idx: int | None) -> None:
        if idx is None or not 0 <= idx < len(self._objectives):
            return
        o = self._objectives[idx]
        dlg = TextEditDialog(o.get('text', ''), title='Edit Objective', parent=self)
        accepted = dlg.exec() == self.DialogCode.Accepted
        new_text = dlg.text().strip()
        dlg.deleteLater()
        if accepted and new_text:
            o['text'] = new_text
            self._refresh()
            self._emit_changed()

    def _on_remove(self) -> None:
        idx = self._selected_index()
        if idx is None or not 0 <= idx < len(self._objectives):
            return
        if QMessageBox.question(
            self, 'Remove Objective', 'Remove this objective?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            del self._objectives[idx]
            self._refresh()
            self._emit_changed()

    def _on_toggle_done(self) -> None:
        """Mark the selected objective completed (or active again)."""
        idx = self._selected_index()
        if idx is None or not 0 <= idx < len(self._objectives):
            return
        o = self._objectives[idx]
        o['completed'] = not bool(o.get('completed', False))
        self._refresh()
        self._list.setCurrentRow(idx)
        self._emit_changed()

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        if self._refreshing:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        if idx is None or not 0 <= idx < len(self._objectives):
            return
        enabled = item.checkState() == Qt.CheckState.Checked
        if self._objectives[idx].get('enabled', True) == enabled:
            return
        self._objectives[idx]['enabled'] = enabled
        self._emit_changed()

    # ---- generation ----

    def _on_generate(self) -> None:
        self.generate_requested.emit(self._count_spin.value())

    def _on_guidance_changed(self, text: str) -> None:
        self.guidance_changed.emit(text)

    def _on_auto_toggled(self, checked: bool) -> None:
        self.auto_generate_changed.emit(checked)

    def _on_complete_toggled(self, checked: bool) -> None:
        self.auto_complete_changed.emit(checked)

    def _on_dynamic_toggled(self, checked: bool) -> None:
        if checked:
            # Dynamic objectives act on completions, so the per-reply
            # status check comes with them.
            self._complete_check.setChecked(True)
        self.dynamic_changed.emit(checked)

    # ---- state pushed in from the owner ----

    def set_objectives(self, objectives: list[dict]) -> None:
        self._objectives = [dict(o) for o in (objectives or [])]
        self._refresh()

    def set_generating(self, active: bool) -> None:
        self._generate_btn.setEnabled(not active)
        self._generate_btn.setText('Generating...' if active else 'Generate')

    def set_auto_generate(self, value: bool) -> None:
        self._auto_check.blockSignals(True)
        self._auto_check.setChecked(bool(value))
        self._auto_check.blockSignals(False)

    def set_auto_complete(self, value: bool) -> None:
        self._complete_check.blockSignals(True)
        self._complete_check.setChecked(bool(value))
        self._complete_check.blockSignals(False)

    def set_dynamic(self, value: bool) -> None:
        self._dynamic_check.blockSignals(True)
        self._dynamic_check.setChecked(bool(value))
        self._dynamic_check.blockSignals(False)

    def set_guidance(self, value: str) -> None:
        self._guidance_edit.blockSignals(True)
        self._guidance_edit.setText(str(value or ''))
        self._guidance_edit.blockSignals(False)

    def set_count(self, value: int) -> None:
        try:
            n = max(1, int(value or 3))
        except (TypeError, ValueError):
            n = 3
        self._count_spin.setValue(n)

    def count(self) -> int:
        return self._count_spin.value()

    def guidance(self) -> str:
        return self._guidance_edit.text().strip()
