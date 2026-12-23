#!/usr/bin/env python3
"""Desktop Start/Stop control for the Chust chess bot."""

from __future__ import annotations

import json
import os
import re
import signal
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QTreeWidget, QTreeWidgetItem, QHeaderView,
    QLabel,
    QMainWindow,
    QPushButton,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)


from chust_shortcuts import HudShortcuts
from chust_visuals import ACCENT, LIVE, NEUTRAL, STYLE, OPENING, PositionBoard


APP_NAME = "Kil’s LACB4U"
ROOT = Path(__file__).resolve().parent
LAUNCHER = ROOT / "run_bot_forever.sh"
APP_ICON = ROOT / "chust-icon.png"
STRENGTH_PRESETS = {
    "Fast": (8, 250),
    "Balanced": (14, 750),
    "Strong": (22, 1600),
    "Maximum": (30, 3500),
}
MOVE_LINE = re.compile(r"(Playing|Opponent) move: (\d+) ([a-h][1-8] -> [a-h][1-8][qrbn]?)")
RATING_LINE = re.compile(r"Move rating: (\d+) ([A-Za-z]+(?: [A-Za-z]+)*)")
RATING_ICONS = {
    "Brilliant": "brilliant",
    "Great": "great",
    "Best": "best",
    "Excellent": "excellent",
    "Good": "good",
    "Forced": "forced",
    "Inaccuracy": "inaccuracy",
    "Mistake": "mistake",
    "Blunder": "blunder",
    "Missed Win": "miss",
    "Missed Mate": "miss",
}
RATING_STATES = RATING_ICONS.keys() | {"Unrated", "Reviewing"}


def rating_icon(rating: str) -> str:
    name = RATING_ICONS.get(rating)
    return f"assets/move-ratings/{name}.png" if name else ""


@dataclass
class ReviewedMove:
    run: int
    id: int
    notation: str
    side: str
    rating: str = "Reviewing"
    comment: str = ""
    position: str = ""
    expected: bool = False
    item: QTreeWidgetItem | None = None

    def hud_entry(self) -> dict[str, str]:
        return {
            "notation": self.notation,
            "side": self.side,
            "rating": self.rating,
            "icon": rating_icon(self.rating),
        }


class DesktopHud:
    def __init__(self, owner: ChustControl) -> None:
        self.process = QProcess(owner)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.started.connect(self.publish)
        self.process.readyReadStandardOutput.connect(
            lambda: owner.append_log(bytes(self.process.readAllStandardOutput()).decode(errors="replace"))
        )
        self.process.errorOccurred.connect(
            lambda error: owner.append_log(f"Desktop HUD error: {error.name}")
        )
        self.state = {"visible": False, "compact": False, "guide": []}

    def update(self, **changes: object) -> None:
        if "headline" in changes and "currentSide" not in changes:
            changes.update(currentSide="", currentRating="", currentIcon="")
        self.state.update(changes)
        self.publish()

    def show(self) -> None:
        self.update(
            visible=True,
            guide=[],
            headline="Looking for a match",
            detail="Automatic color detection",
            recentMoves=[],
            currentRating="",
            currentIcon="",
        )
        if self.process.state() == QProcess.ProcessState.NotRunning:
            env = QProcessEnvironment.systemEnvironment()
            env.insert("QT_QPA_PLATFORM", "wayland")
            env.insert("QT_WAYLAND_SHELL_INTEGRATION", "layer-shell")
            self.process.setProcessEnvironment(env)
            self.process.start(sys.executable, [__file__, "--desktop-hud"])

    def toggle(self) -> None:
        self.update(visible=not self.state["visible"])

    def toggle_compact(self) -> None:
        self.update(compact=not self.state["compact"])

    def hide(self) -> None:
        self.update(visible=False)

    def publish(self) -> None:
        if self.process.state() == QProcess.ProcessState.Running:
            self.process.write((json.dumps(self.state) + "\n").encode())


