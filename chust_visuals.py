"""Native board and dashboard theme for Chust Control."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

NEUTRAL = "#adb5b0"
ACCENT = "#f1f3ef"
LIVE = "#b4dfa2"

STYLE = """
QMainWindow, QWidget#controlBody { background: #121514; }
QWidget { color: #f1f3ef; }
QLabel { background: transparent; }
QLabel#muted, QLabel#eyebrow { color: #adb5b0; }
QFrame#panel { background: #1b1f1e; border-radius: 12px; }
QFrame#line { background: #303533; }
QPushButton, QComboBox {
    background: #252b29; border: 1px solid #38403c; border-radius: 8px;
    padding: 8px 12px; font-weight: 500;
}
QPushButton:hover, QComboBox:hover { background: #303834; border-color: #57615a; }
QPushButton:pressed { background: #171b19; }
QPushButton:disabled, QComboBox:disabled { color: #929992; background: #1c201e; border-color: #2c322f; }
QPushButton#start:enabled { background: #b4dfa2; color: #122012; border-color: #b4dfa2; font-weight: 600; }
QPushButton#start:hover:enabled { background: #c7edb7; }
QPushButton#stop:enabled { background: #f3c1b6; color: #341b16; }
QPushButton#quiet { background: transparent; border-color: transparent; padding: 4px 8px; color: #c0c8c2; }
QPushButton#quiet:hover { background: #303834; color: white; }
QPushButton:focus, QComboBox:focus, QPushButton#quiet:focus { border-color: #b4dfa2; }
QComboBox QAbstractItemView { background: #252b29; color: #f1f3ef; padding: 4px;
    selection-background-color: #40533e; selection-color: white; }
QTreeWidget { background: transparent; border: none; outline: none; }
QHeaderView, QHeaderView::section { background: #1b1f1e; color: #adb5b0; border: none; }
QHeaderView::section { padding: 8px 4px; border-bottom: 1px solid #363c38; }
QTreeWidget::item { height: 44px; padding: 0 4px; border-bottom: 1px solid #292f2c; }
QTreeWidget::item:hover { background: #242b27; }
QTreeWidget::item:selected { background: #334538; color: #effbe8; }
QTreeWidget:focus { border-bottom: 1px solid #b4dfa2; }
QPlainTextEdit { background: transparent; color: #c3ccc6; border: none; selection-background-color: #40533e; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #49534d; border-radius: 4px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""

OPENING = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"


# Each silhouette uses a 48-unit square. Shared bases keep the set aligned.
BASE = '<path d="M11 37H37L40 42H8Z"/><path d="M13 33H35L37 37H11Z"/>'
PIECES = {
    "p": ('<path d="M13 38Q13 33 18 31L20 25Q15 23 16 20L19 19A7.4 7.4 0 1 1 29 19L32 20Q33 23 28 25L30 31Q35 33 35 38L38 42H10Z"/>',
          "M18 22H30M13 38H35"),
    "r": ('<path d="M10 7H16V12H21V7H27V12H32V7H38V18L33 22L34 33H14L15 22L10 18Z"/>' + BASE,
          "M11 18H37M15 22H33M14 32H34"),
    "b": ('<circle cx="24" cy="6" r="3"/><path d="M24 9Q5 23 19 28L15 33H33L29 28Q43 23 24 9Z"/>' + BASE,
          "M29 14L23 21M18 27H30M19 30H29"),
    "n": ('<path d="M13 34Q12 29 21 22L15 23L11 27L6 24L8 18L16 10L16 4L22 8L27 5L28 10Q39 15 37 34Z"/>' + BASE,
          "M25 12Q34 18 32 32M14 18L17 16M10 22L10.3 22"),
    "q": ('<path d="M14 33L7 13L17 23L15 10L22 21L24 7L26 21L33 10L31 23L41 13L34 33Z"/>' +
          ''.join(f'<circle cx="{x}" cy="{y}" r="2.5"/>' for x, y in ((7,13),(15,10),(24,7),(33,10),(41,13))) + BASE,
          "M14 28Q24 25 34 28M15 31Q24 29 33 31"),
    "k": ('<path d="M24 3V12M20 6H28" stroke-width="3"/><path d="M24 11Q17 13 20 20C8 10 2 22 14 32L14 34H34L34 32C46 22 40 10 28 20Q31 13 24 11Z"/>' + BASE,
          "M20 20L24 27L28 20M13 30Q24 26 35 30"),
}


def piece_renderer(piece):
    shape, lines = PIECES[piece.lower()]
    fill, detail = ("#fffcf1", "#202824") if piece.isupper() else ("#202825", "#b1bdb5")
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">
        <g stroke="#131b18" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" fill="{fill}">
        {shape}<path d="{lines}" stroke="{detail}" stroke-width="1.65" fill="none"/></g></svg>"""
    return QSvgRenderer(svg.encode())


class PositionBoard(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(288, 288)
        self.pieces = {piece: piece_renderer(piece) for piece in "kqrbnpKQRBNP"}
        self.flipped = False
        self.set_position(OPENING)

    def set_position(self, placement, move=""):
        ranks = []
        for rank in placement.split("/"):
            cells = "".join(" " * int(c) if c in "12345678" else c for c in rank)
            if len(cells) != 8 or any(c not in " kqrbnpKQRBNP" for c in cells):
                return
            ranks.append(cells)
        if len(ranks) != 8:
            return
        self.ranks = ranks
        self.highlights = {move[:2], move[2:4]}
        self.setAccessibleName("Chess position " + placement)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = min(self.width(), self.height()) - 20
        unit = size / 8
        painter.translate((self.width() - size) / 2 + 8, (self.height() - size) / 2 - 8)
        label = QFont("Inter", 8, QFont.Weight.Medium)
        label.setPixelSize(11)
        painter.setFont(label)
        painter.setPen(QColor(NEUTRAL))
        for index in range(8):
            axis = 7 - index if self.flipped else index
            painter.drawText(QRectF(-20, index * unit, 18, unit), Qt.AlignmentFlag.AlignCenter, str(8 - axis))
            painter.drawText(QRectF(index * unit, size, unit, 20), Qt.AlignmentFlag.AlignCenter, "abcdefgh"[axis])
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, size, size), 8, 8)
        painter.setClipPath(clip)
        light, dark = QColor("#e8e7d4"), QColor("#769783")
        painter.fillRect(QRectF(0, 0, size, size), light)
        for i in range(64):
            row, col = divmod(i, 8)
            r, c = divmod(63 - i if self.flipped else i, 8)
            square = "abcdefgh"[c] + str(8 - r)
            rect = QRectF(col * unit, row * unit, unit, unit)
            shaded = (row + col) % 2
            if square in self.highlights:
                painter.fillRect(rect, QColor("#b2ca6e" if shaded else "#e6ee97"))
            elif shaded:
                painter.fillRect(rect, dark)
            piece = self.ranks[r][c]
            if piece != " ":
                inset = unit * .035
                self.pieces[piece].render(painter, rect.adjusted(inset, inset, -inset, -inset))
        painter.end()
