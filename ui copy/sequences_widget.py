"""Docklight-style Send Sequences and Receive Sequences (with auto-reply) widget."""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.sequences import ReceiveSequence, SendSequence


class SequencesWidget(QWidget):
    """Manages reusable Send Sequences and Receive Sequence pattern triggers."""

    send_sequence_bytes = Signal(bytes, str)  # (payload, sequence_name)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.send_sequences: List[SendSequence] = [
            SendSequence("Ping / Sync", "AA 55 01 00 00", "HEX", comment="Basic status poll"),
            SendSequence("Request Telemetry", "AA 55 01 10 01", "HEX", comment="Request UAV telemetry frame"),
            SendSequence("ASCII Status", "STATUS\\r\\n", "ASCII", comment="Text status query"),
        ]
        self.receive_sequences: List[ReceiveSequence] = [
            ReceiveSequence("UAV Sync Header", "AA 55 ?? ??", "HEX", enabled=True, comment="Matches any AA 55 frame"),
            ReceiveSequence("Error Flag", "ERR", "ASCII", enabled=True, comment="Detects ASCII ERR token"),
        ]
        self._build_ui()
        self._refresh_tables()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        splitter = QSplitter()
        splitter.setOrientation(splitter.orientation().Vertical)

        # --- Send Sequences Group ---
        send_grp = QGroupBox("Send Sequences (One-Click Transmit)")
        s_lay = QVBoxLayout(send_grp)

        s_form = QHBoxLayout()
        self.s_name = QLineEdit()
        self.s_name.setPlaceholderText("Sequence Name")
        self.s_mode = QComboBox()
        self.s_mode.addItems(["HEX", "ASCII"])
        self.s_data = QLineEdit()
        self.s_data.setPlaceholderText("e.g. AA 55 01 02 or HELLO\\r\\n")
        s_add = QPushButton("+ Add")
        s_add.setProperty("accent", "primary")
        s_add.clicked.connect(self._add_send_seq)
        s_del = QPushButton("Delete")
        s_del.clicked.connect(self._del_send_seq)

        s_form.addWidget(self.s_name, 1)
        s_form.addWidget(self.s_mode)
        s_form.addWidget(self.s_data, 2)
        s_form.addWidget(s_add)
        s_form.addWidget(s_del)
        s_lay.addLayout(s_form)

        self.send_table = QTableWidget(0, 4)
        self.send_table.setHorizontalHeaderLabels(["Action", "Name", "Mode", "Data"])
        self.send_table.setAlternatingRowColors(True)
        self.send_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.send_table.horizontalHeader().setStretchLastSection(True)
        self.send_table.setColumnWidth(0, 75)
        self.send_table.setColumnWidth(1, 150)
        self.send_table.setColumnWidth(2, 65)
        s_lay.addWidget(self.send_table)
        splitter.addWidget(send_grp)

        # --- Receive Sequences Group ---
        recv_grp = QGroupBox("Receive Sequences (Wildcard Detection & Auto-Reply)")
        r_lay = QVBoxLayout(recv_grp)

        r_form = QHBoxLayout()
        self.r_name = QLineEdit()
        self.r_name.setPlaceholderText("Trigger Name")
        self.r_mode = QComboBox()
        self.r_mode.addItems(["HEX", "ASCII"])
        self.r_pat = QLineEdit()
        self.r_pat.setPlaceholderText("Pattern (use ?? wildcard in HEX, ? in ASCII)")
        self.r_reply = QLineEdit()
        self.r_reply.setPlaceholderText("Auto-reply Send Seq name (optional)")
        r_add = QPushButton("+ Add")
        r_add.setProperty("accent", "success")
        r_add.clicked.connect(self._add_recv_seq)
        r_del = QPushButton("Delete")
        r_del.clicked.connect(self._del_recv_seq)

        r_form.addWidget(self.r_name, 1)
        r_form.addWidget(self.r_mode)
        r_form.addWidget(self.r_pat, 2)
        r_form.addWidget(self.r_reply, 1)
        r_form.addWidget(r_add)
        r_form.addWidget(r_del)
        r_lay.addLayout(r_form)

        self.recv_table = QTableWidget(0, 5)
        self.recv_table.setHorizontalHeaderLabels(["Name", "Mode", "Pattern", "Auto-Reply", "Hits"])
        self.recv_table.setAlternatingRowColors(True)
        self.recv_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.recv_table.horizontalHeader().setStretchLastSection(True)
        self.recv_table.setColumnWidth(0, 145)
        self.recv_table.setColumnWidth(1, 60)
        self.recv_table.setColumnWidth(2, 180)
        self.recv_table.setColumnWidth(3, 130)
        r_lay.addWidget(self.recv_table)
        splitter.addWidget(recv_grp)

        layout.addWidget(splitter)

    def add_send_sequence_from_bytes(self, name: str, data: bytes) -> None:
        self.send_sequences.append(SendSequence(name=name, data_str=data.hex(" ").upper(), mode="HEX"))
        self._refresh_tables()

    def _add_send_seq(self) -> None:
        name = self.s_name.text().strip() or f"Seq_{len(self.send_sequences) + 1}"
        data_str = self.s_data.text().strip()
        if not data_str:
            return
        self.send_sequences.append(SendSequence(name=name, data_str=data_str, mode=self.s_mode.currentText()))
        self.s_name.clear()
        self.s_data.clear()
        self._refresh_tables()

    def _del_send_seq(self) -> None:
        row = self.send_table.currentRow()
        if 0 <= row < len(self.send_sequences):
            self.send_sequences.pop(row)
            self._refresh_tables()

    def _add_recv_seq(self) -> None:
        name = self.r_name.text().strip() or f"Trigger_{len(self.receive_sequences) + 1}"
        pat = self.r_pat.text().strip()
        if not pat:
            return
        self.receive_sequences.append(
            ReceiveSequence(
                name=name,
                pattern_str=pat,
                mode=self.r_mode.currentText(),
                auto_reply_sequence=self.r_reply.text().strip(),
            )
        )
        self.r_name.clear()
        self.r_pat.clear()
        self.r_reply.clear()
        self._refresh_tables()

    def _del_recv_seq(self) -> None:
        row = self.recv_table.currentRow()
        if 0 <= row < len(self.receive_sequences):
            self.receive_sequences.pop(row)
            self._refresh_tables()

    def _trigger_send(self, index: int) -> None:
        if 0 <= index < len(self.send_sequences):
            seq = self.send_sequences[index]
            try:
                payload = seq.to_bytes()
                if payload:
                    self.send_sequence_bytes.emit(payload, seq.name)
            except Exception:
                pass

    def evaluate_incoming(self, data: bytes) -> List[str]:
        """Check incoming bytes against Receive Sequences and trigger auto-replies if configured."""
        matched_names: List[str] = []
        updated = False
        for idx, rseq in enumerate(self.receive_sequences):
            if rseq.matches(data):
                rseq.hit_count += 1
                matched_names.append(rseq.name)
                updated = True
                if idx < self.recv_table.rowCount():
                    item = self.recv_table.item(idx, 4)
                    if item:
                        item.setText(str(rseq.hit_count))
                if rseq.auto_reply_sequence:
                    reply = self._find_send_by_name(rseq.auto_reply_sequence)
                    if reply:
                        try:
                            payload = reply.to_bytes()
                            if payload:
                                self.send_sequence_bytes.emit(payload, f"Auto-Reply: {reply.name}")
                        except Exception:
                            pass
        if updated and self.recv_table.rowCount() != len(self.receive_sequences):
            self._refresh_tables()
        return matched_names

    def _find_send_by_name(self, name: str) -> Optional[SendSequence]:
        low = name.strip().lower()
        for seq in self.send_sequences:
            if seq.name.strip().lower() == low:
                return seq
        return None

    def _refresh_tables(self) -> None:
        self.send_table.setRowCount(len(self.send_sequences))
        for i, seq in enumerate(self.send_sequences):
            btn = QPushButton("Send")
            btn.setProperty("accent", "primary")
            btn.clicked.connect(lambda _chk=False, idx=i: self._trigger_send(idx))
            self.send_table.setCellWidget(i, 0, btn)
            self.send_table.setItem(i, 1, QTableWidgetItem(seq.name))
            self.send_table.setItem(i, 2, QTableWidgetItem(seq.mode))
            self.send_table.setItem(i, 3, QTableWidgetItem(seq.data_str))

        self.recv_table.setRowCount(len(self.receive_sequences))
        for i, rseq in enumerate(self.receive_sequences):
            self.recv_table.setItem(i, 0, QTableWidgetItem(rseq.name))
            self.recv_table.setItem(i, 1, QTableWidgetItem(rseq.mode))
            self.recv_table.setItem(i, 2, QTableWidgetItem(rseq.pattern_str))
            self.recv_table.setItem(i, 3, QTableWidgetItem(rseq.auto_reply_sequence))
            self.recv_table.setItem(i, 4, QTableWidgetItem(str(rseq.hit_count)))

    def export_data(self) -> dict:
        return {
            "send_sequences": [s.to_dict() for s in self.send_sequences],
            "receive_sequences": [r.to_dict() for r in self.receive_sequences],
        }

    def import_data(self, data: dict) -> None:
        self.send_sequences = [SendSequence.from_dict(s) for s in data.get("send_sequences", [])]
        self.receive_sequences = [ReceiveSequence.from_dict(r) for r in data.get("receive_sequences", [])]
        self._refresh_tables()
