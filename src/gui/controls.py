"""Small widgets shared by the settings, the bottom bar and the dialogs."""
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from src.gui.theme import LIGHT, Palette
from src.input_processor import apply_deadzone, apply_expo, apply_rate

# Painted widgets read the colours from here; theme changes replace it
palette: Palette = LIGHT


def set_palette(new: Palette):
    global palette
    palette = new


def label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    result = QLabel(text)
    result.setObjectName(name)
    result.setWordWrap(wrap)
    return result


def shortened(widget: QWidget, text: str, width: int) -> str:
    """The text as far as it fits into this many pixels, ready for a button."""
    return widget.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width).replace('&', '&&')


def _draw_chevron(widget: QWidget, right: int):
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    colour = QColor(palette.ink if widget.isEnabled() else palette.soft)
    painter.setPen(QPen(colour, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin))
    x, y = widget.width() - right, widget.height() / 2 - 2
    painter.drawPolyline([QPointF(x - 4, y), QPointF(x, y + 4), QPointF(x + 4, y)])


class Choice(QComboBox):
    """A list to choose from. Scrolling the page over it does not change it."""

    def __init__(self, options=(), parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for text, value in options:
            self.addItem(text, value)

    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        _draw_chevron(self, 16)


class GroupedChoice(Choice):
    """A long list with headings: an option without a value is one."""

    def __init__(self, options=(), parent=None):
        super().__init__(parent=parent)
        for text, *value in options:
            self.addItem(text, *value)
            if not value:
                self.model().item(self.count() - 1).setEnabled(False)
        self.setMaxVisibleItems(18)

    def keyPressEvent(self, event):
        # Some options open a window: do not run through them with the list closed
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.showPopup()
        else:
            super().keyPressEvent(event)


class MenuButton(QPushButton):
    """A button that opens a menu above itself."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("menu")
        self.menu_to_open = QMenu(self)
        # Not setMenu(): the style sheet cannot place the text of such a button
        self.clicked.connect(self._open)

    def _open(self):
        height = self.menu_to_open.sizeHint().height()
        self.menu_to_open.popup(self.mapToGlobal(QPoint(0, -height - 6)))

    def paintEvent(self, event):
        super().paintEvent(event)
        _draw_chevron(self, 18)


class _Slider(QSlider):
    def wheelEvent(self, event):
        event.ignore()


class SliderRow(QWidget):
    """Name, slider and value. Works in real numbers: value = position * step."""

    value_changed = Signal(float)

    def __init__(self, name: str, low: float, high: float, step: float, value: float,
                 text="{:.2f}", tip: str = "", parent=None):
        super().__init__(parent)
        self._step, self._text = step, text
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 3, 0, 3)
        row.setSpacing(12)
        title = label(name, wrap=False)
        title.setFixedWidth(104)
        row.addWidget(title)
        self.slider = _Slider(Qt.Orientation.Horizontal)
        self.slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.slider.setRange(round(low / step), round(high / step))
        self.slider.setAccessibleName(name)
        self.setToolTip(tip)
        row.addWidget(self.slider, stretch=1)
        self._value = label("", wrap=False)
        self._value.setFixedWidth(54)
        self._value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self._value)
        self.slider.setValue(round(value / step))
        self._show()
        self.slider.valueChanged.connect(self._changed)

    def value(self) -> float:
        return round(self.slider.value() * self._step, 3)

    def _show(self):
        self._value.setText(self._text.format(self.value()))

    def _changed(self):
        self._show()
        self.value_changed.emit(self.value())


class Switch(QCheckBox):
    """A setting that is on or off, with the name on the left."""

    def __init__(self, name: str, on: bool, parent=None):
        super().__init__(name, parent)
        self.setChecked(on)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 64, 38)

    minimumSizeHint = sizeHint

    def hitButton(self, position):
        return self.rect().contains(position)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(palette.ink))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        track = QRectF(self.width() - 46, (self.height() - 24) / 2, 42, 24)
        painter.setPen(QPen(QColor(palette.ink), 2) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.accent if self.isChecked() else palette.line))
        painter.drawRoundedRect(track, 12, 12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#ffffff'))
        painter.drawEllipse(QPointF(track.right() - 12 if self.isChecked() else track.left() + 12,
                                    track.center().y()), 9, 9)


class Curve(QWidget):
    """How far the game sees the stick move, for every position of the real one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(236)
        self.settings: dict = {}
        self.position = 0.0

    def output(self, value: float) -> float:
        """The same steps as InputProcessor, without inversion and smoothing."""
        value = apply_deadzone(value, self.settings.get('deadzone', 0.0))
        return apply_rate(apply_expo(value, self.settings.get('expo', 0.0)),
                          self.settings.get('rate', 1.0))

    def set_settings(self, settings: dict):
        self.settings = dict(settings)
        self.update()

    def set_position(self, value: float):
        if value != self.position:
            self.position = value
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(7, 7, self.width() - 14, self.height() - 36)

        def at(x: float, y: float) -> QPointF:
            return QPointF(area.left() + x * area.width(), area.bottom() - y * area.height())

        painter.setPen(QPen(QColor(palette.line), 1))
        for i in range(5):
            painter.drawLine(at(i / 4, 0), at(i / 4, 1))
            painter.drawLine(at(0, i / 4), at(1, i / 4))
        painter.setPen(QPen(QColor(palette.soft), 1, Qt.PenStyle.DashLine))
        painter.drawLine(at(0, 0), at(1, 1))
        painter.setPen(QPen(QColor(palette.accent), 3.5, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline([at(i / 80, self.output(i / 80)) for i in range(81)])
        # Both halves of the travel are alike, so one quadrant shows them
        x = abs(self.position)
        y = self.output(x)
        painter.setPen(QPen(QColor(palette.ink), 1, Qt.PenStyle.DotLine))
        painter.drawLine(at(x, 0), at(x, y))
        painter.drawLine(at(0, y), at(x, y))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.ink))
        painter.drawEllipse(at(x, y), 6, 6)
        below = QRectF(area.left(), area.bottom() + 6, area.width(), 22)
        painter.setPen(QColor(palette.soft))
        painter.drawText(below, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Stick")
        painter.setPen(QColor(palette.ink))
        painter.drawText(below, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                         f"{x:.0%} gives {y:.0%}")


def field(name: str, widget: QWidget, stacked: bool = False) -> QWidget:
    """A name and the thing to set, side by side or, for long texts, stacked."""
    box = QWidget()
    layout = QVBoxLayout(box) if stacked else QHBoxLayout(box)
    layout.setContentsMargins(0, 3, 0, 6 if stacked else 3)
    layout.setSpacing(3 if stacked else 8)
    layout.addWidget(label(name), stretch=5)
    layout.addWidget(widget, stretch=6)
    widget.setAccessibleName(name)
    widget.setMinimumWidth(120)
    return box
