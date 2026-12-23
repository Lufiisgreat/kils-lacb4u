"""Native board and dashboard theme for Kil’s LACB4U."""

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QComboBox, QSlider, QStyle, QStyledItemDelegate, QWidget

NEUTRAL = "#a6a8ae"
ACCENT = "#f7f7f8"
LIVE = "#d7e5db"

STYLE = """
QMainWindow, QWidget#controlBody { background: #121214; }
QWidget { color: #f7f7f8; }
QLabel { background: transparent; }
QLabel#muted, QLabel#eyebrow { color: #a6a8ae; }
QLabel#panelTitle { font-size: 16px; font-weight: 600; }
QLabel#sessionStatus {
    background: #1b2721; border: 1px solid #32423a; border-radius: 14px;
    padding: 6px 12px; font-weight: 600;
}
QFrame#sessionRail { background: #18181b; border-right: 1px solid #2d2d32; }
QFrame#reviewTransport {
    background: #18181b; border: 1px solid #2d2d32; border-radius: 12px;
}
QPushButton#stepButton { padding: 4px; font-size: 17px; }
QFrame#panel, QFrame#boardPanel {
    background: #18181b; border: 1px solid #2d2d32; border-radius: 12px;
}
QFrame#boardPanel { background: #18181b; border-color: #2e2e34; }
QFrame#moveSpotlight { background: #202023; border: 1px solid #36363c; border-radius: 10px; }
QLabel#gradeLabel { color: #efeff1; font-weight: 600; }
QWidget#modeSwitch { background: #111113; border: 1px solid #313137; border-radius: 9px; }
QPushButton#modeOption { background: transparent; border: 1px solid transparent; padding: 6px 8px; }
QPushButton#modeOption:checked { background: #303035; border-color: #45454c; color: #ffffff; }
QPushButton#modeOption:hover:!checked { background: #27272b; }
QPushButton#modeOption:focus { border-color: #f4f4f5; }
QPushButton, QComboBox {
    background: #252528; border: 1px solid #39393e; border-radius: 10px;
    padding: 8px 12px; font-weight: 500;
}
QComboBox { padding-right: 14px; }
QPushButton:hover, QComboBox:hover { background: #313136; border-color: #606067; }
QPushButton:pressed { background: #1b1b1f; }
QPushButton:disabled, QComboBox:disabled { color: #939399; background: #202024; border-color: #333338; }
QPushButton#start:enabled { border-radius: 21px; background: #f4f4f5; color: #131315; border-color: #ffffff; font-weight: 700; }
QPushButton#start:hover:enabled { background: #dedee3; }
QPushButton#stop:enabled { background: #312124; color: #ffd9d2; border-color: #95625b; font-weight: 600; }
QPushButton#stop:hover:enabled { background: #613a37; }
QPushButton#quiet { background: transparent; border-color: transparent; padding: 4px 8px; color: #c8c8cf; }
QPushButton#quiet:hover { background: #313136; color: white; }
QPushButton:focus, QComboBox:focus, QPushButton#quiet:focus { border-color: #f4f4f5; }
QComboBox QAbstractItemView { background: #252528; color: #f7f7f8; padding: 4px;
    selection-background-color: #393940; selection-color: white; }
QCheckBox { spacing: 8px; }
QCheckBox:disabled { color: #939399; }
QTabWidget::pane { border: none; border-top: 1px solid #2e2e33; }
QTabBar::tab {
    background: transparent; color: #a6a8ae; padding: 9px 15px;
    border: none; border-bottom: 2px solid transparent; font-weight: 600;
}
QTabBar::tab:selected { color: #f7f7f8; border-bottom-color: #f4f4f5; }
QTabBar::tab:!selected:hover { color: #f7f7f8; background: #252528; }
QTreeWidget { background: transparent; border: none; outline: none; }
QHeaderView, QHeaderView::section { background: #18181b; color: #a6a8ae; border: none; }
QHeaderView::section { padding: 9px 6px; border-bottom: 1px solid #303035; font-weight: 500; }
QTreeWidget:focus { border-bottom: 1px solid #f4f4f5; }
QPlainTextEdit {
    background: #151518; color: #c8c9ce; border: 1px solid #303037;
    border-radius: 8px; padding: 10px; selection-background-color: #393940;
}
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #494950; border-radius: 4px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""

class BoardStage(QWidget):
    """Give the board a quiet grid that follows the size of the workspace."""

    def paintEvent(self, _event):
        painter = QPainter(self)
        surface = QLinearGradient(0, 0, self.width(), self.height())
        surface.setColorAt(0, QColor("#202024"))
        surface.setColorAt(1, QColor("#111113"))
        painter.fillRect(self.rect(), surface)
        painter.setPen(QColor("#1d1d21"))
        step = 25
        for x in range(self.width() // 2 % step, self.width(), step):
            painter.drawLine(x, 0, x, self.height())
        for y in range(self.height() // 2 % step, self.height(), step):
            painter.drawLine(0, y, self.width(), y)
        painter.end()


class MoveTimeline(QSlider):
    """One mark per played move, with standard slider keyboard controls."""

    RATING_COLORS = {
        "Brilliant": "#6cddd0", "Great": "#80b9e4", "Best": "#b5d99c",
        "Excellent": "#9abc93", "Good": "#789881", "Forced": "#a6a8ae",
        "Inaccuracy": "#e1bd73", "Mistake": "#e29e70", "Blunder": "#e28587",
        "Missed Win": "#d79583", "Missed Mate": "#d79583",
    }

    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.setFixedHeight(28)
        self.setAccessibleName("Move rating timeline")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click or use arrow keys to inspect a move")
        self.entries = ()

    def set_history(self, entries, index):
        self.entries = entries
        with QSignalBlocker(self):
            self.setRange(0, max(0, len(entries) - 1))
            self.setValue(index)
        self.setEnabled(bool(entries))
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        if not self.entries:
            painter.fillRect(QRectF(1, 10, self.width() - 2, 8), QColor("#252529"))
            painter.end()
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        step = (self.width() - 2) / len(self.entries)
        gap = min(3, step * 0.16)
        for index, (rating, has_position) in enumerate(self.entries):
            x = 1 + index * step
            painter.setBrush(QColor(self.RATING_COLORS.get(rating, "#5d6067")))
            painter.setOpacity(0.85 if has_position else 0.37)
            painter.drawRoundedRect(QRectF(x, 10, max(0.1, step - gap), 8), 3, 3)

        x = 1 + (self.value() + 0.5) * step - gap / 2
        painter.setOpacity(1)
        painter.setPen(QPen(QColor("#f7f7f8"), 1.4))
        painter.drawLine(QPointF(x, 4), QPointF(x, 24))
        if self.hasFocus():
            painter.setPen(QPen(QColor("#a6a8ae"), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            self.seek(event.position().x())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.seek(event.position().x())

    def seek(self, x):
        self.setValue(int(x * len(self.entries) / max(1, self.width())))


class PresetPicker(QComboBox):
    """A native combo box with a face that matches the rest of the session rail."""

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        enabled = self.isEnabled()
        border = "#f4f4f5" if self.hasFocus() and enabled else "#3a3a40"
        painter.setPen(QColor(border))
        painter.setBrush(QColor("#2d2d32" if self.underMouse() and enabled else "#222226"))
        painter.drawRoundedRect(rect, 7, 7)
        painter.setPen(QColor(ACCENT if enabled else NEUTRAL))
        painter.drawText(rect.adjusted(11, 0, -25, 0), Qt.AlignmentFlag.AlignVCenter, self.currentText())
        x, y = rect.right() - 15, rect.center().y()
        pen = QPen(QColor(NEUTRAL), 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(x - 3.5, y - 1.5), QPointF(x, y + 2))
        painter.drawLine(QPointF(x, y + 2), QPointF(x + 3.5, y - 1.5))
        painter.end()


class MoveRowDelegate(QStyledItemDelegate):
    """Render move history as a ledger while retaining native row selection."""

    def sizeHint(self, option, index):
        return QSize(super().sizeHint(option, index).width(), 43)

    def paint(self, painter, option, index):
        painter.save()
        painter.setClipRect(option.rect)
        bounds = QRectF(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected or hovered:
            painter.fillRect(bounds, QColor("#303035" if selected else "#242429"))
        painter.fillRect(QRectF(bounds.x(), bounds.bottom() - 1, bounds.width(), 1), QColor("#2c2c31"))
        if selected and index.column() == 0:
            painter.fillRect(QRectF(bounds.x(), bounds.y(), 2, bounds.height() - 1), QColor("#f4f4f5"))

        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        painter.setFont(index.data(Qt.ItemDataRole.FontRole) or option.font)
        ink = index.data(Qt.ItemDataRole.ForegroundRole)
        painter.setPen(ink.color() if ink else QColor(ACCENT))
        face = bounds.adjusted(7, 0, -4, 0)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            icon.paint(painter, int(face.x()), int(face.center().y() - 9), 18, 18)
            face.adjust(24, 0, 0, 0)
        text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(face.width())))
        painter.drawText(face, Qt.AlignmentFlag.AlignVCenter, text)
        painter.restore()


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
    light, dark, edge, detail = (
        ("#f8f8fa", "#cbcbd3", "#55555e", "#6f6f79") if piece.isupper()
        else ("#51515a", "#25252c", "#18181f", "#a9a9b4")
    )
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">
        <defs><linearGradient id="piece" x1="0" x2="0" y1="0" y2="1" gradientUnits="objectBoundingBox">
        <stop offset="0" stop-color="{light}"/><stop offset="1" stop-color="{dark}"/>
        </linearGradient></defs>
        <g transform="translate(0 1.8)" stroke="none" fill="#171b15" opacity=".26">{shape}</g>
        <g stroke="{edge}" stroke-width="1.35" stroke-linejoin="round" stroke-linecap="round" fill="url(#piece)">
        {shape}<path d="{lines}" stroke="{detail}" stroke-width="1.3" fill="none"/></g></svg>"""
    return QSvgRenderer(svg.encode())


