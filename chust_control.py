#!/usr/bin/env python3
"""Desktop Start/Stop control for the Chust chess bot."""

from __future__ import annotations

import codecs
import json
import os
import re
import signal
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QTreeWidget, QTreeWidgetItem, QHeaderView, QTabWidget,
    QLabel,
    QMainWindow,
    QPushButton,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)


from chust_shortcuts import HudShortcuts
from chust_visuals import ACCENT, LIVE, NEUTRAL, STYLE, OPENING, BoardStage, MoveRowDelegate, MoveTimeline, PositionBoard, PresetPicker


APP_NAME = "Kil’s LACB4U"
ROOT = Path(__file__).resolve().parent
LAUNCHER = ROOT / "run_bot_forever.sh"
APP_ICON = ROOT / "chust-icon.png"
STRENGTH_PRESETS = {
    "Fast": (8, 250),
    "Balanced": (14, 750),
    "Strong": (22, 750),
    "Maximum": (30, 3500),
}
MOVE_LINE = re.compile(r"(Playing|Opponent) move: (\d+) ([a-h][1-8] -> [a-h][1-8][qrbn]?)")
RATING_LINE = re.compile(r"Move rating: (\d+) ([A-Za-z]+(?: [A-Za-z]+)*)")
RATING_ICONS = {
    "Brilliant": "brilliant",
    "Book": "book",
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
        self.setMinimumSize(1000, 640)
        self.resize(1280, 790)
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
        self.guide_threats = []
        self.guide_line = []
        self.guide_reply = []
        self.output_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.pending_output = ""
        self.recent_moves: list[ReviewedMove] = []
        self.selected_move = None
        self.latest = (OPENING, "", "Starting position")
        self.current_move: ReviewedMove | None = None
        self.pending_mode: str | None = None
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
        self.local_guide = QShortcut("Ctrl+Alt+K", self)
        self.local_guide.setAutoRepeat(False)
        self.local_guide.activated.connect(lambda: self.use_shortcut("switch-to-guide"))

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
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        return frame, layout

    def build_dashboard(self) -> None:
        body = QWidget()
        body.setObjectName("controlBody")
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(18, 14, 18, 14)
        main_layout.setSpacing(12)

        toolbar = QFrame()
        toolbar.setObjectName("workspaceToolbar")
        transport = QHBoxLayout(toolbar)
        transport.setContentsMargins(0, 1, 0, 1)
        transport.setSpacing(10)
        title = QLabel("Match review")
        title.setFont(QFont("Inter Display", 25, QFont.Weight.DemiBold))
        transport.addWidget(title, 1)
        self.status = QLabel()
        self.status.setObjectName("sessionStatus")
        self.set_status("Stopped", NEUTRAL)
        transport.addWidget(self.status)
        transport.addSpacing(8)
        self.mode_switch = QWidget()
        self.mode_switch.setObjectName("modeSwitch")
        self.mode_switch.setAccessibleName("Play mode")
        mode_layout = QHBoxLayout(self.mode_switch)
        mode_layout.setContentsMargins(3, 3, 3, 3)
        mode_layout.setSpacing(3)
        self.modes = QButtonGroup(self)
        for label, mode in (("Auto", "auto"), ("Guide", "guide")):
            button = QPushButton(label)
            button.setObjectName("modeOption")
            button.setCheckable(True)
            button.setProperty("mode", mode)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setChecked(self.settings.value("mode", "auto") == mode)
            mode_layout.addWidget(button)
            self.modes.addButton(button)
        if self.modes.checkedButton() is None:
            self.modes.buttons()[0].setChecked(True)
        self.modes.buttonClicked.connect(self.change_mode)
        self.mode_switch.setFixedWidth(150)
        transport.addWidget(self.mode_switch)
        rail, rail_layout = self.panel("sessionRail")
        rail.setFixedWidth(222)
        rail_layout.setContentsMargins(17, 20, 17, 15)
        rail_layout.setSpacing(10)
        icon = QLabel()
        icon.setPixmap(QIcon(str(APP_ICON)).pixmap(42, 42))
        rail_layout.addWidget(icon)
        brand = QLabel(APP_NAME)
        brand.setFont(QFont("Inter Display", 19, QFont.Weight.DemiBold))
        rail_layout.addWidget(brand)
        rail_layout.addSpacing(10)
        settings_title = QLabel("Engine")
        settings_title.setObjectName("panelTitle")
        rail_layout.addWidget(settings_title)
        rail_layout.addSpacing(4)
        strength_label = self.section_label("Stockfish preset")
        rail_layout.addWidget(strength_label)
        self.strength = PresetPicker()
        for name, (depth, ms) in STRENGTH_PRESETS.items():
            self.strength.addItem(name, name)
            self.strength.setItemData(
                self.strength.count() - 1, f"Depth {depth} · {ms / 1000:g}s", Qt.ItemDataRole.ToolTipRole
            )
        saved = self.strength.findData(self.settings.value("strength", "Strong"))
        self.strength.setCurrentIndex(saved if saved >= 0 else self.strength.findData("Strong"))
        strength_label.setBuddy(self.strength)
        rail_layout.addWidget(self.strength)
        self.strength_info = self.section_label("")
        rail_layout.addWidget(self.strength_info)
        self.strength.currentIndexChanged.connect(self.update_strength)
        self.update_strength()
        self.brilliant = QCheckBox("Prefer Brilliant moves")
        self.brilliant.setToolTip("Prefer sound sacrifices within 0.25 pawns of Stockfish’s best move.")
        self.brilliant.setChecked(self.settings.value("prefer_brilliant", False, type=bool))
        self.brilliant.toggled.connect(lambda enabled: self.settings.setValue("prefer_brilliant", enabled))
        rail_layout.addWidget(self.brilliant)
        rail_layout.addSpacing(4)

        self.start_button = QPushButton()
        self.stop_button = QPushButton()
        for button, name, action in (
            (self.start_button, "start", self.start_bot),
            (self.stop_button, "stop", self.stop_bot),
        ):
            button.setObjectName(name)
            button.setFixedSize(112, 36)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(action)
            transport.addWidget(button)
        self.stop_button.setEnabled(False)
        self.stop_button.hide()
        self.change_mode()
        self.process.stateChanged.connect(self.show_process_controls)
        main_layout.addWidget(toolbar)
        rail_layout.addSpacing(12)
        overlay_title = QLabel("Overlay")
        overlay_title.setObjectName("panelTitle")
        rail_layout.addWidget(overlay_title)
        self.hud_button = QPushButton("Hide HUD")
        self.history_button = QPushButton("Hide history")
        self.hud_button.clicked.connect(lambda: self.use_shortcut("toggle-hud"))
        self.history_button.clicked.connect(lambda: self.use_shortcut("compact-hud"))
        self.update_hud_buttons()
        rail_layout.addWidget(self.hud_button)
        rail_layout.addWidget(self.history_button)
        self.show_evaluation = QCheckBox("Evaluation bar")
        self.show_evaluation.setChecked(self.settings.value("show_evaluation", True, type=bool))
        self.show_evaluation.setToolTip("Show Stockfish’s latest evaluation beside the game board in Auto and Guide modes")
        self.show_evaluation.toggled.connect(self.set_evaluation_visible)
        self.set_evaluation_visible(self.show_evaluation.isChecked())
        rail_layout.addWidget(self.show_evaluation)
        rail_layout.addStretch(1)
        self.shortcut_button = QPushButton("Set up global shortcuts")
        self.shortcut_button.clicked.connect(self.shortcuts.configure)
        self.shortcuts.configuring.connect(lambda pending: self.shortcut_button.setEnabled(not pending))
        rail_layout.addWidget(self.shortcut_button)
        self.shortcut_info = self.section_label("Ctrl+Shift+K · Start / stop    ·    Ctrl+Alt+K · Switch mode")
        self.shortcut_info.setWordWrap(True)
        rail_layout.addWidget(self.shortcut_info)

        layout.addWidget(rail)
        workspace = QHBoxLayout()
        workspace.setSpacing(12)
        board_panel, board_area = self.panel("boardPanel")
        board_header = QHBoxLayout()
        board_heading = QVBoxLayout()
        board_heading.setSpacing(2)
        board_title = QLabel("Position")
        board_title.setObjectName("panelTitle")
        board_heading.addWidget(board_title)
        self.position_title = self.section_label("Starting position")
        board_heading.addWidget(self.position_title)
        board_header.addLayout(board_heading, 1)
        self.flip = QPushButton("Flip board")
        self.flip.setObjectName("quiet")
        self.flip.setToolTip("Rotate this preview only")
        self.flip.clicked.connect(self.flip_board)
        board_header.addWidget(self.flip)
        board_area.addLayout(board_header)
        self.board = PositionBoard()
        stage = BoardStage()
        stage_layout = QVBoxLayout(stage)
        stage_layout.setContentsMargins(8, 8, 8, 8)
        stage_layout.addWidget(self.board)
        board_area.addWidget(stage, 1)
        self.detail = QLabel("Open a match, then start the bot")
        self.detail.setObjectName("muted")
        self.detail.setWordWrap(True)
        self.detail.setMinimumHeight(32)
        board_area.addWidget(self.detail)

        self.engine_info = self.section_label("Engine idle")
        self.engine_info.setWordWrap(True)
        board_area.addWidget(self.engine_info)

        review_panel, review_shell = self.panel()
        review_panel.setMinimumWidth(350)
        pages = QTabWidget()
        review_shell.addWidget(pages, 1)
        moves_page = QWidget()
        review_layout = QVBoxLayout(moves_page)
        review_layout.setContentsMargins(0, 8, 0, 0)
        review_layout.setSpacing(10)
        pages.addTab(moves_page, "Move review")
        self.spotlight, spotlight_layout = self.panel("moveSpotlight")
        spotlight_layout.setContentsMargins(14, 10, 14, 10)
        spotlight_layout.setSpacing(3)
        self.spotlight_label = self.section_label("Latest move")
        spotlight_layout.addWidget(self.spotlight_label)
        spotlight_row = QHBoxLayout()
        spotlight_row.setSpacing(8)
        self.spotlight_move = QLabel("—")
        self.spotlight_move.setFont(QFont("Inter Display", 25, QFont.Weight.Medium))
        spotlight_row.addWidget(self.spotlight_move, 1)
        self.spotlight_icon = QLabel()
        self.spotlight_icon.setFixedSize(24, 24)
        spotlight_row.addWidget(self.spotlight_icon)
        self.spotlight_grade = QLabel()
        self.spotlight_grade.setObjectName("gradeLabel")
        spotlight_row.addWidget(self.spotlight_grade)
        spotlight_layout.addLayout(spotlight_row)
        self.spotlight_comment = self.section_label("")
        self.spotlight_comment.setWordWrap(True)
        spotlight_layout.addWidget(self.spotlight_comment)
        review_layout.addWidget(self.spotlight)
        self.update_spotlight()
        review_header = QHBoxLayout()
        self.move_summary = self.section_label("0 moves")
        review_header.addWidget(self.move_summary)
        review_header.addStretch()
        review_layout.addLayout(review_header)
        self.review = QTreeWidget()
        self.review.setHeaderLabels(["#", "Player", "Move", "Rating"])
        self.review.setRootIsDecorated(False)
        self.review.setUniformRowHeights(True)
        self.review.setIconSize(QSize(22, 22))
        self.review.setItemDelegate(MoveRowDelegate(self.review))
        self.review.setMouseTracking(True)
        self.review.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.review.header().setSectionsMovable(False)
        self.review.header().setMinimumSectionSize(28)
        for column, width in enumerate((30, 82)):
            self.review.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.review.setColumnWidth(column, width)
        self.review.itemSelectionChanged.connect(self.inspect_selection)
        self.review.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.review.header().setStretchLastSection(False)
        self.review.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.review.setColumnWidth(3, 112)
        self.review.setAccessibleName("Move history, newest first")
        review_layout.addWidget(self.review, 1)
        self.review_empty = QWidget(self.review.viewport())
        empty_content = QVBoxLayout(self.review_empty)
        empty_content.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_content.setSpacing(6)
        empty_title = QLabel("No moves yet")
        empty_title.setObjectName("panelTitle")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_content.addWidget(empty_title)
        empty_hint = self.section_label("Play a move to see its rating and position here.")
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_hint.setWordWrap(True)
        empty_content.addWidget(empty_hint)
        empty_layout = QVBoxLayout(self.review.viewport())
        empty_layout.setContentsMargins(16, 16, 16, 16)
        empty_layout.addWidget(self.review_empty)

        activity_panel = QWidget()
        activity_layout = QVBoxLayout(activity_panel)
        activity_layout.setContentsMargins(0, 8, 0, 0)
        activity_layout.setSpacing(8)
        pages.addTab(activity_panel, "Activity")
        activity_header = QHBoxLayout()
        activity_header.addWidget(self.section_label("Session log"))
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
        workspace.addWidget(review_panel, 5)
        workspace.addWidget(board_panel, 6)
        main_layout.addLayout(workspace, 1)

        scrubber, scrubber_layout = self.panel("reviewTransport")
        scrubber_layout.setContentsMargins(14, 7, 14, 7)
        scrubber_row = QHBoxLayout()
        scrubber_row.setSpacing(10)
        timeline_title = QLabel("Move timeline")
        timeline_title.setObjectName("panelTitle")
        scrubber_row.addWidget(timeline_title)
        self.view_state = self.section_label("Following latest")
        scrubber_row.addWidget(self.view_state)
        scrubber_row.addStretch()
        self.older_position = QPushButton("‹")
        self.newer_position = QPushButton("›")
        for button, label, offset in (
            (self.older_position, "Previous position", -1),
            (self.newer_position, "Next position", 1),
        ):
            button.setObjectName("stepButton")
            button.setFixedWidth(32)
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setEnabled(False)
            button.clicked.connect(lambda _checked=False, direction=offset: self.step_position(direction))
            scrubber_row.addWidget(button)
        self.latest_button = QPushButton("Return to latest")
        self.latest_button.clicked.connect(self.follow_latest)
        self.latest_button.setEnabled(False)
        scrubber_row.addWidget(self.latest_button)
        scrubber_layout.addLayout(scrubber_row)
        self.timeline = MoveTimeline()
        scrubber_layout.addWidget(self.timeline)
        main_layout.addWidget(scrubber)
        self.update_timeline()
        layout.addWidget(main, 1)
        self.setCentralWidget(body)

    def set_evaluation_visible(self, visible: bool) -> None:
        self.settings.setValue("show_evaluation", visible)
        self.overlay.update(showEvaluation=visible)

    def change_mode(self, _button=None):
        mode = self.modes.checkedButton().property("mode")
        self.guiding = mode == "guide"
        self.settings.setValue("mode", mode)
        for button in self.modes.buttons():
            button.setToolTip(
                "Highlight moves for you to play" if button.property("mode") == "guide"
                else "Play moves on the game board"
            )
        self.start_button.setText("Start guide" if self.guiding else "Start bot")
        self.stop_button.setText("Stop guide" if self.guiding else "Stop bot")

    def update_strength(self):
        name = self.strength.currentData()
        depth, ms = STRENGTH_PRESETS[name]
        self.settings.setValue("strength", name)
        self.strength_info.setText(f"Depth {depth} · Up to {ms / 1000:g}s")

    def show_process_controls(self, state):
        active = state != QProcess.ProcessState.NotRunning
        self.mode_switch.setEnabled(not active)
        self.strength.setEnabled(not active)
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
        self.local_guide.setEnabled(not bindings.get("switch-to-guide"))
        entries = [
            f"{trigger}  {label}" for key, label in (
                ("toggle-bot", "start/stop"),
                ("switch-to-guide", "switch mode"),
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
        if action == "switch-to-guide":
            current_mode = self.pending_mode or ("guide" if self.guiding else "auto")
            next_mode = "auto" if current_mode == "guide" else "guide"
            state = self.process.state()
            self.append_log(f"Mode shortcut received · {next_mode.title()}")
            if state == QProcess.ProcessState.NotRunning:
                self.select_mode(next_mode)
                self.detail.setText(f"{next_mode.title()} selected")
            elif self.pending_mode or self.stop_button.isEnabled():
                already_switching = self.pending_mode is not None
                self.pending_mode = next_mode
                if not already_switching and state == QProcess.ProcessState.Running:
                    self.stop_bot()
                self.detail.setText(f"Switching to {next_mode.title()}")
            return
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
        self.view_state.setText("Reviewing history")
        self.update_timeline()
        self.update_spotlight()
        self.latest_button.setEnabled(True)
        self.board.set_position(move.position, move.notation.replace(" → ", ""))
        self.position_title.setText(f"{move.side} · {move.notation}" + (" (sent)" if move.expected else ""))

    def follow_latest(self):
        self.selected_move = None
        self.view_state.setText("Following latest")
        self.review.setCurrentItem(None)
        self.review.clearSelection()
        self.latest_button.setEnabled(False)
        self.review.scrollToTop()
        placement, notation, title = self.latest
        self.board.set_position(placement, notation)
        self.position_title.setText(title)
        self.update_timeline()
        self.update_spotlight()

    def seek_move(self, index: int) -> None:
        if not 0 <= index < len(self.recent_moves):
            return
        move = self.recent_moves[index]
        if move.position and move.item is not None:
            self.review.setCurrentItem(move.item)
            self.review.scrollToItem(move.item)
        else:
            self.update_timeline()

    def step_position(self, direction: int) -> None:
        index = self.timeline.value()
        stop = len(self.recent_moves) if direction > 0 else -1
        for candidate in range(index + direction, stop, direction):
            if self.recent_moves[candidate].position:
                self.seek_move(candidate)
                break

    def update_timeline(self) -> None:
        entries = tuple((move.rating, bool(move.position)) for move in self.recent_moves)
        position = self.selected_move.item if self.selected_move else None
        index = position.data(0, Qt.ItemDataRole.UserRole) if position is not None else max(0, len(entries) - 1)
        self.timeline.set_history(entries, index)
        self.older_position.setEnabled(any(has_position for _, has_position in entries[:index]))
        self.newer_position.setEnabled(any(has_position for _, has_position in entries[index + 1:]))

    def update_spotlight(self) -> None:
        move = self.selected_move or (self.recent_moves[-1] if self.recent_moves else None)
        self.spotlight.setVisible(move is not None)
        self.spotlight_label.setText(
            f"{'Selected' if self.selected_move else 'Latest'} move · {move.side}" if move else "Latest move"
        )
        self.spotlight_move.setText(move.notation if move else "—")
        self.spotlight_grade.setText(move.rating if move else "")
        self.spotlight_grade.setVisible(move is not None)
        path = rating_icon(move.rating) if move else ""
        self.spotlight_icon.setVisible(bool(path))
        self.spotlight_icon.setPixmap(QIcon(str(ROOT / path)).pixmap(24, 24) if path else QPixmap())
        comment = move.comment if move else ""
        self.spotlight_comment.setVisible(bool(comment))
        self.spotlight_comment.setText(comment)

    def update_review_panel(self) -> None:
        self.update_spotlight()
        self.update_timeline()
        count = len(self.recent_moves)
        self.move_summary.setText(f"{count} {'move' if count == 1 else 'moves'}")
        self.review_empty.setVisible(count == 0)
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

    def start_bot(self, *, keep_history: bool = False) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        if not LAUNCHER.exists():
            self.append_log(f"Launcher not found: {LAUNCHER}")
            return
        env = QProcessEnvironment.systemEnvironment()
        env.remove("CHUST_POV")
        env.insert("CHUST_MODE", "guide" if self.guiding else "auto")
        env.insert("CHUST_BRILLIANT", "1" if self.brilliant.isChecked() else "0")
        self.guide_threats = []
        self.guide_line = []
        self.guide_reply = []
        self.overlay.update(guideMode=self.guiding, guide=[], guidePromotion="", guideBounds=[], boardFrame=[], evaluation=[])
        preset = self.strength.currentData()
        depth, ms = STRENGTH_PRESETS[preset]
        env.insert("CHUST_STOCKFISH_DEPTH", str(depth))
        env.insert("CHUST_STOCKFISH_MOVE_TIME_MS", str(ms))
        self.append_log(f"Stockfish {preset} · up to depth {depth} or {ms / 1000:g}s per move.")
        self.process.setProcessEnvironment(env)
        self.process.setProgram("/usr/bin/setsid")
        self.process.setArguments(["/usr/bin/bash", str(LAUNCHER)])
        self.append_log("Starting launcher with automatic color and turn detection…")
        if not keep_history:
            self.latest = (OPENING, "", "Looking for a match")
            self.follow_latest()
            self.position_title.setText("Looking for a match")
            self.recent_moves.clear()
            self.move_run = 0
        self.depth = "—"
        self.detail.setText("Detecting the board and your side")
        self.engine_info.setText("Waiting for the first search")
        self.update_review_panel()
        self.current_move = None
        self.output_decoder.reset()
        self.pending_output = ""
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.set_status("Starting", "#c8c8c8")
        self.process.start()

    def read_output(self, *, final: bool = False) -> None:
        self.pending_output += self.output_decoder.decode(
            bytes(self.process.readAllStandardOutput()), final=final
        )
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
                    self.update_spotlight()
                    self.overlay.update(autoComment=comment)
                continue
            if line.startswith(("HUD evaluation:", "Guide evaluation:")):
                if score := re.fullmatch(r"(?:HUD|Guide) evaluation: (cp|mate) (-?\d+)", line):
                    self.overlay.update(evaluation=[score[1], int(score[2])])
                continue
            if line.startswith("Guide reply:"):
                reply = re.fullmatch(r"Guide reply: forced ([a-h][1-8])([a-h][1-8])[qrbn]? (\S+)", line)
                if reply:
                    self.guide_reply = ["reply", reply[1], reply[2], reply[3]]
                else:
                    self.guide_reply = []
                continue
            if line.startswith("Guide threats:"):
                self.guide_threats = re.findall(
                    r"(check|attack):([a-h][1-8])([a-h][1-8])(?::(king|queen|rook|bishop|knight|pawn))?",
                    line,
                )
                continue
            if line.startswith("Guide line:"):
                self.guide_line = line.partition(":")[2].split()
                continue
            if line.startswith("Guide comment:"):
                self.guide_comment = line.partition(":")[2].strip()
                continue
            if line == "HUD match ended":
                self.set_status("Match ended", "#c8c8c8")
                self.detail.setText("Waiting for the next match")
                self.overlay.update(guide=[], guidePromotion="", guideBounds=[], boardFrame=[], evaluation=[],
                                    headline="Match ended", detail="Waiting for the next match")
                continue
            if match := re.fullmatch(r"HUD board: ((?:\d+ ){5}\d+)", line):
                geometry = [int(value) for value in match[1].split()]
                bounds, frame = geometry[:4], geometry[4:]
                self.overlay.update(guideBounds=bounds, boardFrame=frame)
                continue
            if match := re.fullmatch(
                r"Guide: ([a-h][1-8][a-h][1-8][qrbn]?) ((?:\d+ ){10}\d+)", line
            ):
                notation = match[1]
                geometry = [int(value) for value in match[2].split()]
                coords, bounds = geometry[:7], geometry[7:]
                promotion = {"q": "queen", "r": "rook", "b": "bishop", "n": "knight"}.get(notation[4:], "")
                instruction = f"{notation[:2]} → {notation[2:4]}"
                if promotion:
                    instruction += f" · Promote to {promotion}"
                self.set_status("Your move")
                self.detail.setText(f"Suggested move: {instruction}")
                self.update_move_hud(guide=coords, guidePromotion=promotion, guideBounds=bounds, boardFrame=coords[5:7],
                                     guideComment=self.guide_comment, threats=self.guide_threats,
                                     engineLine=self.guide_line, opponentReply=self.guide_reply,
                                     detail=f"Suggested: {instruction}")
                continue
            if line == "Guide resampling":
                self.set_status("Checking board", "#c8c8c8")
                promotion = self.overlay.state.get("guidePromotion")
                self.overlay.update(guide=[], headline="Checking board",
                                    detail=f"Promote to {promotion}" if promotion else "Reading the board for your next move")
                continue
            if line.startswith(("Error: Lost board:", "Error: Lost the board:", "Error: Lost board during promotion")):
                self.overlay.update(guide=[], guidePromotion="", guideBounds=[], boardFrame=[], evaluation=[],
                                    headline="Looking for the board", detail="Waiting for a readable board")
            if line == "Guide hidden":
                self.overlay.update(guide=[], guidePromotion="", detail="Checking your move")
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
                    self.update_timeline()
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
                self.overlay.update(headline=f"Playing as {side}", detail="Checking the board", whiteAtBottom=side == "White")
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
                promotion = self.overlay.state.get("guidePromotion")
                detail = f"Promote to {promotion}" if promotion else "Checking what changed"
                self.detail.setText(detail)
                self.overlay.update(detail=detail)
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
                self.overlay.update(guide=[], guidePromotion="", guideBounds=[], boardFrame=[], evaluation=[],
                                    headline="Reconnecting", detail="Looking for the board")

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
        if self.pending_mode:
            self.stop_bot()
            return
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
        if self.pending_mode:
            mode = self.pending_mode
            self.pending_mode = None
            self.select_mode(mode)
            self.start_bot(keep_history=True)

    def select_mode(self, mode: str) -> None:
        for button in self.modes.buttons():
            if button.property("mode") == mode:
                button.setChecked(True)
                break
        self.change_mode()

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
