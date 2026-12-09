"""Small reusable widgets shared by the panels; re-exports accessibility and layout helpers."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QWidget,
)
from qfluentwidgets import (
    CaptionLabel,
    ColorDialog,
    CompactSpinBox,
    FluentIcon,
    LineEdit,
    PushButton,
    SegmentedWidget,
    ToolButton,
    TreeWidget,
)

from soundweaver.core.i18n import t
from soundweaver.ui import fluent
from soundweaver.ui.accessibility import (
    focus_ring,
    keyboard_activate,
    name_control,
    name_switch,
)
from soundweaver.ui.layout import (
    CARD_MARGINS,
    FIELD_SPACING,
    INLINE_SPACING,
    PAGE_MARGINS,
    PAIR_GAP,
    ROW_SPACING,
    SECTION_SPACING,
    AdaptiveColumns,
    Card,
    CurrentPageStack,
    SettingsGrid,
    field_label,
    form,
    hbox,
    section,
    size_row,
)
from soundweaver.ui.scrolling import DirectListWidget, use_direct_wheel

__all__ = [
    "CARD_MARGINS",
    "FIELD_SPACING",
    "INLINE_SPACING",
    "PAGE_MARGINS",
    "PAIR_GAP",
    "PREVIEW_STYLE",
    "ROW_SPACING",
    "SECTION_SPACING",
    "AdaptiveColumns",
    "Card",
    "ColorButton",
    "CurrentPageStack",
    "Debouncer",
    "HintList",
    "HintTree",
    "SegmentedChoice",
    "SettingsGrid",
    "browse_row",
    "field_label",
    "fixed_width",
    "focus_ring",
    "form",
    "format_time",
    "hbox",
    "hex_name",
    "hint_label",
    "keyboard_activate",
    "name_control",
    "name_switch",
    "paint_empty_hint",
    "preview_label",
    "section",
    "size_row",
    "spin",
    "swatch_icon",
]


class SegmentedChoice(SegmentedWidget):
    """Expose the selected segment as a checked button and support arrow navigation."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._group = QButtonGroup(self)
        self.currentItemChanged.connect(lambda key: self.widget(key).setChecked(True))

    def add_choice(
        self, key: str, text: str, select: Callable[[], None], icon: FluentIcon | QIcon | None = None,
    ) -> None:
        button = self.addItem(key, text, lambda _checked: select(), icon)
        self._group.addButton(button)
        button.setCheckable(True)
        keyboard_activate(button, text, button.click)
        button.installEventFilter(self)

    def eventFilter(self, control: QWidget, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            buttons = self._group.buttons()
            step = -1 if event.key() == Qt.Key.Key_Left else 1
            button = buttons[(buttons.index(control) + step) % len(buttons)]
            button.click()
            button.setFocus(Qt.FocusReason.OtherFocusReason)
            return True
        return super().eventFilter(control, event)


def format_time(seconds: float) -> str:
    whole = max(0, int(seconds))
    return f"{whole // 60}:{whole % 60:02d}"


def hex_name(color: QColor) -> str:
    return color.name(QColor.NameFormat.HexRgb)


def swatch_icon(color: QColor, size: int = 16) -> QIcon:
    """A rounded colour chip with a faint outline, visible on light and dark alike."""
    scale = max(1.0, QGuiApplication.instance().devicePixelRatio())
    pix = QPixmap(round(size * scale), round(size * scale))
    pix.setDevicePixelRatio(scale)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0.5, 0.5, size - 1, size - 1, size / 4, size / 4)
    painter.fillPath(path, color)
    painter.setPen(QColor(128, 128, 128, 110))
    painter.drawPath(path)
    painter.end()
    return QIcon(pix)


