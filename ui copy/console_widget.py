"""Docklight-inspired 8-bit communication console (HEX / ASCII / DEC / BIN) with quick TX bar."""

from __future__ import annotations

from datetime import datetime
from typing import List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.sequences import parse_sequence_bytes
from core.transport import DataFrame


def format_bytes(data: bytes, view_mode: str) -> str:
    """Format raw bytes in HEX, ASCII, DEC, BIN, or HEX+ASCII side-by-side."""
    mode = view_mode.upper()
    if mode == "HEX":
        return data.hex(" ").upper()
    if mode == "ASCII":
        return "".join(chr(b) if 32 <= b <= 126 else f"<{b:02X}>" for b in data)
    if mode == "DEC":
        return " ".join(f"{b:03d}" for b in data)
    if mode == "BIN":
        return " ".join(f"{b:08b}" for b in data)
    # Default: HEX + ASCII
    hex_part = data.hex(" ").upper()
    asc_part = "".join(chr(b) if 32 <= b <= 126 else "." for b in data)
    return f"{hex_part}   |  {asc_part}"


class ConsoleWidget(QWidget):
    """High-throughput batched live console supporting Docklight-style views and direct send."""

    send_requested = Signal(bytes)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._paused = False
        self._max_lines = 4000

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Top control bar
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Display:"))
        self.view_combo = QComboBox()
        self.view_combo.addItems(["HEX + ASCII", "HEX", "ASCII", "DEC", "BIN"])
        bar.addWidget(self.view_combo)

        self.ts_check = QCheckBox("Timestamps")
        self.ts_check.setChecked(True)
        bar.addWidget(self.ts_check)

        self.autoscroll_check = QCheckBox("Auto-Scroll")
        self.autoscroll_check.setChecked(True)
        bar.addWidget(self.autoscroll_check)

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter text / hex...")
        self.filter_edit.setMaximumWidth(200)
        bar.addWidget(self.filter_edit)

        bar.addStretch()

        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(self._toggle_pause)
        bar.addWidget(self.pause_btn)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear_console)
        bar.addWidget(self.clear_btn)
        layout.addLayout(bar)

        # Main terminal output (QPlainTextEdit with capped block count for constant O(1) memory)
        self.editor = QPlainTextEdit()
        self.editor.setReadOnly(True)
        self.editor.setMaximumBlockCount(self._max_lines)
        mono = QFont("JetBrains Mono, Consolas, Menlo, DejaVu Sans Mono, monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)
        self.editor.setFont(mono)
        layout.addWidget(self.editor, 1)

        # Quick Keyboard Console TX bar
        tx_bar = QHBoxLayout()
        self.tx_mode = QComboBox()
        self.tx_mode.addItems(["HEX", "ASCII"])
        self.tx_mode.setMaximumWidth(85)
        tx_bar.addWidget(self.tx_mode)

        self.tx_input = QLineEdit()
        self.tx_input.setPlaceholderText("Quick send (e.g. AA 55 01 02 or ASCII text) — press Enter")
        self.tx_input.returnPressed.connect(self._emit_quick_send)
        tx_bar.addWidget(self.tx_input, 1)

        self.append_crlf = QCheckBox("+CRLF")
        tx_bar.addWidget(self.append_crlf)

        self.send_btn = QPushButton("Send")
        self.send_btn.setProperty("accent", "primary")
        self.send_btn.clicked.connect(self._emit_quick_send)
        tx_bar.addWidget(self.send_btn)
        layout.addLayout(tx_bar)

    def _toggle_pause(self, checked: bool) -> None:
        self._paused = checked
        self.pause_btn.setText("Resume" if checked else "Pause")

    def clear_console(self) -> None:
        self.editor.clear()

    def append_frames(self, frames: List[DataFrame]) -> None:
        """Batch-append frames in one UI update cycle to maintain 60 FPS responsiveness."""
        if self._paused or not frames:
            return

        view_mode = self.view_combo.currentText()
        show_ts = self.ts_check.isChecked()
        flt = self.filter_edit.text().strip().lower()

        html_lines: List[str] = []
        color_map = {
            "TX": "#38BDF8",
            "RX": "#10B981",
            "CH1": "#10B981",
            "CH2": "#A78BFA",
            "SYS": "#F59E0B",
            "AI": "#F87171",
        }

        for fr in frames:
            if fr.direction in ("SYS", "AI"):
                body = fr.data.decode("utf-8", errors="replace")
            else:
                body = format_bytes(fr.data, view_mode)
            if flt and flt not in body.lower() and flt not in fr.direction.lower():
                continue

            ts_part = ""
            if show_ts:
                ts_str = datetime.fromtimestamp(fr.timestamp).strftime("%H:%M:%S.%f")[:-3]
                ts_part = f"<span style='color:#64748B;'>[{ts_str}]</span> "

            color = color_map.get(fr.direction, "#E2E8F0")
            safe_body = (
                body.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            badge = f"<b style='color:{color};'>[{fr.direction:3s}]</b>"
            size_tag = "" if fr.direction in ("SYS", "AI") else f" <span style='color:#64748B;'>({len(fr.data)}B)</span>"
            html_lines.append(f"{ts_part}{badge}{size_tag} <span style='color:{color};'>{safe_body}</span>")

        if not html_lines:
            return

        self.editor.appendHtml("<br>".join(html_lines))
        if self.autoscroll_check.isChecked():
            cursor = self.editor.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.editor.setTextCursor(cursor)

    def _emit_quick_send(self) -> None:
        raw_text = self.tx_input.text()
        if not raw_text:
            return
        try:
            payload = parse_sequence_bytes(raw_text, self.tx_mode.currentText())
            if self.append_crlf.isChecked():
                payload += b"\r\n"
            if payload:
                self.send_requested.emit(payload)
        except Exception as exc:
            self.append_frames(
                [DataFrame(datetime.now().timestamp(), "SYS", f"Invalid {self.tx_mode.currentText()} input: {exc}".encode())]
            )