class ChustControl(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(790, 625)
        self.resize(1040, 740)
        self.setStyleSheet(STYLE)
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.started.connect(self.on_started)
        self.process.finished.connect(self.on_finished)
        self.process.errorOccurred.connect(self.on_error)
        self.stop_timeout = QTimer(self)
        self.stop_timeout.setSingleShot(True)
        self.stop_timeout.timeout.connect(self.kill_if_running)
        self.overlay = DesktopHud(self)
        self.guide_comment = ""
        self.pending_output = ""
        self.recent_moves: list[ReviewedMove] = []
        self.selected_move = None
        self.latest = (OPENING, "", "Starting position")
        self.current_move: ReviewedMove | None = None
        self.move_run = 0

        self.settings = QSettings("Chust", "Control")
        self.shortcuts = HudShortcuts(self)
        self.shortcuts.activated.connect(self.use_shortcut)
        self.shortcuts.bindings_changed.connect(self.show_shortcuts)
        self.shortcuts.status_changed.connect(self.show_shortcut_status)
        self.build_dashboard()
        self.local_toggle = QShortcut("Ctrl+Shift+K", self)
        self.local_toggle.setAutoRepeat(False)
        self.local_toggle.activated.connect(lambda: self.use_shortcut("toggle-bot"))

    @staticmethod
    def section_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("eyebrow")
        label.setFont(QFont("Inter", 10, QFont.Weight.Medium))
        return label

    @staticmethod
    def panel(name: str = "panel") -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName(name)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        return frame, layout

    def build_dashboard(self) -> None:
        body = QWidget()
        body.setObjectName("controlBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(QIcon(str(APP_ICON)).pixmap(36, 36))
        header.addWidget(icon)
        title = QLabel(APP_NAME)
        title.setFont(QFont("Inter", 16, QFont.Weight.DemiBold))
        header.addWidget(title)
        header.addStretch()
        self.mode = QComboBox()
        self.mode.addItem("Auto · play for me", "auto")
        self.mode.addItem("Guide · highlight only", "guide")
        self.mode.setCurrentIndex(1 if self.settings.value("mode") == "guide" else 0)
        self.mode.setAccessibleName("Play mode")
        header.addWidget(self.mode)
        self.status = QLabel()
        self.set_status("Stopped", NEUTRAL)
        header.addWidget(self.status)
        self.start_button = QPushButton("Start bot")
        self.stop_button = QPushButton("Stop bot")
        for button, name, action in (
            (self.start_button, "start", self.start_bot),
            (self.stop_button, "stop", self.stop_bot),
        ):
            button.setObjectName(name)
            button.setFixedSize(116, 40)
            button.clicked.connect(action)
            header.addWidget(button)
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.stop_button.setEnabled(False)
        self.stop_button.hide()
        self.process.stateChanged.connect(self.show_process_controls)
        layout.addLayout(header)

        workspace = QHBoxLayout()
        workspace.setSpacing(24)
        board_area = QVBoxLayout()
        board_area.setSpacing(8)
        board_header = QHBoxLayout()
        self.position_title = QLabel("Starting position")
        self.position_title.setFont(QFont("Inter", 13, QFont.Weight.DemiBold))
        board_header.addWidget(self.position_title)
        board_header.addStretch()
        self.flip = QPushButton("Flip board")
        self.flip.setObjectName("quiet")
        self.flip.setToolTip("Rotate this preview only")
        self.flip.clicked.connect(self.flip_board)
        board_header.addWidget(self.flip)
        board_area.addLayout(board_header)
        self.board = PositionBoard()
        board_area.addWidget(self.board, 1)
        self.detail = QLabel("Open a match, then start the bot")
        self.detail.setObjectName("muted")
        self.detail.setWordWrap(True)
        self.detail.setMinimumHeight(36)
        board_area.addWidget(self.detail)


        sidebar = QVBoxLayout()
        sidebar.setSpacing(12)
        settings_panel, settings_layout = self.panel()
        settings_row = QHBoxLayout()
        strength_label = QLabel("Stockfish")
        strength_label.setFont(QFont("Inter", 11, QFont.Weight.DemiBold))
        self.strength = QComboBox()
        for name, (depth, ms) in STRENGTH_PRESETS.items():
            self.strength.addItem(f"{name} · depth {depth} / {ms / 1000:g}s", name)
        self.change_mode()
        saved = self.strength.findData(self.settings.value("strength", "Strong"))
        self.strength.setCurrentIndex(saved if saved >= 0 else self.strength.findData("Strong"))
        self.strength.currentIndexChanged.connect(
            lambda _index: self.settings.setValue("strength", self.strength.currentData())
        )
        self.process.stateChanged.connect(
            lambda state: self.strength.setEnabled(state == QProcess.ProcessState.NotRunning)
        )
        strength_label.setBuddy(self.strength)
        settings_row.addWidget(strength_label)
        settings_row.addStretch()
        settings_row.addWidget(self.strength)
        settings_layout.addLayout(settings_row)
        self.brilliant = QCheckBox("Prefer Brilliant moves")
        self.brilliant.setToolTip(
            "Check up to five moves for a sacrifice within 0.25 pawns of the best. "
            "Runs alongside the main search for up to 450 ms."
        )
        self.brilliant.setChecked(self.settings.value("prefer_brilliant", False, type=bool))
        self.brilliant.toggled.connect(lambda enabled: self.settings.setValue("prefer_brilliant", enabled))
        settings_layout.addWidget(self.brilliant)
        self.engine_info = self.section_label("Depth and search time appear after a move")
        self.engine_info.setWordWrap(True)
        settings_layout.addWidget(self.engine_info)
        board_area.addWidget(settings_panel)

        review_panel, review_layout = self.panel()
        review_title = QLabel("Move review")
        review_title.setFont(QFont("Inter", 13, QFont.Weight.DemiBold))
        review_header = QHBoxLayout()
        review_title.setMinimumHeight(36)
        review_header.addWidget(review_title)
        review_header.addStretch()
        self.latest_button = QPushButton("Latest position")
        self.latest_button.clicked.connect(self.follow_latest)
        self.latest_button.hide()
        review_header.addWidget(self.latest_button)
        review_layout.addLayout(review_header)
        self.review = QTreeWidget()
        self.review.setHeaderLabels(["#", "Player", "Move", "Rating"])
        self.review.setRootIsDecorated(False)
        self.review.setUniformRowHeights(True)
        self.review.setIconSize(QSize(22, 22))
        self.review.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.review.header().setSectionsMovable(False)
        self.review.header().setMinimumSectionSize(32)
        for column, width in enumerate((36, 84, 84)):
            self.review.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.review.setColumnWidth(column, width)
        self.review.itemSelectionChanged.connect(self.inspect_selection)
        self.review.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.review.header().setStretchLastSection(False)
        self.review.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.review.setColumnWidth(3, 132)
        self.review.setAccessibleName("Move history, newest first")
        review_layout.addWidget(self.review, 1)
        self.review_empty = QLabel("Open a match and start Chust to review moves", self.review.viewport())
        self.review_empty.setObjectName("muted")
        self.review_empty.setWordWrap(True)
        self.review_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout = QVBoxLayout(self.review.viewport())
        empty_layout.addWidget(self.review_empty)
        sidebar.addWidget(review_panel, 3)

        activity_panel, activity_layout = self.panel()
        activity_header = QHBoxLayout()
        activity_title = QLabel("Activity")
        activity_title.setFont(QFont("Inter", 13, QFont.Weight.DemiBold))
        activity_header.addWidget(activity_title)
        activity_header.addStretch()
        clear = QPushButton("Clear")
        clear.setObjectName("quiet")
        activity_header.addWidget(clear)
        activity_layout.addLayout(activity_header)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(QFont("JetBrains Mono", 9))
        self.log.setMaximumBlockCount(750)
        self.log.setPlaceholderText("Waiting for a session")
        self.log.setMinimumHeight(52)
        clear.clicked.connect(self.log.clear)
        activity_layout.addWidget(self.log, 1)
        sidebar.addWidget(activity_panel, 2)
        workspace.addLayout(sidebar, 3)
        workspace.addLayout(board_area, 2)
        layout.addLayout(workspace, 1)

        line = QFrame()
        line.setObjectName("line")
        line.setFixedHeight(1)
        layout.addWidget(line)
        shortcut_row = QHBoxLayout()
        shortcut_row.setSpacing(8)
        self.hud_button = QPushButton("Hide HUD")
        self.history_button = QPushButton("Compact HUD")
        self.hud_button.clicked.connect(lambda: self.use_shortcut("toggle-hud"))
        self.history_button.clicked.connect(lambda: self.use_shortcut("compact-hud"))
        self.update_hud_buttons()
        shortcut_row.addWidget(self.hud_button)
        shortcut_row.addWidget(self.history_button)
        self.shortcut_button = QPushButton("Set up global shortcuts")
        self.shortcut_button.clicked.connect(self.shortcuts.configure)
        self.shortcuts.configuring.connect(lambda pending: self.shortcut_button.setEnabled(not pending))
        self.shortcut_info = QLabel("Ctrl+Shift+K  Start / stop")
        self.shortcut_info.setObjectName("muted")
        self.shortcut_info.setWordWrap(True)
        shortcut_row.addWidget(self.shortcut_info, 1)
        self.shortcut_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        shortcut_row.addWidget(self.shortcut_button)
        layout.addLayout(shortcut_row)
        self.setCentralWidget(body)

    def change_mode(self):
        self.guiding = self.mode.currentData() == "guide"
        self.settings.setValue("mode", self.mode.currentData())
        self.start_button.setText("Start guide" if self.guiding else "Start bot")
        self.stop_button.setText("Stop guide" if self.guiding else "Stop bot")

    def show_process_controls(self, state):
        active = state != QProcess.ProcessState.NotRunning
        self.mode.setEnabled(not active)
        self.brilliant.setEnabled(not active)
        self.start_button.setVisible(not active)
        self.stop_button.setVisible(active)

    def flip_board(self):
        self.board.flipped = not self.board.flipped
        self.board.update()

    def set_status(self, text: str, color: str = LIVE) -> None:
        self.status.setText(f"●  {text}")
        self.status.setStyleSheet(f"color: {color};")

    def show_shortcuts(self, bindings: dict) -> None:
        self.local_toggle.setEnabled(not bindings.get("toggle-bot"))
        entries = [
            f"{trigger}  {label}" for key, label in (
                ("toggle-bot", "start/stop"),
                ("toggle-hud", "HUD"),
                ("compact-hud", "history"),
            )
            if (trigger := bindings.get(key))
        ]
        self.shortcut_button.setText("Edit global shortcuts" if self.shortcuts.session else "Set up global shortcuts")
        if entries:
            self.shortcut_info.setText("    ·    ".join(entries))

    def show_shortcut_status(self, message: str) -> None:
        if message != "Desktop shortcuts active":
            self.shortcut_info.setText(message)
        self.append_log(message)

    def use_shortcut(self, action: str) -> None:
        if action == "toggle-bot":
            if self.process.state() == QProcess.ProcessState.NotRunning:
                self.start_bot()
            elif self.stop_button.isEnabled():
                self.stop_bot()
            return
        if self.process.state() != QProcess.ProcessState.Running:
            return
        if action == "toggle-hud":
            self.overlay.toggle()
        elif action == "compact-hud":
            self.overlay.toggle_compact()
        self.update_hud_buttons()

    def update_hud_buttons(self) -> None:
        running = self.process.state() == QProcess.ProcessState.Running
        self.hud_button.setEnabled(running)
        self.history_button.setEnabled(running)
        self.hud_button.setText("Hide HUD" if self.overlay.state["visible"] or not running else "Show HUD")
        self.history_button.setText("Show history" if self.overlay.state["compact"] else "Hide history")

    def inspect_selection(self):
        items = self.review.selectedItems()
        if not items:
            return
        move = self.recent_moves[items[0].data(0, Qt.ItemDataRole.UserRole)]
        if not move.position:
            self.follow_latest()
            return
        self.selected_move = move
        self.latest_button.show()
        self.board.set_position(move.position, move.notation.replace(" → ", ""))
        self.position_title.setText(f"{move.side} · {move.notation}" + (" (sent)" if move.expected else ""))

    def follow_latest(self):
        self.selected_move = None
        self.review.setCurrentItem(None)
        self.review.clearSelection()
        self.latest_button.hide()
        self.review.scrollToTop()
        placement, notation, title = self.latest
        self.board.set_position(placement, notation)
        self.position_title.setText(title)

    def update_review_panel(self) -> None:
        self.review_empty.setVisible(not self.recent_moves)
        if not self.recent_moves:
            self.review.clear()
            return
        for index in range(len(self.recent_moves) - 1, -1, -1):
            move = self.recent_moves[index]
            if move.item is None:
                item = QTreeWidgetItem([str(index + 1), move.side, move.notation, ""])
                item.setData(0, Qt.ItemDataRole.UserRole, index)
                item.setForeground(0, QColor(NEUTRAL))
                item.setForeground(1, QColor(LIVE if move.side != "Opponent" else ACCENT))
                item.setFont(1, QFont("Inter", 10, QFont.Weight.DemiBold))
                item.setFont(2, QFont("JetBrains Mono", 10))
                self.review.insertTopLevelItem(0, item)
                move.item = item
                if not self.selected_move:
                    self.review.scrollToTop()
            if move.item.text(3) != move.rating:
                move.item.setText(3, move.rating)
                path = rating_icon(move.rating)
                move.item.setIcon(3, QIcon(str(ROOT / path)) if path else QIcon())
                move.item.setForeground(3, QColor(ACCENT if path else NEUTRAL))

    def append_log(self, message: str) -> None:
        message = message.rstrip()
        if message:
            self.log.appendPlainText(message)

    def start_bot(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        if not LAUNCHER.exists():
            self.append_log(f"Launcher not found: {LAUNCHER}")
            return
        env = QProcessEnvironment.systemEnvironment()
        env.remove("CHUST_POV")
        env.insert("CHUST_MODE", self.mode.currentData())
        env.insert("CHUST_BRILLIANT", "1" if self.brilliant.isChecked() else "0")
        self.overlay.update(guideMode=self.guiding, guide=[])
        preset = self.strength.currentData()
        depth, ms = STRENGTH_PRESETS[preset]
        env.insert("CHUST_STOCKFISH_DEPTH", str(depth))
        env.insert("CHUST_STOCKFISH_MOVE_TIME_MS", str(ms))
        self.append_log(f"Stockfish {preset} · up to depth {depth} or {ms / 1000:g}s per move.")
        self.process.setProcessEnvironment(env)
        self.process.setProgram("/usr/bin/setsid")
        self.process.setArguments(["/usr/bin/bash", str(LAUNCHER)])
        self.append_log("Starting launcher with automatic color and turn detection…")
        self.latest = (OPENING, "", "Looking for a match")
        self.follow_latest()
        self.depth = "—"
        self.position_title.setText("Looking for a match")
        self.detail.setText("Detecting the board and your side")
        self.engine_info.setText("Waiting for the first search")
        self.recent_moves.clear()
        self.update_review_panel()
        self.current_move = None
        self.move_run = 0
        self.pending_output = ""
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.set_status("Starting", "#c8c8c8")
        self.process.start()

    def read_output(self, *, final: bool = False) -> None:
        self.pending_output += bytes(self.process.readAllStandardOutput()).decode(errors="replace")
        lines = self.pending_output.split("\n")
        self.pending_output = "" if final else lines.pop()
        for line in lines:
            if not line:
                continue
            if line.startswith("Move comment: "):
                number, _, comment = line.removeprefix("Move comment: ").partition(" ")
                current = self.current_move
                if current and current.side == "Chust" and str(current.id) == number:
                    current.comment = comment
                    self.overlay.update(autoComment=comment)
                continue
            if line.startswith("Guide comment:"):
                self.guide_comment = line.partition(":")[2].strip()
                continue
            if line.startswith("Guide: "):
                _, notation, *geometry = line.split()
                coords = [int(value) for value in geometry]
                if coords != self.overlay.state["guide"]:
                    promotion = {"q": "queen", "r": "rook", "b": "bishop", "n": "knight"}.get(notation[4:])
                    instruction = f"{notation[:2]} → {notation[2:4]}"
                    if promotion:
                        instruction += f" · Promote to {promotion}"
                    self.set_status("Your move")
                    self.detail.setText(f"Suggested move: {instruction}")
                    self.update_move_hud(guide=coords, guideComment=self.guide_comment,
                                         detail=f"Suggested: {instruction}")
                continue
            if line == "Guide hidden":
                if self.overlay.state["guide"]:
                    self.overlay.update(guide=[], detail="Checking your move")
                continue
            position = re.fullmatch(r"(Expected position|Position): (\S+)(?: ([a-h][1-8][a-h][1-8][qrbn]?))?", line)
            if position:
                expected = position[1] == "Expected position"
                move = position[3] or ""
                if not move and self.current_move and self.current_move.side == "Opponent":
                    move = self.current_move.notation.replace(" → ", "")
                self.latest = (position[2], move, "Move sent" if expected else "Board position")
                if move and self.current_move and move == self.current_move.notation.replace(" → ", ""):
                    self.current_move.position = position[2]
                    self.current_move.expected = expected
                    if self.selected_move is self.current_move:
                        self.inspect_selection()
                if self.selected_move is None:
                    self.board.set_position(position[2], move)
                    self.position_title.setText(self.latest[2])
                detail = "Waiting for confirmation" if expected else "Watching the board"
                if self.guiding and move:
                    detail = "Waiting for opponent" if self.current_move and self.current_move.side == "You" else "Finding your next move"
                self.detail.setText(detail)
                self.overlay.update(detail=detail)
                continue
            if line.startswith("Stockfish reached depth "):
                self.depth = line.split()[-1]
                self.engine_info.setText(f"Depth {self.depth}")
            if timing := re.fullmatch(r"Move timing: board/turn wait (\d+) ms, Stockfish (\d+) ms\.", line):
                depth = getattr(self, "depth", "—")
                self.engine_info.setText(f"Depth {depth}   ·   Search {timing[2]} ms   ·   Wait {timing[1]} ms")
            self.append_log(line)
            if "Starting Chust with POV=" in line:
                self.move_run += 1
                side = "White" if "POV=w" in line else "Black"
                self.board.flipped = side == "Black"
                self.board.update()
                self.current_move = None
                self.depth = "—"
                if self.selected_move is None:
                    self.position_title.setText(f"Playing as {side}")
                self.set_status("Running")
                self.detail.setText(f"Watching the board as {side}.")
                self.overlay.update(headline=f"Playing as {side}", detail="Checking the board")
            elif "Could not read player color" in line:
                self.set_status("Waiting for match", "#c8c8c8")
                self.detail.setText("Open a chess match; Chust will detect the board and your side.")
                self.overlay.update(headline="Looking for a match", detail="Detecting your side")
            elif "It is your turn. Playing" in line:
                self.detail.setText("Stockfish is choosing a move")
                self.overlay.update(detail="Stockfish is choosing a move")
            elif match := MOVE_LINE.fullmatch(line):
                opponent = match[1] == "Opponent"
                self.set_status("Running")
                move = ReviewedMove(
                    self.move_run,
                    int(match[2]),
                    match[3].replace(" -> ", " → "),
                    "Opponent" if opponent else ("You" if self.guiding else "Chust"),
                )
                self.recent_moves.append(move)
                self.current_move = move
                detail = "Your move recorded" if self.guiding else "Sending move to the board"
                self.update_move_hud(detail="Opponent move detected" if opponent else detail)
            elif match := RATING_LINE.fullmatch(line):
                rating = match[2]
                if rating not in RATING_STATES:
                    continue
                for move in self.recent_moves:
                    if (move.run, move.id) == (self.move_run, int(match[1])):
                        move.rating = rating
                        self.update_move_hud()
                        break
            elif "Board detected. Waiting" in line:
                self.set_status("Waiting for turn", "#c8c8c8")
                self.overlay.update(detail="Board ready · waiting for your turn")
            elif "Waiting for a readable turn indicator" in line:
                self.set_status("Checking turn", "#c8c8c8")
                self.detail.setText("Reading the game’s turn indicator.")
                self.overlay.update(headline="Checking turn", detail="Retrying turn detection")
            elif "Temporary board detection miss" in line or "Board not ready yet" in line:
                self.overlay.update(detail="Looking for the board")
            elif "Board change is uncertain" in line or "Checking whose turn it is" in line:
                self.set_status("Checking board", "#c8c8c8")
                self.overlay.update(detail="Checking what changed")
            elif "Board resynced in place" in line:
                self.set_status("Running")
                self.overlay.update(detail="Board recovered · choosing a move")
            elif "Move was not accepted" in line:
                self.overlay.update(detail="Retrying the move")
            elif "Promoting pawn to " in line:
                self.set_status("Promoting")
                self.overlay.update(headline=line.rstrip("."), detail="Looking for the promotion picker")
            elif "Selecting " in line and " from the promotion picker" in line:
                self.overlay.update(detail="Confirming the selected piece")
            elif "Waiting for promotion." in line:
                self.set_status("Waiting for promotion", "#c8c8c8")
                self.detail.setText(line)
                self.overlay.update(headline="Choose a promotion piece", detail="Chust will resume after you select it")
            elif "Chust exited with status" in line:
                for move in self.recent_moves:
                    if move.rating == "Reviewing":
                        move.rating = "Unrated"
                self.current_move = None
                self.update_move_hud()
                self.set_status("Reconnecting", "#c8c8c8")
                self.overlay.update(guide=[], headline="Reconnecting", detail="Looking for the board")

    def update_move_hud(self, **changes: object) -> None:
        self.update_review_panel()
        current = self.current_move
        previous = [move.hud_entry() for move in reversed(self.recent_moves[-5:]) if move is not current]
        changes["recentMoves"] = previous[:4]
        changes["autoComment"] = current.comment if current else ""
        changes["currentRating"] = current.rating if current else ""
        changes["currentIcon"] = rating_icon(current.rating) if current else ""
        changes["currentSide"] = current.side if current else ""
        if current:
            changes["headline"] = current.notation
        elif changes.get("guide"):
            changes["headline"] = "Your turn"
        self.overlay.update(**changes)

    def stop_bot(self) -> None:
        if self.process.state() == QProcess.ProcessState.NotRunning:
            return
        self.overlay.update(guide=[], visible=False)
        self.append_log("Stopping Chust…")
        self.stop_button.setEnabled(False)
        pid = int(self.process.processId())
        if pid > 0:
            try:
                os.killpg(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        self.process.terminate()
        self.stop_timeout.start(2500)

    def kill_if_running(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            pid = int(self.process.processId())
            if pid > 0:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            self.process.kill()

    def on_started(self) -> None:
        self.overlay.show()
        self.update_hud_buttons()
        self.append_log("Launcher process started.")

    def on_finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self.stop_timeout.stop()
        self.read_output(final=True)
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.set_status("Stopped", NEUTRAL)
        for move in self.recent_moves:
            if move.rating == "Reviewing":
                move.rating = "Unrated"
        self.update_review_panel()
        self.detail.setText("Session stopped")
        if self.latest[2] == "Board position":
            self.latest = (*self.latest[:2], "Last position")
        if self.selected_move is None:
            self.position_title.setText(self.latest[2])
        self.overlay.hide()
        self.update_hud_buttons()
        self.append_log(f"Launcher stopped (exit {code}).")

    def on_error(self, error: QProcess.ProcessError) -> None:
        self.append_log(f"Launcher error: {error.name}")
        if error == QProcess.ProcessError.FailedToStart:
            self.on_finished(-1, QProcess.ExitStatus.CrashExit)

    def closeEvent(self, event) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.showMinimized()
            event.ignore()
            return
        if self.overlay.process.state() != QProcess.ProcessState.NotRunning:
            self.overlay.process.closeWriteChannel()
            if not self.overlay.process.waitForFinished(500):
                self.overlay.process.kill()
                self.overlay.process.waitForFinished(500)
        self.shortcuts.close()
        super().closeEvent(event)


def run_desktop_hud() -> int:
    from PySide6.QtCore import QSocketNotifier
    from PySide6.QtQml import QQmlApplicationEngine

    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    engine = QQmlApplicationEngine()
    engine.load(str(ROOT / "chust_hud.qml"))
    if not engine.rootObjects():
        return 1
    hud = engine.rootObjects()[0]
    pending = b""
    stdin = sys.stdin.fileno()
    notifier = QSocketNotifier(stdin, QSocketNotifier.Type.Read)

    def read_state() -> None:
        nonlocal pending
        chunk = os.read(stdin, 65536)
        if not chunk:
            app.quit()
            return
        lines = (pending + chunk).split(b"\n")
        pending = lines.pop()
        for line in lines:
            state = json.loads(line)
            visible = state.pop("visible")
            for name, value in state.items():
                hud.setProperty(name, value)
            hud.setProperty("visible", visible)

    notifier.activated.connect(read_state)
    return app.exec()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName(os.environ.get("LACB4U_DESKTOP_ID", "chust-control"))
    app.setWindowIcon(QIcon(str(APP_ICON)))
    app.setStyle("Fusion")
    app.setFont(QFont("Inter", 10))
    window = ChustControl()
    window.show()
    QTimer.singleShot(0, window.shortcuts.configure)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(run_desktop_hud() if sys.argv[1:] == ["--desktop-hud"] else main())