class ColorButton(PushButton):
    """A button showing its colour; clicking opens the colour dialog."""

    colorChanged = Signal(QColor)

    def __init__(self, color: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = title
        self._color = QColor(color)
        self.setAccessibleName(title)
        self.clicked.connect(self._pick)
        self._sync()

    def color(self) -> QColor:
        return QColor(self._color)

    def hex(self) -> str:
        return hex_name(self._color)

    def setColor(self, color: QColor | str) -> None:
        color = QColor(color)
        if color.isValid() and color != self._color:
            self._color = color
            self._sync()
            self.colorChanged.emit(QColor(color))

    def _sync(self) -> None:
        self.setIcon(swatch_icon(self._color))
        self.setText(hex_name(self._color))

    def _pick(self) -> None:
        dialog = ColorDialog(self._color, self._title, self.window())
        dialog.yesButton.setText(t("action.confirm"))
        dialog.cancelButton.setText(t("action.cancel"))
        dialog.colorChanged.connect(self.setColor)
        dialog.exec()


def fixed_width(box: QAbstractSpinBox) -> None:
    """Keep a spin box at its own size hint: a stretched spin reads as a text field."""
    policy = box.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Fixed)
    box.setSizePolicy(policy)


def spin(low: int, high: int, value: int, suffix: str = "", step: int = 1) -> CompactSpinBox:
    box = CompactSpinBox()
    box.setRange(low, high)
    box.setValue(value)
    box.setSuffix(suffix)
    box.setSingleStep(step)
    box.setAccelerated(True)
    fixed_width(box)
    return box


def browse_row(
    placeholder: str, slot: Callable[[], None], tooltip: str = ""
) -> tuple[LineEdit, ToolButton, QHBoxLayout]:
    edit = LineEdit()
    edit.setPlaceholderText(placeholder)
    edit.setClearButtonEnabled(True)
    button = ToolButton(FluentIcon.FOLDER)
    name_control(button, tooltip or t("action.browse"))
    button.clicked.connect(slot)
    row = QHBoxLayout()
    row.setSpacing(INLINE_SPACING)
    row.addWidget(edit, 1)
    row.addWidget(button)
    return edit, button, row


def paint_empty_hint(view: QAbstractItemView, text: str) -> None:
    """Draw centered dim placeholder text inside an empty item view."""
    painter = QPainter(view.viewport())
    painter.setPen(fluent.dim())
    painter.drawText(
        view.viewport().rect().adjusted(16, 16, -16, -16),
        Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
        text,
    )
    painter.end()


class HintTree(TreeWidget):
    """A tree that says what belongs in it while it is empty."""

    def __init__(self, empty_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.empty_text = empty_text
        use_direct_wheel(self)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.topLevelItemCount():
            paint_empty_hint(self, self.empty_text)


class HintList(DirectListWidget):
    """A list that says what belongs in it while it is empty."""

    def __init__(
        self, empty_text: str, parent: QWidget | None = None, *, transparent: bool = False
    ) -> None:
        super().__init__(parent, transparent=transparent)
        self.empty_text = empty_text

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.count():
            paint_empty_hint(self, self.empty_text)


PREVIEW_STYLE = (
    "border: 1px solid rgba(128, 128, 128, 0.35); border-radius: 6px;"
    "background: rgba(128, 128, 128, 0.08);"
)


def preview_label(tooltip: str = "", text: str = "", side: int = 120) -> QLabel:
    label = CaptionLabel(text)
    label.setFixedSize(side, side)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setStyleSheet(PREVIEW_STYLE)
    label.setWordWrap(True)
    if tooltip:
        label.setToolTip(tooltip)
    return label


def hint_label(text: str = "", wrap: bool = True) -> CaptionLabel:
    """Secondary text; `wrap=False` for a short note in a row, which wrapping would chop up."""
    label = CaptionLabel(text)
    label.setWordWrap(wrap)
    fluent.secondary(label)
    return label


class Debouncer(QObject):
    """Runs `slot` once a burst of `poke()` calls has been quiet for `ms` milliseconds."""

    def __init__(self, slot: Callable[[], None], ms: int = 400, parent: QObject | None = None):
        super().__init__(parent)
        self._slot = slot
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(ms)
        self._timer.timeout.connect(slot)

    def poke(self) -> None:
        self._timer.start()

    def flush(self) -> None:
        if self._timer.isActive():
            self.now()

    def now(self) -> None:
        """Run at once, dropping the pending call."""
        self._timer.stop()
        self._slot()