class PositionBoard(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(220, 192)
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
        size = max(8, (min(self.width(), self.height()) - 48) // 8 * 8)
        unit = size / 8
        painter.translate((self.width() - size) / 2 + 3, (self.height() - size) / 2 - 2)
        frame = QLinearGradient(0, -21, 0, size + 21)
        frame.setColorAt(0, QColor("#333338"))
        frame.setColorAt(1, QColor("#232326"))
        painter.setPen(QPen(QColor("#404046"), 1))
        painter.setBrush(frame)
        painter.drawRoundedRect(QRectF(-21, -13, size + 34, size + 35), 11, 11)
        painter.setPen(QPen(QColor("#101013"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(-1, -1, size + 2, size + 2), 5, 5)
        label = QFont("Inter", 8, QFont.Weight.Medium)
        label.setPixelSize(11)
        painter.setFont(label)
        painter.setPen(QColor(NEUTRAL))
        for index in range(8):
            axis = 7 - index if self.flipped else index
            painter.drawText(QRectF(-20, index * unit, 18, unit), Qt.AlignmentFlag.AlignCenter, str(8 - axis))
            painter.drawText(QRectF(index * unit, size, unit, 20), Qt.AlignmentFlag.AlignCenter, "abcdefgh"[axis])
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, size, size), 4, 4)
        painter.setClipPath(clip)
        light, dark = QColor("#dfdfe2"), QColor("#747780")
        painter.fillRect(QRectF(0, 0, size, size), light)
        for i in range(64):
            row, col = divmod(i, 8)
            r, c = divmod(63 - i if self.flipped else i, 8)
            square = "abcdefgh"[c] + str(8 - r)
            rect = QRectF(col * unit, row * unit, unit, unit)
            shaded = (row + col) % 2
            if square in self.highlights:
                painter.fillRect(rect, QColor("#9daea8" if shaded else "#cbdad4"))
            elif shaded:
                painter.fillRect(rect, dark)
            piece = self.ranks[r][c]
            if piece != " ":
                inset = unit * .055
                self.pieces[piece].render(painter, rect.adjusted(inset, inset, -inset, -inset))
        painter.end()
