"""
The live drawing of the controller: the app's main screen.

The drawing of the connected controller (see drawings.py) is scaled to the widget.
The sticks show what the hands do; the bars on the controller's screen show what
games receive after the curves and the mapping.
"""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from src import controllers
from src.gui import UI_FONT_FAMILIES
from src.gui.drawings import DRAWINGS, RC, WIDTH, Drawing, mirrored, svg_path
from src.gui.theme import LIGHT, SCREEN_ACCENT, SCREEN_DIM, SCREEN_SOFT, Palette

STICK_TRAVEL = 92       # of the stick's cap, on a stick of radius 172

CONTROL_NAMES = {
    'left_dial': "Left dial", 'video': "Video button", 'side_arrow': "Arrow button", 'left_stick': "Left stick",
    'right_dial': "Right dial", 'photo': "Photo button", 'side_round': "Round button",
    'right_stick': "Right stick", 'five_way': "5-way stick",
}
RIGHT_SIDE = {'right_dial', 'photo', 'side_round', 'right_stick', 'five_way'}
# What a control sends. A control none of whose sources arrive is only decoration.
CONTROL_SOURCES = {
    'left_dial': controllers.LEFT_DIAL, 'right_dial': controllers.RIGHT_DIAL, 'video': ('video',),
    'photo': ('photo',), 'side_arrow': ('side_arrow',), 'side_round': ('side_round',),
    'five_way': controllers.FIVE_WAY,
}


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
        self._theme: Palette = LIGHT
        self._drawing: Drawing = RC
        self._settings_mode = False
        self._controls = list(CONTROL_NAMES)    # those that can be clicked
        self._labels: dict[str, str] = {}
        self._selected = self._hovered = None
        self._live = False
        self._sample: dict = {}
        self._background: QPixmap | None = None

    # -- What to show --

    def set_palette(self, palette: Palette):
        self._theme = palette
        self._redraw()

    def set_controller(self, kind: str, sources: set[str]):
        """Draw this kind of controller; sources are the buttons and dials that arrive."""
        drawing = DRAWINGS[kind]
        self._controls = [control for control in CONTROL_NAMES if control in drawing.sticks or (
            control in (drawing.dials | drawing.buttons) and sources.intersection(CONTROL_SOURCES[control]))]
        if self._hovered not in self._controls:
            self._hover(None)
        if drawing is not self._drawing:
            self._drawing = drawing
            self._place_screen()
        self._redraw()

    def set_settings_mode(self, on: bool):
        self._settings_mode = on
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
        view = self._drawing.settings_view if self._settings_mode else self._drawing.home_view
        scale = min(self.width() / view.width(), self.height() / view.height())
        return scale, QPointF((self.width() - view.width() * scale) / 2 - view.x() * scale,
                              (self.height() - view.height() * scale) / 2 - view.y() * scale)

    def _to_widget(self, rect: QRectF) -> QRectF:
        scale, origin = self._scale_and_origin()
        return QRectF(rect.x() * scale + origin.x(), rect.y() * scale + origin.y(),
                      rect.width() * scale, rect.height() * scale)

    def control_rect(self, control: str) -> QRectF:
        """Where a control is, in widget coordinates."""
        return self._to_widget(self._drawing.shape(control).boundingRect())

    def _label_rect(self, control: str) -> QRectF:
        top = self._drawing.labels[control][0] - 40
        return QRectF(WIDTH - 130 if control in RIGHT_SIDE else -350, top, 480, 100)

    def _control_at(self, position: QPointF) -> str | None:
        scale, origin = self._scale_and_origin()
        point = (position - origin) / scale
        for control in self._controls:
            if self._drawing.shape(control).contains(point) or (
                    not self._settings_mode and self._label_rect(control).contains(point)):
                return control
        return None

    def resizeEvent(self, event):
        self._place_screen()
        self._background = None

    def _place_screen(self):
        rect = self._to_widget(self._drawing.screen)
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
        ratio = self.devicePixelRatioF()        # another one on another monitor
        if self._background is None or self._background.devicePixelRatio() != ratio:
            self._background = QPixmap((self.size().toSizeF() * ratio).toSize())
            self._background.setDevicePixelRatio(ratio)
            self._background.fill(QColor(self._theme.bg))
            painter = QPainter(self._background)
            self._prepare(painter)
            painter.setPen(Qt.PenStyle.NoPen)
            self._drawing.paint_body(painter, self._drawing.palette(self._theme))
            painter.end()
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._background)
        self._prepare(painter)
        if not self.screen.rows:
            painter.fillPath(self._drawing.stripes, QColor('#ffffff'))
        for control, path in self._drawing.buttons.items():
            pressed = any(self._sample.get(source) for source in CONTROL_SOURCES[control])
            if pressed or control in (self._selected, self._hovered):
                painter.fillPath(path, self._highlight(control, pressed))
        self._drawing.paint_front(painter, self._drawing.palette(self._theme))
        for control in self._drawing.dials:
            self._paint_dial(painter, control,
                             self._sample.get('camera' if control == 'left_dial' else 'scroll', 0.0))
        position = self._sample.get('stick_input', {})
        self._paint_stick(painter, 'left_stick', position.get('left_h', 0), position.get('left_v', 0))
        self._paint_stick(painter, 'right_stick', position.get('right_h', 0), position.get('right_v', 0))
        if not self._settings_mode:
            self._paint_labels(painter)

    def _prepare(self, painter: QPainter):
        scale, origin = self._scale_and_origin()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(origin)
        painter.scale(scale, scale)

    def _highlight(self, control: str, active) -> QColor:
        colour = QColor(self._theme.accent)
        if not active and control != self._selected:
            colour.setAlpha(110)
        return colour

    def _paint_dial(self, painter: QPainter, control: str, value: float):
        accent, corner = QColor(self._theme.accent), self._drawing.dials[control]
        x, y = corner.x(), corner.y()
        if control in (self._selected, self._hovered):
            painter.setPen(QPen(self._highlight(control, False), 12))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(svg_path(f"M{x - 8} {y + 60}V{y + 12}Q{x - 8} {y - 8} {x + 12} {y - 8}H{x + 119}"
                                      f"Q{x + 139} {y - 8} {x + 139} {y + 12}V{y + 60}"))
        painter.setPen(Qt.PenStyle.NoPen)
        lit = round(value * 4)
        for i in range(8):
            on = 4 <= i < 4 + lit or 4 + lit <= i < 4
            painter.setBrush(accent if on else QColor('#7b7f7f'))
            painter.drawRoundedRect(QRectF(x + 8 + i * 15, y + 12, 8, 44), 3, 3)

    def _paint_stick(self, painter: QPainter, control: str, x: float, y: float):
        """Drawn around the origin with a radius of 172, then moved and scaled."""
        p, centre = self._drawing.palette(self._theme), QPointF(0, 0)
        moved = self._live and (abs(x) > 0.02 or abs(y) > 0.02)
        cap = QPointF(x * STICK_TRAVEL, -y * STICK_TRAVEL)
        painter.save()
        painter.translate(self._drawing.sticks[control])
        painter.scale(self._drawing.stick_radius / 172, self._drawing.stick_radius / 172)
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
        painter.restore()

    def _paint_labels(self, painter: QPainter):
        p, scale = self._theme, self._scale_and_origin()[0]
        name_font, role_font = _font(max(37, 13 / scale)), _font(max(32, 12 / scale))
        for control in self._controls:
            name, right = CONTROL_NAMES[control], control in RIGHT_SIDE
            baseline, line = self._drawing.labels[control]
            painter.setFont(name_font)
            width = painter.fontMetrics().horizontalAdvance(name)
            path = svg_path(f"M{-330 + width + 24} {line}")
            painter.setPen(QPen(QColor(p.accent if control == self._hovered else p.soft), 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = mirrored(path) if right else path
            painter.drawPath(path)
            if self._drawing.dark and control != self._hovered:    # the body can be as dark as the line
                painter.save()
                painter.setClipPath(self._drawing.body)
                painter.setPen(QPen(QColor(self._drawing.palette(p).ring), 2.5))
                painter.drawPath(path)
                painter.restore()
            align = (Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
            x = WIDTH + 330 - 700 if right else -330
            painter.setPen(QColor(p.accent if control == self._hovered else p.ink))
            painter.drawText(QRectF(x, baseline - 40, 700, 52), align | Qt.AlignmentFlag.AlignVCenter, name)
            painter.setFont(role_font)
            painter.setPen(QColor(p.soft))
            painter.drawText(QRectF(x, baseline + 8, 700, 46), align | Qt.AlignmentFlag.AlignVCenter,
                             self._labels.get(control, ""))
