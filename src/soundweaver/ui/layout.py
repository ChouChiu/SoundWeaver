"""Shared spacing constants, cards, adaptive columns, and form-grid layout helpers."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLayout,
    QLineEdit,
    QScrollArea,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import BodyLabel, CompactSpinBox, SimpleCardWidget, StrongBodyLabel

# One spacing scale for every page, so the pages line up with each other.
PAGE_MARGINS = (16, 16, 16, 16)
SECTION_SPACING = 16
CARD_MARGINS = (16, 12, 16, 12)
ROW_SPACING = 8
FIELD_SPACING = 12
INLINE_SPACING = 8
PAIR_GAP = 24


class CurrentPageStack(QStackedLayout):
    """Use the visible form's dimensions, including when switching to a smaller form."""

    def sizeHint(self) -> QSize:
        return self.currentWidget().sizeHint()

    def minimumSize(self) -> QSize:
        return self.currentWidget().minimumSizeHint()

    def hasHeightForWidth(self) -> bool:
        return self.currentWidget().hasHeightForWidth()

    def heightForWidth(self, width: int) -> int:
        return self.currentWidget().heightForWidth(width)


class AdaptiveColumns(QWidget):
    """Place two content groups on a grid and stack them when the viewport narrows."""

    def __init__(
        self, primary: QWidget, secondary: QWidget, *, breakpoint: int, spacing: int = SECTION_SPACING
    ) -> None:
        super().__init__()
        self._primary = primary
        self._secondary = secondary
        self._breakpoint = breakpoint
        self._wide = False
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(spacing)
        self._grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._grid.addWidget(primary, 0, 0, Qt.AlignmentFlag.AlignTop)
        self._grid.addWidget(secondary, 1, 0, Qt.AlignmentFlag.AlignTop)
        self._grid.setColumnStretch(0, 1)
        self._grid.setRowStretch(2, 1)

    def minimumSizeHint(self) -> QSize:
        sizes = self._primary.minimumSizeHint(), self._secondary.minimumSizeHint()
        return QSize(max(size.width() for size in sizes), self._grid.minimumSize().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        minimum = sum(
            widget.minimumSizeHint().width() for widget in (self._primary, self._secondary)
        ) + self._grid.spacing()
        wide = self.width() >= max(self._breakpoint, minimum)
        if wide != self._wide:
            self._wide = wide
            self._grid.removeWidget(self._secondary)
            self._grid.addWidget(
                self._secondary, 0 if wide else 1, int(wide), Qt.AlignmentFlag.AlignTop
            )
            self._grid.setColumnStretch(0, 2 if wide else 1)
            self._grid.setColumnStretch(1, int(wide))


def hbox(
    *items: QWidget | str | int, stretch: bool = True, spacing: int = FIELD_SPACING
) -> QHBoxLayout:
    """A row of widgets; strings become labels, ints become spacing."""
    row = QHBoxLayout()
    row.setSpacing(spacing)
    for item in items:
        if isinstance(item, str):
            row.addWidget(BodyLabel(item))
        elif isinstance(item, int):
            row.addSpacing(item)
        else:
            row.addWidget(item)
    if stretch:
        row.addStretch(1)
    return row


def size_row(width: CompactSpinBox, height: CompactSpinBox) -> QHBoxLayout:
    return hbox(width, "×", height, spacing=INLINE_SPACING)


class Card(SimpleCardWidget):
    """A Fluent card with an optional title, holding one body layout or widget."""

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(*CARD_MARGINS)
        self._layout.setSpacing(ROW_SPACING)
        if title:
            self._layout.addWidget(StrongBodyLabel(title))

    def set_body(self, content: QLayout | QWidget, stretch: int = 1) -> None:
        if isinstance(content, QWidget):
            self._layout.addWidget(content, stretch)
        else:
            self._layout.addLayout(content, stretch)


def section(title: str, content: QLayout | QWidget) -> Card:
    card = Card(title)
    card.set_body(content)
    return card


def _first_widget(target: QWidget | QLayout | None) -> QWidget | None:
    if isinstance(target, QWidget):
        return target
    if isinstance(target, QLayout):
        for idx in range(target.count()):
            item = target.itemAt(idx)
            if item is None:
                continue
            found = _first_widget(item.widget() or item.layout())
            if found is not None:
                return found
    return None


def field_label(text: str, field: QWidget | QLayout | None) -> BodyLabel:
    """A label naming `field`, tied to it so screen readers and mnemonics find the field."""
    label = BodyLabel(text)
    buddy = _first_widget(field)
    if buddy is not None:
        label.setBuddy(buddy)
        clean = text.rstrip("：:")
        if clean and not buddy.accessibleName():
            buddy.setAccessibleName(clean)
    return label


def form(rows: Iterable[tuple[str, QWidget | QLayout]]) -> QFormLayout:
    layout = QFormLayout()
    layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
    layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    layout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    layout.setHorizontalSpacing(FIELD_SPACING)
    layout.setVerticalSpacing(ROW_SPACING)
    for label, field in rows:
        layout.addRow(field_label(label, field), field)
    return layout


Cell = QWidget | QLayout
Row = tuple[str, Cell, str | None, Cell | None]


class SettingsGrid(QWidget):
    """Place related settings side by side where the available width permits."""

    def __init__(self, rows: Sequence[Row]) -> None:
        super().__init__()
        self._rows = [
            (self._field(left_label, left), self._field(right_label, right) if right else None)
            for left_label, left, right_label, right in rows
        ]
        self._wide = True
        self._shared: tuple[int, int, int] | None = None
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(FIELD_SPACING)
        self._grid.setVerticalSpacing(ROW_SPACING)
        self._grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._place_fields()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_group()

    def _field(self, label: str | None, control: Cell) -> tuple[BodyLabel, QWidget]:
        if isinstance(control, QLayout):
            field = QWidget(self)
            field.setLayout(control)
            control.setContentsMargins(0, 0, 0, 0)
        else:
            field = control
        return field_label(label or "", control), field

    @staticmethod
    def _width(field: tuple[QWidget, QWidget]) -> tuple[int, int]:
        label, control = field
        return label.sizeHint().width(), max(control.minimumWidth(), control.minimumSizeHint().width())

    def _content_widths(self) -> tuple[int, int, int]:
        labels, left, right = 0, 0, 0
        for first, second in self._rows:
            left = max(left, self._width(first)[1])
            labels = max(labels, self._width(first)[0])
            if second is not None:
                right_label, _right_field = self._width(second)
                labels = max(labels, right_label)
                right = max(right, right_label)
        return labels, left, right

    def _two_column_width(self) -> int:
        pairs = [(first, second) for first, second in self._rows if second is not None]
        if not pairs:
            return 0
        labels, left_field, right_labels = self._shared or self._content_widths()
        right_fields = max(self._width(second)[1] for _, second in pairs)
        return labels + left_field + right_labels + right_fields + PAIR_GAP + FIELD_SPACING * 3

    def _sync_group(self) -> None:
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        group = [*parent.findChildren(SettingsGrid)] if parent is not None else [self]
        if self not in group:
            group.append(self)
        shared = (
            max(g._content_widths()[0] for g in group),
            max(g._content_widths()[1] for g in group),
            max(g._content_widths()[2] for g in group),
        )
        for grid in group:
            if grid._shared != shared:
                grid._shared = shared
                grid._wide = grid.width() >= grid._two_column_width()
                grid._place_fields()
                grid.updateGeometry()

    def minimumSizeHint(self) -> QSize:
        fields = [self._width(field) for row in self._rows for field in row if field is not None]
        labels, controls = zip(*fields, strict=True)
        width = max(labels) + FIELD_SPACING + max(controls)
        return QSize(max(width, self._grid.minimumSize().width()), self._grid.minimumSize().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        wide = self.width() >= self._two_column_width()
        if self._wide != wide:
            self._wide = wide
            self._place_fields()
            self.updateGeometry()

    def _place_fields(self) -> None:
        grid = self._grid
        while grid.count():
            grid.takeAt(0)
        for column in range(6):
            grid.setColumnMinimumWidth(column, 0)
            grid.setColumnStretch(column, 0)
        labels, left_fields, right_labels = self._shared or self._content_widths()
        grid.setColumnMinimumWidth(0, labels)
        if self._wide:
            grid.setColumnMinimumWidth(1, left_fields)
            grid.setColumnMinimumWidth(2, PAIR_GAP - FIELD_SPACING)
            grid.setColumnMinimumWidth(3, right_labels)
            grid.setColumnStretch(5, 1)
        else:
            grid.setColumnStretch(1, 1)

        row = 0
        for first, second in self._rows:
            self._place_field(first, row, 0, span=5 if self._wide and second is None else 1)
            if second is not None:
                if self._wide:
                    self._place_field(second, row, 3)
                else:
                    row += 1
                    self._place_field(second, row, 0)
            row += 1

    def _place_field(
        self, field: tuple[BodyLabel, QWidget], row: int, column: int, span: int = 1,
    ) -> None:
        label, control = field
        self._grid.addWidget(label, row, column, Qt.AlignmentFlag.AlignVCenter)
        alignment = Qt.AlignmentFlag.AlignLeft
        if isinstance(control, QLineEdit) or control.layout() is not None:
            alignment = Qt.AlignmentFlag(0)
        self._grid.addWidget(control, row, column + 1, 1, span, alignment)
