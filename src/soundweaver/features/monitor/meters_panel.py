"""Channel & object meter sidebar panel for the 3D spatial audio monitor."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import SimpleCardWidget, ToolButton

from soundweaver.core.i18n import t
from soundweaver.features.monitor.meters import MeterRow, object_color
from soundweaver.features.monitor.mix import SILENCE_DB, ObjectSnapshot
from soundweaver.ui import fluent, widgets
from soundweaver.ui.scrolling import DirectScrollArea


class MetersPanel(SimpleCardWidget):
    """Right-hand meter card with Channels/Objects toggle, M/S controls, and object selection."""

    object_selected = Signal(object)  # int | None
    mute_channel = Signal(int)
    solo_channel = Signal(int)
    mute_object = Signal(int)
    solo_object = Signal(int)
    clear_ms_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(280)
        self.mode = "channels"
        self.rows: list[MeterRow] = []
        self._object_ids: tuple[int, ...] = ()
        self._selected_object: int | None = None
        self._active_channels: tuple[str, ...] = ()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(widgets.ROW_SPACING)

        header = QHBoxLayout()
        header.setSpacing(6)
        tabs = widgets.SegmentedChoice(self)
        tabs.add_choice("channels", t("monitor.channels"), lambda: self.set_mode("channels"))
        tabs.add_choice("objects", t("monitor.objects"), lambda: self.set_mode("objects"))
        tabs.setCurrentItem(self.mode)
        btn_clear_ms = ToolButton(fluent.icon("edit-clear"), self)
        widgets.name_control(btn_clear_ms, t("monitor.clear_ms"))
        btn_clear_ms.clicked.connect(self.clear_ms_requested.emit)
        header.addWidget(tabs, 1)
        header.addWidget(btn_clear_ms)
        layout.addLayout(header)

        scroll = DirectScrollArea(self)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        self._container = QWidget(scroll)
        self._rows_layout = QVBoxLayout(self._container)
        self._rows_layout.setContentsMargins(2, 4, 2, 4)
        self._rows_layout.setSpacing(4)
        self._empty_objects = widgets.hint_label(t("monitor.no_objects"))
        self._rows_layout.addWidget(self._empty_objects)
        self._rows_layout.addStretch(1)
        scroll.setWidget(self._container)
        scroll.enableTransparentBackground()
        layout.addWidget(scroll, 1)

        self._channel_ms = lambda: (set(), set())
        self._object_ms = lambda: (set(), set())
        self._latest: tuple[list[float], list[ObjectSnapshot]] = ([], [])

    def bind_state_sources(
        self,
        active_channels: Sequence[str],
        channel_ms,
        object_ms,
    ) -> None:
        self._active_channels = tuple(active_channels)
        self._channel_ms = channel_ms
        self._object_ms = object_ms

    def set_mode(self, mode: str) -> None:
        if mode != self.mode:
            self.mode = mode
            self.rebuild(self._active_channels)

    def reset_objects(self, count: int = 0, active_channels: Sequence[str] | None = None) -> None:
        self._latest = ([], [])
        self._object_ids = tuple(range(count))
        self.set_selected_object(None)
        self.rebuild(active_channels if active_channels is not None else self._active_channels)

    def set_selected_object(self, index: int | None) -> None:
        self._selected_object = index
        if self.mode == "objects":
            for row in self.rows:
                row.set_selected(row.index == index)
        self.object_selected.emit(index)

    def _toggle_selection(self, index: int) -> None:
        self.set_selected_object(None if index == self._selected_object else index)

    def rebuild(self, active_channels: Sequence[str]) -> None:
        self._active_channels = tuple(active_channels)
        for row in self.rows:
            self._rows_layout.removeWidget(row)
            row.deleteLater()
        self.rows.clear()
        objects = self.mode == "objects"
        entries = (
            ((index, t("monitor.object_name", number=index + 1)) for index in self._object_ids)
            if objects
            else enumerate(self._active_channels)
        )
        self._empty_objects.setVisible(objects and not self._object_ids)
        for index, label in entries:
            color = object_color(index) if objects else None
            row = MeterRow(index, label, color, is_object=objects, parent=self._container)
            if objects:
                row.object_clicked.connect(self._toggle_selection)
                row.mute_clicked.connect(self.mute_object.emit)
                row.solo_clicked.connect(self.solo_object.emit)
                row.set_selected(index == self._selected_object)
            else:
                row.mute_clicked.connect(self.mute_channel.emit)
                row.solo_clicked.connect(self.solo_channel.emit)
            self._rows_layout.insertWidget(self._rows_layout.count() - 1, row)
            self.rows.append(row)
        self._update_rows()

    def update_telemetry(
        self,
        active_channels: Sequence[str],
        ch_dbs: list[float],
        objs: list[ObjectSnapshot],
    ) -> None:
        self._active_channels = tuple(active_channels)
        self._latest = (ch_dbs, objs)
        ids = tuple(sorted(obj.index for obj in objs)) if objs else self._object_ids
        objects_changed = ids != self._object_ids
        self._object_ids = ids
        if self._selected_object is not None and self._selected_object not in ids:
            self.set_selected_object(None)
        rebuild = (
            objects_changed
            if self.mode == "objects"
            else len(self.rows) != len(self._active_channels)
        )
        if rebuild:
            self.rebuild(self._active_channels)
        else:
            self._update_rows()

    def _update_rows(self) -> None:
        ch_dbs, objs = self._latest
        if self.mode == "objects":
            states = {obj.index: obj for obj in objs}
            muted, soloed = self._object_ms()
            for row in self.rows:
                index = row.index
                if obj := states.get(index):
                    row.set_state(obj.level_db, index in muted, index in soloed, (obj.x, obj.y))
                else:
                    row.set_state(SILENCE_DB, index in muted, index in soloed)
        else:
            muted, soloed = self._channel_ms()
            for row in self.rows:
                index = row.index
                db = ch_dbs[index] if index < len(ch_dbs) else SILENCE_DB
                row.set_state(db, index in muted, index in soloed)
