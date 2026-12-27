"""
The live drawing of the controller: the app's main screen.

Everything is drawn in the coordinates of the app icon and scaled to the widget.
The sticks show what the hands do; the bars on the controller's screen show what
games receive after the curves and the mapping.
"""
import re

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from src.gui import UI_FONT_FAMILIES
from src.gui.theme import LIGHT, SCREEN_ACCENT, SCREEN_DIM, SCREEN_SOFT, Palette

HOME_VIEW = QRectF(-370, 236, 2664, 1400)       # with room for the labels
SETTINGS_VIEW = QRectF(60, 230, 1804, 1430)
SCREEN = QRectF(280, 863, 1364, 694)
STICKS = {'left_stick': QPointF(461, 659), 'right_stick': QPointF(1463, 659)}
DIALS = {'left_dial': 560, 'right_dial': 1233}
STICK_TRAVEL = 92

CONTROL_NAMES = {
    'left_dial': "Left dial", 'video': "Video button", 'left_stick': "Left stick",
    'right_dial': "Right dial", 'photo': "Photo button", 'right_stick': "Right stick",
}
# Baseline of the label and the line from it to the control; the right side is mirrored
_LABELS = {
    'left_dial': (318, "306H560"), 'video': (452, "440H60L205 425"),
    'left_stick': (671, "659H289"),
}
_MIRROR = {'right_dial': 'left_dial', 'photo': 'video', 'right_stick': 'left_stick'}
_MIRROR_WIDTH = 1924


def svg_path(text: str) -> QPainterPath:
    """Build a path from absolute SVG commands (M, L, H, V, Q, Z)."""
    path, command, numbers = QPainterPath(), '', []
    for token in re.findall(r'[MLHVQZ]|-?[\d.]+', text):
        if token.isalpha():
            command, numbers = token, []
            if command == 'Z':
                path.closeSubpath()
            continue
        numbers.append(float(token))
        if len(numbers) < {'H': 1, 'V': 1, 'Q': 4}.get(command, 2):
            continue
        here = path.currentPosition()
        if command == 'M':
            path.moveTo(*numbers)
            command = 'L'
        elif command == 'L':
            path.lineTo(*numbers)
        elif command == 'H':
            path.lineTo(numbers[0], here.y())
        elif command == 'V':
            path.lineTo(here.x(), numbers[0])
        else:
            path.quadTo(*numbers)
        numbers = []
    return path


def mirrored(path: QPainterPath) -> QPainterPath:
    return QTransform(-1, 0, 0, 1, _MIRROR_WIDTH, 0).map(path)


BODY = svg_path("M475 342L503 352 565 369H1359L1421 352 1449 342Q1564 350 1684 398L1719 420 1764 487 "
                "1767 545 1807 1290Q1799 1410 1719 1505 1659 1580 1609 1590H315Q265 1580 205 1505 125 1410 "
                "117 1290L157 545 160 487 205 420 240 398Q360 350 475 342Z")
BODY_TOP = svg_path("M160 487L205 420 240 398Q360 350 475 342L503 352 565 369H1359L1421 352 1449 342"
                    "Q1564 350 1684 398L1719 420 1764 487 1724 507Q1580 458 1419 419H505Q340 458 200 507Z")
GRIP = svg_path("M157 545L176 597 146 1355Q140 1380 128 1365 118 1320 117 1288Z")
SHOULDER = svg_path("M235 398Q350 350 473 341L503 358Q508 372 500 378 487 388 473 390L222 445"
                    "Q208 445 205 438Z")
SHOULDERS = {'video': SHOULDER, 'photo': mirrored(SHOULDER)}
STRIPES = svg_path("M280 966L420 863H486L280 1012ZM280 1034L518 863H528L280 1042Z"
                   "M1512 1557L1644 1482V1496L1536 1557ZM1548 1557L1644 1502V1511L1564 1557Z")


