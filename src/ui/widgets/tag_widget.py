from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from src.ui.widgets.flow_layout import FlowLayout


class TagChip(QWidget):
    removed = pyqtSignal(str)

    def __init__(self, tag: str, removable: bool = True, parent: QWidget | None = None):
        super().__init__(parent)
        self.tag = tag
        self.setObjectName('tagChip')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 3, 6, 3)
        layout.setSpacing(3)

        label = QLabel(tag)
        label.setObjectName('tagText')
        # Tags come from card data (untrusted): plain text only.
        label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(label)

        if removable:
            btn = QPushButton('×')
            btn.setObjectName('tagRemove')
            btn.setFixedSize(17, 17)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f'Remove {tag}')
            btn.clicked.connect(lambda: self.removed.emit(self.tag))
            layout.addWidget(btn)


class TagWidget(QWidget):
    tags_changed = pyqtSignal(list)

    def __init__(self, editable: bool = True, parent: QWidget | None = None):
        super().__init__(parent)
        self._tags: list[str] = []
        self._editable = editable

        self._layout = FlowLayout(self, margin=2, h_spacing=5, v_spacing=5)

    def set_tags(self, tags: list[str]) -> None:
        self._tags = list(tags)
        self._rebuild()

    def get_tags(self) -> list[str]:
        return list(self._tags)

    def add_tag(self, tag: str) -> None:
        tag = tag.strip().lower()
        if tag and tag not in self._tags:
            self._tags.append(tag)
            self._rebuild()
            self.tags_changed.emit(self._tags)

    def _remove_tag(self, tag: str) -> None:
        if tag in self._tags:
            self._tags.remove(tag)
            self._rebuild()
            self.tags_changed.emit(self._tags)

    def _rebuild(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item and item.widget():
                chip = item.widget()
                chip.setParent(None)
                chip.deleteLater()
        for tag in self._tags:
            chip = TagChip(tag, removable=self._editable)
            if self._editable:
                chip.removed.connect(self._remove_tag)
            self._layout.addWidget(chip)
