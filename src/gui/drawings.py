"""
How each controller looks: where its screen, sticks and buttons are, and its body.

All drawings share one coordinate system, 1924 wide and the same on both sides
of x = 962, so most shapes exist once and are mirrored.
"""
import dataclasses
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform

from src.gui.theme import Palette

WIDTH = 1924
BLACK, GREY, ORANGE = '#0d0e0e', '#2b2d2d', '#e8500a'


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
    return QTransform(-1, 0, 0, 1, WIDTH, 0).map(path)


def both(path: QPainterPath) -> tuple[QPainterPath, QPainterPath]:
    return path, mirrored(path)


def circle(x: float, y: float, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(QPointF(x, y), radius, radius)
    return path


@dataclass(frozen=True)
class Drawing:
    home_view: QRectF                       # what is visible, with room for the labels
    settings_view: QRectF                   # the same without labels
    screen: QRectF
    sticks: dict[str, QPointF]
    stick_radius: float
    dials: dict[str, QPointF]               # top left corner of each dial
    buttons: dict[str, QPainterPath]        # the other controls that can be clicked
    # Baseline of the label, then the line from it to the control. The right side
    # is given as if it were on the left.
    labels: dict[str, tuple[float, str]]
    body: QPainterPath
    paint_body: Callable[[QPainter, Palette], None]
    paint_front: Callable[[QPainter, Palette], None] = lambda painter, palette: None
    stripes: QPainterPath = field(default_factory=QPainterPath)
    light: dict[str, str] = field(default_factory=dict)     # colours that differ from the theme
    dark: dict[str, str] = field(default_factory=dict)

    def palette(self, palette: Palette) -> Palette:
        return dataclasses.replace(palette, **(self.dark if palette.dark else self.light))

    def shape(self, control: str) -> QPainterPath:
        """Where a control can be clicked."""
        if control in self.sticks:
            centre = self.sticks[control]
            return circle(centre.x(), centre.y(), self.stick_radius)
        if control in self.dials:
            corner = self.dials[control]
            path = QPainterPath()
            path.addRect(QRectF(corner.x() - 12, corner.y() - 26, 155, 90))
            return path
        return self.buttons[control]


# -- Parts that several controllers have --

def _fill(painter: QPainter, colour: str, *paths: QPainterPath):
    for path in paths:
        painter.fillPath(path, QColor(colour))


def _rounded(painter: QPainter, colour: str, rect: QRectF, radius: float):
    painter.setBrush(QColor(colour))
    painter.drawRoundedRect(rect, radius, radius)


def _dials(painter: QPainter, p: Palette, drawing: Drawing):
    for corner in drawing.dials.values():
        _rounded(painter, p.pad, QRectF(corner.x(), corner.y(), 131, 90), 20)


def _screen(painter: QPainter, p: Palette, rect: QRectF):
    _rounded(painter, p.ring, rect.adjusted(-10, -9, 10, 9), 36)
    _rounded(painter, '#070707', rect, 28)


def _lights(painter: QPainter, y: float, on: str = '#ffffff'):
    for i, x in enumerate((902, 942, 982, 1022)):
        _fill(painter, on if i < 3 else GREY, circle(x, y, 9))


def _mode_switch(painter: QPainter, y: float):
    _rounded(painter, BLACK, QRectF(867, y - 35, 190, 70), 35)
    painter.fillRect(QRectF(943, y - 23, 38, 15), QColor(ORANGE))


def _ringed(painter: QPainter, p: Palette, x: float, y: float, radius: float):
    _fill(painter, p.ring, circle(x, y, radius + 6))
    _fill(painter, BLACK, circle(x, y, radius))


# -- DJI RC and RC 2 --

RC_SCREEN = QRectF(280, 863, 1364, 694)
RC_STICKS = {'left_stick': QPointF(461, 659), 'right_stick': QPointF(1463, 659)}
RC_LABELS = {'left_dial': (318, "306H560"), 'video': (452, "440H60L205 425"), 'left_stick': (671, "659H289"),
             'right_dial': (318, "306H560"), 'photo': (452, "440H60L205 425"), 'right_stick': (671, "659H289")}
_BODY = svg_path("M475 342L503 352 565 369H1359L1421 352 1449 342Q1564 350 1684 398L1719 420 1764 487 "
                 "1767 545 1807 1290Q1799 1410 1719 1505 1659 1580 1609 1590H315Q265 1580 205 1505 125 1410 "
                 "117 1290L157 545 160 487 205 420 240 398Q360 350 475 342Z")
_BODY_TOP = svg_path("M160 487L205 420 240 398Q360 350 475 342L503 352 565 369H1359L1421 352 1449 342"
                     "Q1564 350 1684 398L1719 420 1764 487 1724 507Q1580 458 1419 419H505Q340 458 200 507Z")
_GRIP = svg_path("M157 545L176 597 146 1355Q140 1380 128 1365 118 1320 117 1288Z")
_SHOULDER = svg_path("M235 398Q350 350 473 341L503 358Q508 372 500 378 487 388 473 390L222 445"
                     "Q208 445 205 438Z")
_SHOULDERS = dict(zip(('video', 'photo'), both(_SHOULDER)))
_STRIPES = svg_path("M280 966L420 863H486L280 1012ZM280 1034L518 863H528L280 1042Z"
                    "M1512 1557L1644 1482V1496L1536 1557ZM1548 1557L1644 1502V1511L1564 1557Z")


def _paint_rc(painter: QPainter, p: Palette, grips: bool = True):
    _dials(painter, p, RC)
    _fill(painter, p.body, _BODY)
    _fill(painter, p.body_top, _BODY_TOP)
    _fill(painter, p.pad, *_SHOULDERS.values(), *(both(_GRIP) if grips else ()))
    _rounded(painter, GREY, QRectF(832, 528, 39, 19), 8)
    _lights(painter, 538)
    _fill(painter, BLACK, *both(circle(757, 743, 51)))
    _mode_switch(painter, 743)
    _screen(painter, p, RC_SCREEN)


def _paint_rc2(painter: QPainter, p: Palette):
    # The two outer antennas, folded onto the back
    _rounded(painter, p.pad, QRectF(716, 268, 492, 74), 24)
    painter.fillRect(QRectF(957, 276, 10, 60), QColor(p.ring))
    for x in (740, 1112):
        _rounded(painter, p.pad, QRectF(x, 325, 72, 60), 10)
    _paint_rc(painter, p, grips=False)


RC = Drawing(
    home_view=QRectF(-370, 236, 2664, 1400), settings_view=QRectF(60, 230, 1804, 1430),
    screen=RC_SCREEN, sticks=RC_STICKS, stick_radius=172,
    dials={'left_dial': QPointF(560, 306), 'right_dial': QPointF(1233, 306)},
    buttons=_SHOULDERS, labels=RC_LABELS, body=_BODY, paint_body=_paint_rc, stripes=_STRIPES)

RC2 = dataclasses.replace(
    RC, paint_body=_paint_rc2, stripes=QPainterPath(),
    light={'body': '#a2a5a5', 'body_top': '#b1b4b4', 'ring': '#c3c6c5'})


# -- DJI RC Pro --

_PRO_BODY = svg_path("M352 345H1572L1746 418Q1760 424 1764 450L1800 1270Q1800 1310 1784 1345L1690 1560"
                     "Q1676 1590 1640 1590H284Q248 1590 234 1560L140 1345Q124 1310 124 1270L160 450"
                     "Q164 424 178 418Z")
_PRO_TOP = svg_path("M352 345H1572L1746 418Q1600 402 1460 402H464Q324 402 178 418Z")
_PRO_SHOULDERS = dict(zip(('video', 'photo'), both(svg_path(
    "M200 408L350 345H508Q520 372 500 382L236 424Q206 428 200 408Z"))))
_ANTENNA = svg_path("M764 120H850Q858 120 858 128V318H872V350H742V318H756V128Q756 120 764 120Z")


def _paint_pro(painter: QPainter, p: Palette):
    _fill(painter, p.pad, *both(_ANTENNA))
    painter.fillRect(QRectF(756, 268, 102, 8), QColor(p.ring))
    painter.fillRect(QRectF(WIDTH - 858, 268, 102, 8), QColor(p.ring))
    _dials(painter, p, RC_PRO)
    _fill(painter, p.body, _PRO_BODY)
    _fill(painter, p.body_top, _PRO_TOP)
    _fill(painter, p.pad, *_PRO_SHOULDERS.values())
    _lights(painter, 374, '#3ddc84')
    for x, y in ((790, 585), (740, 735), (WIDTH - 790, 585)):
        _ringed(painter, p, x, y, 40)
    _mode_switch(painter, 735)
    _screen(painter, p, RC_SCREEN)


def _paint_pro_front(painter: QPainter, p: Palette):
    """The 5-way stick and the side buttons, whose pressed colour lies below their signs."""
    for path in RC_PRO.buttons.values():
        painter.setPen(QPen(QColor(p.ring), 6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if path not in _PRO_SHOULDERS.values():
            painter.drawPath(path)
    painter.setPen(QPen(QColor('#8d9192'), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for sign in ("M1184 712V704M1184 758V766M1161 735H1153M1207 735H1215",
                 "M222 512L212 522 222 532M213 522H234"):
        painter.drawPath(svg_path(sign))
    painter.drawEllipse(QPointF(WIDTH - 224, 522), 8, 8)


RC_PRO = Drawing(
    home_view=QRectF(-370, 104, 2664, 1520), settings_view=QRectF(60, 100, 1804, 1540),
    screen=RC_SCREEN, sticks=RC_STICKS, stick_radius=172,
    dials={'left_dial': QPointF(556, 282), 'right_dial': QPointF(1237, 282)},
    buttons={**_PRO_SHOULDERS, 'side_arrow': circle(224, 522, 30), 'side_round': circle(WIDTH - 224, 522, 30),
             'five_way': circle(1184, 735, 52)},
    labels={'left_dial': (292, "280H552"), 'video': (420, "408H60L205 404"),
            'side_arrow': (548, "536H60L190 524"), 'left_stick': (682, "670H289"),
            'right_dial': (292, "280H552"), 'photo': (420, "408H60L205 404"),
            'side_round': (548, "536H60L190 524"), 'right_stick': (682, "670H289"),
            'five_way': (857, "843H690L716 784")},
    body=_PRO_BODY, paint_body=_paint_pro, paint_front=_paint_pro_front,
    light={'body': '#5b5e60', 'body_top': '#6a6d6f', 'ring': '#7d8183', 'pad': '#232525'},
    dark={'body': '#3b3e40', 'body_top': '#484c4e', 'ring': '#5f6466', 'pad': '#2a2d2e'})


# -- DJI RC Pro 2: the screen stands above the sticks --

_PRO2_SCREEN = QRectF(300, 246, 1324, 660)
_PRO2_BODY = svg_path("M300 990H1624Q1700 1000 1720 1080L1764 1440Q1766 1590 1650 1600H1560Q1520 1600 "
                      "1490 1570H434Q404 1600 364 1600H274Q158 1590 160 1440L204 1080Q224 1000 300 990Z")
_PRO2_TOP = svg_path("M300 990H1624Q1690 998 1714 1062Q1660 1030 1600 1030H324Q264 1030 210 1062"
                     "Q234 998 300 990Z")
_PRO2_SHOULDERS = dict(zip(('video', 'photo'), both(svg_path(
    "M286 1000Q306 948 370 944H486Q514 948 520 1000Z"))))


def _paint_pro2(painter: QPainter, p: Palette):
    _dials(painter, p, RC_PRO2)
    _fill(painter, p.pad, svg_path("M842 900H1082L1040 1000H884Z"), *_PRO2_SHOULDERS.values())
    _rounded(painter, p.pad, _PRO2_SCREEN.adjusted(-24, -22, 24, 22), 44)
    _rounded(painter, '#070707', _PRO2_SCREEN, 22)
    _fill(painter, p.body, _PRO2_BODY)
    _fill(painter, p.body_top, _PRO2_TOP)
    _ringed(painter, p, 742, 1290, 58)
    _fill(painter, GREY, circle(742, 1290, 34))
    for y in (1240, 1346):
        _ringed(painter, p, 1182, y, 32)
    _mode_switch(painter, 1360)
    _lights(painter, 1454)


RC_PRO2 = Drawing(
    home_view=QRectF(-370, 206, 2664, 1424), settings_view=QRectF(60, 200, 1804, 1430),
    screen=_PRO2_SCREEN, stick_radius=152,
    sticks={'left_stick': QPointF(448, 1212), 'right_stick': QPointF(1476, 1212)},
    dials={'left_dial': QPointF(580, 930), 'right_dial': QPointF(1213, 930)},
    buttons=_PRO2_SHOULDERS,
    labels={'left_dial': (900, "888H100L140 932H576"), 'video': (1040, "1028H120L282 978"),
            'left_stick': (1224, "1212H296"),
            'right_dial': (900, "888H100L140 932H576"), 'photo': (1040, "1028H120L282 978"),
            'right_stick': (1224, "1212H296")},
    body=_PRO2_BODY, paint_body=_paint_pro2, light=RC_PRO.light, dark=RC_PRO.dark)


# -- DJI RC-N1, N2 and N3: a phone stands in for the screen --

_N_SCREEN = QRectF(300, 262, 1324, 610)
_N_BODY = svg_path("M442 950H1482Q1532 962 1536 1010L1546 1440Q1540 1530 1480 1570L1400 1612"
                   "Q1380 1620 1350 1620H574Q544 1620 524 1612L444 1570Q384 1530 378 1440L388 1010"
                   "Q392 962 442 950Z")
_N_TOP = svg_path("M442 950H1482Q1520 960 1532 992Q1480 976 1420 976H504Q444 976 392 992Q404 960 442 950Z")


def _paint_n(painter: QPainter, p: Palette):
    _dials(painter, p, RC_N)
    _rounded(painter, p.pad, QRectF(782, 218, 360, 80), 20)             # the phone holder
    _fill(painter, p.pad, *both(svg_path("M780 860H880V960H760Z")))
    _rounded(painter, '#3a3d3e', _N_SCREEN.adjusted(-20, -18, 20, 18), 70)
    _rounded(painter, '#070707', _N_SCREEN.adjusted(-8, -6, 8, 6), 58)
    _fill(painter, p.body, _N_BODY)
    _fill(painter, p.body_top, _N_TOP)
    for x, y, radius in ((774, 1340, 44), (WIDTH - 774, 1340, 44), (434, 1022, 22), (WIDTH - 434, 1022, 22)):
        _ringed(painter, p, x, y, radius)
    _mode_switch(painter, 1340)
    _lights(painter, 1490)


RC_N = Drawing(
    home_view=QRectF(-370, 200, 2664, 1450), settings_view=QRectF(60, 190, 1804, 1470),
    screen=_N_SCREEN, stick_radius=138,
    sticks={'left_stick': QPointF(602, 1150), 'right_stick': QPointF(1322, 1150)},
    dials={'left_dial': QPointF(540, 893)}, buttons={},
    labels={'left_dial': (924, "912H536"), 'left_stick': (1162, "1150H464"),
            'right_stick': (1162, "1150H464")},
    body=_N_BODY, paint_body=_paint_n,
    light={'body': '#b3b6b8', 'body_top': '#c4c7c8', 'ring': '#d2d5d6'})


DRAWINGS = {'rc': RC, 'rc2': RC2, 'rc_pro': RC_PRO, 'rc_pro2': RC_PRO2, 'rc_n': RC_N, 'other': RC}
