"""Checkable track list widget with select-all / deselect-all links and keyed selection memory."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QGridLayout, QHBoxLayout, QListWidgetItem, QWidget
from qfluentwidgets import HyperlinkButton

from soundweaver.core.i18n import t
from soundweaver.ui import fluent
from soundweaver.ui.accessibility import focus_ring
from soundweaver.ui.widgets import HintList, hint_label

_MAX_ROWS = 8
_PENDING = Qt.ItemDataRole.UserRole + 1


def select_all_row(check_all: Callable[[bool], None], count: QWidget) -> QHBoxLayout:
    """Select all / select none links, and a count of what is ticked at the far end."""
    row = QHBoxLayout()
    row.setSpacing(4)
    for text, state in ((t("action.select_all"), True), (t("action.deselect_all"), False)):
        button = HyperlinkButton()
        button.setText(text)
        focus_ring(button)
        button.clicked.connect(lambda _=False, on=state: check_all(on))
        row.addWidget(button)
    row.addStretch(1)
    row.addWidget(count)
    return row


@dataclass(frozen=True, slots=True)
class TrackItem:
    key: str
    text: str
    tooltip: str = ""
    pending: bool = False


class TrackList(QWidget):
    """A checkable list of tracks with select-all / none, remembering what was ticked by key."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.list = HintList(t("widgets.empty_tracks"))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setUniformItemSizes(True)
        self.list.itemChanged.connect(lambda _item: self._remember())
        self.count_label = hint_label(wrap=False)
        buttons = select_all_row(self.check_all, self.count_label)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.list, 0, 0)
        layout.setVerticalSpacing(4)
        layout.addLayout(buttons, 1, 0)
        self.changed.connect(self._count)
        self._memory: set[str] = set()
        fluent.on_theme_change(self._recolor)

    def checked(self) -> set[str]:
        return {
            self.list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        }

    def seed(self, keys: set[str]) -> None:
        """Start from remembered keys, before any layout has been shown."""
        self._memory = set(keys)

    def keys(self) -> set[str]:
        """Every ticked key, also those the current layout does not show."""
        return set(self._memory)

    def set_tracks(
        self, tracks: Sequence[TrackItem], checked: set[str], remember: bool = True
    ) -> None:
        """Show `tracks` ticked by `checked`; `remember=False` shows a default without keeping it."""
        if remember:
            shown = {track.key for track in tracks}
            self._memory = (self._memory - shown) | (checked & shown)
        self.list.blockSignals(True)
        self.list.clear()
        for track in tracks:
            item = QListWidgetItem(track.text)
            item.setData(Qt.ItemDataRole.UserRole, track.key)
            item.setToolTip(track.tooltip)
            item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsSelectable
            )
            on = track.key in checked
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            item.setData(_PENDING, track.pending)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._recolor()
        self._count()
        self._fit()

    def _recolor(self) -> None:
        """Grey the pending tracks in the current theme's secondary colour."""
        dim = fluent.dim()
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(_PENDING):
                item.setForeground(dim)
        self.list.blockSignals(False)

    def _fit(self) -> None:
        """As tall as the tracks, so a layout's stems show without scrolling, up to a point."""
        row = self.list.sizeHintForRow(0) if self.list.count() else 38
        rows = min(max(self.list.count(), 3), _MAX_ROWS)
        self.list.setFixedHeight(rows * row + 2 * self.list.frameWidth() + 10)

    def check_all(self, on: bool) -> None:
        self.list.blockSignals(True)
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(state)
        self.list.blockSignals(False)
        self._remember()

    def _remember(self) -> None:
        shown = {self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())}
        self._memory = (self._memory - shown) | self.checked()
        self.changed.emit()

    def _count(self) -> None:
        total = self.list.count()
        self.count_label.setText(
            t("widgets.selected_count", selected=len(self.checked()), total=total) if total else ""
        )
