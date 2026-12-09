"""Keyboard focus outlines, control naming, and activation helpers for Fluent widgets."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QWidget
from qfluentwidgets import SwitchButton, setCustomStyleSheet

from soundweaver.ui import fluent

_FOCUSABLE_KINDS = (
    "QPushButton",
    "QToolButton",
    "QLineEdit",
    "QCheckBox",
    "QComboBox",
    "QAbstractSpinBox",
)


def focus_ring(control: QWidget) -> None:
    """Apply a visible 2 px Fluent 2 keyboard focus border on controls whose paint omits it."""
    kind = next((cls for cls in _FOCUSABLE_KINDS if control.inherits(cls)), None)
    if kind is None:
        return
    rule = f"{kind}:focus {{ border: 2px solid %s; }}"
    setCustomStyleSheet(
        control,
        rule % fluent.focus_stroke_hex(False),
        rule % fluent.focus_stroke_hex(True),
    )


def name_control(control: QWidget, text: str) -> None:
    """Name a control whose purpose is otherwise conveyed only by an icon or its position."""
    control.setAccessibleName(text)
    control.setToolTip(text)
    control.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    if control.inherits("QToolButton"):
        setCustomStyleSheet(
            control,
            f"QToolButton:focus {{ border: 2px solid {fluent.focus_stroke_hex(False)}; }}",
            f"QToolButton:focus {{ border: 2px solid {fluent.focus_stroke_hex(True)}; }}",
        )


class _FocusOutline(QWidget):
    """Draw focus around Fluent controls whose own paint omits it."""

    def __init__(self, control: QWidget) -> None:
        super().__init__(control)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(control.rect())
        self.hide()
        control.installEventFilter(self)
        fluent.on_theme_change(self.update)

    def eventFilter(self, control: QWidget, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.FocusIn:
            self.show()
            self.raise_()
        elif kind == QEvent.Type.FocusOut:
            self.hide()
        elif kind == QEvent.Type.Resize:
            self.setGeometry(control.rect())
        return False

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(fluent.focus_stroke(), 2))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 4, 4)


class _KeyboardActivation(QObject):
    def __init__(self, control: QWidget, activate: Callable[[], None]) -> None:
        super().__init__(control)
        self._activate = activate
        control.installEventFilter(self)

    def eventFilter(self, control: QWidget, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and event.key() in (
            Qt.Key.Key_Space,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            if not event.isAutoRepeat():
                self._activate()
            return True
        return False


def keyboard_activate(control: QWidget, text: str, activate: Callable[[], None]) -> None:
    """Give custom-painted click targets a tab stop and standard activation keys."""
    name_control(control, text)
    _FocusOutline(control)
    _KeyboardActivation(control, activate)


def name_switch(switch: SwitchButton, text: str) -> None:
    """Expose the checkable child as the switch's keyboard stop and accessible control."""
    switch.setAccessibleName(text)
    switch.indicator.setAccessibleName(text)
    switch.indicator.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    _FocusOutline(switch.indicator)