def _font(pixels: float, weight=QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setFamilies(UI_FONT_FAMILIES)
    font.setPixelSize(max(1, round(pixels)))
    font.setWeight(weight)
    return font


class AxisBars(QWidget):
    """The four stick axes as games receive them, from -1 to +1."""

    AXES = (('gamepad_left_x', "Left X"), ('gamepad_left_y', "Left Y"),
            ('gamepad_right_x', "Right X"), ('gamepad_right_y', "Right Y"))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = dict.fromkeys((key for key, _ in self.AXES), 0.0)
        self.setAccessibleName("Stick values sent to games")
        self.set_scale(1.0)

    def set_scale(self, scale: float):
        self._scale = scale
        self.setFixedHeight(round(64 * scale))

    def show_sample(self, data: dict):
        values = {key: data.get(key, 0) / 32767.0 for key in self.values}
        if values != self.values:
            self.values = values
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gap = 40 * self._scale
        width = (self.width() - 3 * gap) / 4
        painter.setFont(_font(max(11, 31 * self._scale)))
        for i, (key, name) in enumerate(self.AXES):
            value, x = self.values[key], i * (width + gap)
            text = QRectF(x, 0, width, self.height() - 14 * self._scale)
            painter.setPen(QColor(SCREEN_DIM))
            painter.drawText(text, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(text, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             f"{value:+.2f}".replace('-', '\u2212'))
            bar = max(3.0, 7 * self._scale)
            y, middle = self.height() - bar, x + width / 2
            painter.fillRect(QRectF(x, y, width, bar), QColor('#2f3232'))
            painter.fillRect(QRectF(middle, y, value * width / 2, bar).normalized(),
                             QColor(SCREEN_ACCENT))


class ProblemRow(QWidget):
    """One thing that is missing, with the button that helps."""

    def __init__(self, title: str, detail: str, action: str, on_click, parent=None):
        super().__init__(parent)
        self.texts = (title, detail, action)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.title, self.detail = QLabel(title), QLabel(detail)
        for label in (self.title, self.detail):
            label.setWordWrap(True)
            texts.addWidget(label)
        row.addLayout(texts, stretch=1)
        self.button = QPushButton(action)
        self.button.clicked.connect(on_click)
        row.addWidget(self.button)

    def set_scale(self, scale: float):
        self.title.setStyleSheet(f"color: #fff; font-size: {max(13, round(40 * scale))}px;")
        self.detail.setStyleSheet(f"color: {SCREEN_DIM}; font-size: {max(12, round(32 * scale))}px;")
        height = max(28, round(72 * scale))
        self.button.setStyleSheet(
            f"QPushButton {{ background: {SCREEN_ACCENT}; color: #160800; border: none; padding: 0 16px;"
            f" min-height: {height}px; border-radius: {height // 2}px;"
            f" font-size: {max(12, round(33 * scale))}px; }}"
            "QPushButton:hover, QPushButton:focus { background: #ff8b54; }")


class Screen(QWidget):
    """What the drawn controller shows on its screen."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scale, self._title_size = 0.4, 104
        self.title, self.subtitle, self.detail, self.pressed = (QLabel() for _ in range(4))
        self.bars = AxisBars()
        self.rows: list[ProblemRow] = []
        self._layout = QVBoxLayout(self)
        self._layout.setSpacing(0)
        self._layout.addStretch(1)
        for label in (self.title, self.subtitle, self.detail):
            label.setWordWrap(True)
            self._layout.addWidget(label)
        self._row_box = QVBoxLayout()
        self._layout.addLayout(self._row_box)
        self._layout.addStretch(1)
        self._layout.addWidget(self.pressed)
        self._layout.addWidget(self.bars)
        self.show_message("", "")

    def show_message(self, title: str, subtitle: str, detail: str = "",
                     bars: bool = False, problems: tuple = ()):
        """problems: (title, detail, button text, callback) for each missing thing."""
        if [problem[:3] for problem in problems] != [row.texts for row in self.rows]:
            for row in self.rows:
                row.hide()
                row.deleteLater()
            self.rows = [ProblemRow(*problem) for problem in problems]
            for row in self.rows:
                self._row_box.addWidget(row)
        align = Qt.AlignmentFlag.AlignLeft if problems else Qt.AlignmentFlag.AlignHCenter
        for label, text in ((self.title, title), (self.subtitle, subtitle), (self.detail, detail)):
            label.setText(text)
            label.setAlignment(align)
            label.setVisible(bool(text))
        self.pressed.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.pressed.setVisible(bars)
        self.bars.setVisible(bars)
        self._title_size = 66 if problems else 100 if len(title) < 22 else 78
        self.set_scale(self._scale)

    def set_scale(self, scale: float):
        self._scale = scale
        side = round(96 * scale)
        self._layout.setContentsMargins(side, round(50 * scale), side, round(66 * scale))
        self._row_box.setSpacing(round(34 * scale))
        self._row_box.setContentsMargins(0, round(46 * scale) if self.rows else 0, 0, 0)
        for label, size, colour, weight in (
                (self.title, self._title_size, '#ffffff', 300),
                (self.subtitle, 40, SCREEN_SOFT, 400), (self.detail, 33, SCREEN_DIM, 400),
                (self.pressed, 33, SCREEN_ACCENT, 400)):
            label.setStyleSheet(f"color: {colour}; font-weight: {weight};"
                                f" font-size: {max(12, round(size * scale))}px;")
        self.subtitle.setContentsMargins(0, round(8 * scale), 0, round(6 * scale))
        self.pressed.setMinimumHeight(round(54 * scale))
        self.bars.set_scale(scale)
        for row in self.rows:
            row.set_scale(scale)


class ControllerView(QWidget):
    """The controller, live. Emits the name of a control that is clicked."""

    control_clicked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(480, 340)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.screen = Screen(self)
        self._palette: Palette = LIGHT
        self._view = HOME_VIEW
        self._labels: dict[str, str] = {}
        self._selected = self._hovered = None
        self._live = False
        self._sample: dict = {}
        self._background: QPixmap | None = None

    # -- What to show --

    def set_palette(self, palette: Palette):
        self._palette = palette
        self._redraw()

    def set_settings_mode(self, on: bool):
        self._view = SETTINGS_VIEW if on else HOME_VIEW
        self._selected = None
        self._place_screen()
        self._redraw()

    def set_selected(self, control: str | None):
        self._selected = control
        self.update()

    def set_labels(self, labels: dict[str, str]):
        """What each control does in games, shown beside it."""
        self._labels = dict(labels)
        self.update()

    def set_live(self, live: bool):
        self._live = live
        if not live:
            self._sample = {}
            self.screen.bars.show_sample({})
        self.update()

    def show_sample(self, data: dict):
        self._sample = data
        self.screen.bars.show_sample(data)
        self.update()

    # -- Geometry --

    def _scale_and_origin(self) -> tuple[float, QPointF]:
        view = self._view
        scale = min(self.width() / view.width(), self.height() / view.height())
        return scale, QPointF((self.width() - view.width() * scale) / 2 - view.x() * scale,
                              (self.height() - view.height() * scale) / 2 - view.y() * scale)

    def _to_widget(self, rect: QRectF) -> QRectF:
        scale, origin = self._scale_and_origin()
        return QRectF(rect.x() * scale + origin.x(), rect.y() * scale + origin.y(),
                      rect.width() * scale, rect.height() * scale)

    def control_rect(self, control: str) -> QRectF:
        """Where a control is, in widget coordinates."""
        return self._to_widget(self._shape(control).boundingRect())

    @staticmethod
    def _shape(control: str) -> QPainterPath:
        path = QPainterPath()
        if control in STICKS:
            path.addEllipse(STICKS[control], 172, 172)
        elif control in DIALS:
            path.addRect(QRectF(DIALS[control] - 12, 280, 155, 90))
        else:
            return SHOULDERS[control]
        return path

    def _label_rect(self, control: str) -> QRectF:
        top = _LABELS[_MIRROR.get(control, control)][0] - 40
        return QRectF(1784 if control in _MIRROR else -350, top, 480, 100)

    def _control_at(self, position: QPointF) -> str | None:
        scale, origin = self._scale_and_origin()
        point = (position - origin) / scale
        for control in CONTROL_NAMES:
            if self._shape(control).contains(point) or (
                    self._view is HOME_VIEW and self._label_rect(control).contains(point)):
                return control
        return None

    def resizeEvent(self, event):
        self._place_screen()
        self._background = None

    def _place_screen(self):
        rect = self._to_widget(SCREEN)
        self.screen.setGeometry(rect.toAlignedRect())
        self.screen.set_scale(self._scale_and_origin()[0])

    # -- Mouse --

    def mouseMoveEvent(self, event):
        self._hover(self._control_at(event.position()))

    def leaveEvent(self, event):
        self._hover(None)

    def _hover(self, control: str | None):
        if control != self._hovered:
            self._hovered = control
            self.setCursor(Qt.CursorShape.PointingHandCursor if control else Qt.CursorShape.ArrowCursor)
            self.setToolTip(f"{CONTROL_NAMES[control]}: click to change" if control else "")
            self.update()

    def mouseReleaseEvent(self, event):
        control = self._control_at(event.position())
        if control and event.button() == Qt.MouseButton.LeftButton:
            self.control_clicked.emit(control)

    # -- Painting --

    def _redraw(self):
        self._background = None
        self.update()

    def paintEvent(self, event):
        if self._background is None:
            ratio = self.devicePixelRatioF()
            self._background = QPixmap((self.size().toSizeF() * ratio).toSize())
            self._background.setDevicePixelRatio(ratio)
            self._background.fill(QColor(self._palette.bg))
            painter = QPainter(self._background)
            self._prepare(painter)
            self._paint_body(painter)
            painter.end()
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._background)
        self._prepare(painter)
        if not self.screen.rows:
            painter.fillPath(STRIPES, QColor('#ffffff'))
        for control in SHOULDERS:
            if self._sample.get(control) or control in (self._selected, self._hovered):
                painter.fillPath(SHOULDERS[control], self._highlight(control, self._sample.get(control)))
        for control, axis in (('left_dial', 'camera'), ('right_dial', 'scroll')):
            self._paint_dial(painter, control, self._sample.get(axis, 0.0))
        position = self._sample.get('stick_input', {})
        self._paint_stick(painter, 'left_stick', position.get('left_h', 0), position.get('left_v', 0))
        self._paint_stick(painter, 'right_stick', position.get('right_h', 0), position.get('right_v', 0))
        if self._view is HOME_VIEW:
            self._paint_labels(painter)

    def _prepare(self, painter: QPainter):
        scale, origin = self._scale_and_origin()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(origin)
        painter.scale(scale, scale)

    def _highlight(self, control: str, active) -> QColor:
        colour = QColor(self._palette.accent)
        if not active and control != self._selected:
            colour.setAlpha(110)
        return colour

    def _paint_body(self, painter: QPainter):
        p, black = self._palette, QColor('#0d0e0e')
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.pad))
        for x in DIALS.values():
            painter.drawRoundedRect(QRectF(x, 306, 131, 90), 20, 20)
        painter.fillPath(BODY, QColor(p.body))
        painter.fillPath(BODY_TOP, QColor(p.body_top))
        for path in (GRIP, mirrored(GRIP), *SHOULDERS.values()):
            painter.fillPath(path, QColor(p.pad))
        painter.setBrush(QColor('#2b2d2d'))
        painter.drawRoundedRect(QRectF(852, 528, 39, 19), 8, 8)
        for i, x in enumerate((933, 975, 1018, 1060)):
            painter.setBrush(QColor('#ffffff' if i < 3 else '#2b2d2d'))
            painter.drawEllipse(QPointF(x, 538), 10, 10)
        painter.setBrush(black)
        painter.drawEllipse(QPointF(757, 743), 51, 51)
        painter.drawEllipse(QPointF(1165, 743), 51, 51)
        painter.drawRoundedRect(QRectF(867, 708, 190, 70), 35, 35)
        painter.fillRect(QRectF(943, 720, 38, 15), QColor('#e8500a'))
        painter.setBrush(QColor(p.ring))
        painter.drawRoundedRect(SCREEN.adjusted(-10, -9, 10, 9), 36, 36)
        painter.setBrush(QColor('#070707'))
        painter.drawRoundedRect(SCREEN, 28, 28)

    def _paint_dial(self, painter: QPainter, control: str, value: float):
        accent, x = QColor(self._palette.accent), DIALS[control]
        if control in (self._selected, self._hovered):
            painter.setPen(QPen(self._highlight(control, False), 12))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(svg_path(f"M{x - 8} 366V318Q{x - 8} 298 {x + 12} 298H{x + 119}"
                                      f"Q{x + 139} 298 {x + 139} 318V366"))
        painter.setPen(Qt.PenStyle.NoPen)
        lit = round(value * 4)
        for i in range(8):
            on = 4 <= i < 4 + lit or 4 + lit <= i < 4
            painter.setBrush(accent if on else QColor('#7b7f7f'))
            painter.drawRoundedRect(QRectF(x + 8 + i * 15, 318, 8, 44), 3, 3)

    def _paint_stick(self, painter: QPainter, control: str, x: float, y: float):
        p, centre = self._palette, STICKS[control]
        moved = self._live and (abs(x) > 0.02 or abs(y) > 0.02)
        cap = centre + QPointF(x * STICK_TRAVEL, -y * STICK_TRAVEL)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.ring))
        painter.drawEllipse(centre, 172, 172)
        if control in (self._selected, self._hovered):
            painter.setPen(QPen(self._highlight(control, False), 16))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(centre, 180, 180)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#050505'))
        painter.drawEllipse(centre, 148, 148)
        painter.setPen(QPen(QColor('#3f4344'), 3))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(centre, STICK_TRAVEL, STICK_TRAVEL)
        painter.drawLine(centre - QPointF(130, 0), centre + QPointF(130, 0))
        painter.drawLine(centre - QPointF(0, 130), centre + QPointF(0, 130))
        if moved:
            painter.setPen(QPen(QColor(p.accent), 16, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(centre, cap)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#777a7a'))
        painter.drawEllipse(cap, 50, 50)
        painter.setBrush(QColor(p.accent) if moved else QColor('#929595'))
        painter.drawEllipse(cap, 30, 30)

    def _paint_labels(self, painter: QPainter):
        p, scale = self._palette, self._scale_and_origin()[0]
        name_font, role_font = _font(max(37, 13 / scale)), _font(max(32, 12 / scale))
        for control, name in CONTROL_NAMES.items():
            right = control in _MIRROR
            baseline, line = _LABELS[_MIRROR.get(control, control)]
            painter.setFont(name_font)
            width = painter.fontMetrics().horizontalAdvance(name)
            path = svg_path(f"M{-330 + width + 24} {line}")
            painter.setPen(QPen(QColor(p.accent if control == self._hovered else p.soft), 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(mirrored(path) if right else path)
            align = (Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
            x = _MIRROR_WIDTH + 330 - 700 if right else -330
            painter.setPen(QColor(p.accent if control == self._hovered else p.ink))
            painter.drawText(QRectF(x, baseline - 40, 700, 52), align | Qt.AlignmentFlag.AlignVCenter, name)
            painter.setFont(role_font)
            painter.setPen(QColor(p.soft))
            painter.drawText(QRectF(x, baseline + 8, 700, 46), align | Qt.AlignmentFlag.AlignVCenter,
                             self._labels.get(control, ""))
