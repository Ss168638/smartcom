"""Tabular Custom Packet Builder with Heartbeat Counter and Byte-Range Checksum Engine.

Uses vertically stacked configuration groups and a fixed-height read-only preview
field so periodic transmission never enlarges the window beyond the screen.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.checksum import CHECKSUM_SPECS, ChecksumConfig
from core.packet_builder import FIELD_ROLES, FIELD_TYPES, HeartbeatConfig, PacketField, PacketTemplate


class PacketEditorWidget(QWidget):
    """Tabular packet designer with auto-incrementing heartbeat and flexible checksums."""

    send_packet_requested = Signal(bytes)
    save_sequence_requested = Signal(str, bytes)
    template_updated = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._template = PacketTemplate.create_default_uav_template()
        self._suppress_sync = False

        self._periodic_timer = QTimer(self)
        self._periodic_timer.timeout.connect(self._send_once)

        self._build_ui()
        self.load_template(self._template)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Header row: Packet Name + Row Controls
        top = QHBoxLayout()
        top.addWidget(QLabel("Packet Name:"))
        self.name_edit = QLineEdit(self._template.name)
        top.addWidget(self.name_edit, 1)

        add_btn = QPushButton("+ Add Field")
        add_btn.clicked.connect(self._add_field_row)
        top.addWidget(add_btn)

        del_btn = QPushButton("Remove")
        del_btn.clicked.connect(self._remove_selected_row)
        top.addWidget(del_btn)

        up_btn = QPushButton("Up")
        up_btn.clicked.connect(lambda: self._move_row(-1))
        top.addWidget(up_btn)

        dn_btn = QPushButton("Down")
        dn_btn.clicked.connect(lambda: self._move_row(1))
        top.addWidget(dn_btn)
        root.addLayout(top)

        # Tabular Packet Structure
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Offset", "Len", "Field Name", "Role", "Type", "Endian", "Value"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 52)
        self.table.setColumnWidth(1, 44)
        self.table.setColumnWidth(2, 130)
        self.table.setColumnWidth(3, 95)
        self.table.setColumnWidth(4, 88)
        self.table.setColumnWidth(5, 72)
        self.table.itemChanged.connect(self._on_table_changed)
        root.addWidget(self.table, 1)

        # Heartbeat Counter Group (stacked vertically to keep minimum width compact)
        hb_group = QGroupBox("Heartbeat Counter")
        hb_layout = QHBoxLayout(hb_group)
        hb_layout.setContentsMargins(8, 6, 8, 6)
        hb_layout.setSpacing(6)

        self.hb_enable = QCheckBox("Enable")
        self.hb_enable.setChecked(True)
        self.hb_enable.toggled.connect(self._refresh_preview)
        hb_layout.addWidget(self.hb_enable)

        hb_layout.addWidget(QLabel("Start:"))
        self.hb_start = QSpinBox()
        self.hb_start.setRange(0, 65535)
        self.hb_start.setMaximumWidth(76)
        self.hb_start.valueChanged.connect(self._refresh_preview)
        hb_layout.addWidget(self.hb_start)

        hb_layout.addWidget(QLabel("Step:"))
        self.hb_step = QSpinBox()
        self.hb_step.setRange(1, 255)
        self.hb_step.setValue(1)
        self.hb_step.setMaximumWidth(64)
        hb_layout.addWidget(self.hb_step)

        hb_layout.addWidget(QLabel("Max:"))
        self.hb_max = QSpinBox()
        self.hb_max.setRange(1, 2147483647)
        self.hb_max.setValue(255)
        self.hb_max.setMaximumWidth(95)
        hb_layout.addWidget(self.hb_max)

        self.hb_val_lbl = QLabel("Cur: 0")
        self.hb_val_lbl.setFixedWidth(74)
        self.hb_val_lbl.setStyleSheet("color:#38BDF8;font-weight:bold;")
        hb_layout.addWidget(self.hb_val_lbl)

        hb_reset = QPushButton("Reset")
        hb_reset.clicked.connect(self._reset_heartbeat)
        hb_layout.addWidget(hb_reset)
        hb_layout.addStretch()
        root.addWidget(hb_group)

        # Checksum Configuration Group (own row so window never over-expands)
        cs_group = QGroupBox("Checksum Configuration (Start -> End -> Store Byte)")
        cs_layout = QHBoxLayout(cs_group)
        cs_layout.setContentsMargins(8, 6, 8, 6)
        cs_layout.setSpacing(6)

        self.cs_enable = QCheckBox("Enable")
        self.cs_enable.setChecked(True)
        self.cs_enable.toggled.connect(self._refresh_preview)
        cs_layout.addWidget(self.cs_enable)

        self.cs_algo = QComboBox()
        self.cs_algo.addItems(list(CHECKSUM_SPECS.keys()))
        self.cs_algo.setCurrentText("CRC-16/MODBUS")
        self.cs_algo.setMaximumWidth(165)
        self.cs_algo.currentTextChanged.connect(self._refresh_preview)
        cs_layout.addWidget(self.cs_algo)

        cs_layout.addWidget(QLabel("From:"))
        self.cs_start = QSpinBox()
        self.cs_start.setRange(-256, 4096)
        self.cs_start.setValue(0)
        self.cs_start.setMaximumWidth(68)
        self.cs_start.setToolTip("Start byte index (0-based, negative counts from end)")
        self.cs_start.valueChanged.connect(self._refresh_preview)
        cs_layout.addWidget(self.cs_start)

        cs_layout.addWidget(QLabel("To:"))
        self.cs_end = QSpinBox()
        self.cs_end.setRange(-256, 4096)
        self.cs_end.setValue(7)
        self.cs_end.setMaximumWidth(68)
        self.cs_end.setToolTip("Inclusive end byte index (0-based, negative counts from end)")
        self.cs_end.valueChanged.connect(self._refresh_preview)
        cs_layout.addWidget(self.cs_end)

        cs_layout.addWidget(QLabel("Store @:"))
        self.cs_store = QSpinBox()
        self.cs_store.setRange(-256, 4096)
        self.cs_store.setValue(8)
        self.cs_store.setMaximumWidth(68)
        self.cs_store.setToolTip("Byte offset where computed checksum bytes are written")
        self.cs_store.valueChanged.connect(self._refresh_preview)
        cs_layout.addWidget(self.cs_store)

        self.cs_endian = QComboBox()
        self.cs_endian.addItems(["little", "big"])
        self.cs_endian.setMaximumWidth(75)
        self.cs_endian.currentTextChanged.connect(self._refresh_preview)
        cs_layout.addWidget(self.cs_endian)
        cs_layout.addStretch()
        root.addWidget(cs_group)

        # Live Packet Preview & Action Bar (read-only QLineEdit never expands window width!)
        preview_box = QGroupBox("Live Assembled Packet Preview (HEX)")
        pv_layout = QVBoxLayout(preview_box)
        pv_layout.setContentsMargins(8, 6, 8, 6)
        pv_layout.setSpacing(6)

        self.preview_edit = QLineEdit("")
        self.preview_edit.setReadOnly(True)
        self.preview_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        mono = QFont("JetBrains Mono, Consolas, Menlo, monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)
        self.preview_edit.setFont(mono)
        self.preview_edit.setStyleSheet("color:#10B981; background-color:#070B14; padding:5px;")
        pv_layout.addWidget(self.preview_edit)

        actions = QHBoxLayout()
        self.send_once_btn = QPushButton("Send Packet Now")
        self.send_once_btn.setProperty("accent", "primary")
        self.send_once_btn.clicked.connect(self._send_once)
        actions.addWidget(self.send_once_btn)

        actions.addWidget(QLabel("Period (ms):"))
        self.period_spin = QSpinBox()
        self.period_spin.setRange(20, 60000)
        self.period_spin.setValue(250)
        self.period_spin.setMaximumWidth(80)
        actions.addWidget(self.period_spin)

        self.periodic_btn = QPushButton("Start Periodic TX")
        self.periodic_btn.setCheckable(True)
        self.periodic_btn.setFixedWidth(140)
        self.periodic_btn.setProperty("accent", "success")
        self.periodic_btn.toggled.connect(self._toggle_periodic)
        actions.addWidget(self.periodic_btn)

        self.save_seq_btn = QPushButton("Save Sequence")
        self.save_seq_btn.clicked.connect(self._save_as_sequence)
        actions.addWidget(self.save_seq_btn)

        actions.addStretch()
        self.total_len_lbl = QLabel("Total: 0 B")
        self.total_len_lbl.setFixedWidth(84)
        self.total_len_lbl.setStyleSheet("color:#94A3B8; font-weight:bold;")
        actions.addWidget(self.total_len_lbl)
        pv_layout.addLayout(actions)
        root.addWidget(preview_box)

    def load_template(self, tmpl: PacketTemplate) -> None:
        self._suppress_sync = True
        self._template = tmpl
        self.name_edit.setText(tmpl.name)

        self.table.setRowCount(0)
        for fld in tmpl.fields:
            self._insert_field_row(fld)

        self.hb_enable.setChecked(tmpl.heartbeat.enabled)
        self.hb_start.setValue(tmpl.heartbeat.start_value)
        self.hb_step.setValue(tmpl.heartbeat.step)
        self.hb_max.setValue(tmpl.heartbeat.max_value)

        self.cs_enable.setChecked(tmpl.checksum.enabled)
        self.cs_algo.setCurrentText(tmpl.checksum.algorithm)
        self.cs_start.setValue(tmpl.checksum.start_byte)
        self.cs_end.setValue(tmpl.checksum.end_byte)
        self.cs_store.setValue(tmpl.checksum.store_byte)
        self.cs_endian.setCurrentText(tmpl.checksum.endianness)

        self._suppress_sync = False
        self._refresh_preview()

    def _insert_field_row(self, fld: PacketField) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)

        off_item = QTableWidgetItem("0")
        off_item.setFlags(off_item.flags() & ~off_item.flags().ItemIsEditable)
        len_item = QTableWidgetItem("0")
        len_item.setFlags(len_item.flags() & ~len_item.flags().ItemIsEditable)
        self.table.setItem(row, 0, off_item)
        self.table.setItem(row, 1, len_item)
        self.table.setItem(row, 2, QTableWidgetItem(fld.name))

        role_cb = QComboBox()
        role_cb.addItems(FIELD_ROLES)
        role_cb.setCurrentText(fld.role)
        role_cb.currentTextChanged.connect(self._refresh_preview)
        self.table.setCellWidget(row, 3, role_cb)

        type_cb = QComboBox()
        type_cb.addItems(FIELD_TYPES)
        type_cb.setCurrentText(fld.field_type)
        type_cb.currentTextChanged.connect(self._refresh_preview)
        self.table.setCellWidget(row, 4, type_cb)

        end_cb = QComboBox()
        end_cb.addItems(["little", "big"])
        end_cb.setCurrentText(fld.endianness)
        end_cb.currentTextChanged.connect(self._refresh_preview)
        self.table.setCellWidget(row, 5, end_cb)

        self.table.setItem(row, 6, QTableWidgetItem(fld.value))

    def _add_field_row(self) -> None:
        self._suppress_sync = True
        self._insert_field_row(PacketField(f"Field_{self.table.rowCount()}", "Payload", "UINT8", "little", "0"))
        self._suppress_sync = False
        self._refresh_preview()

    def _remove_selected_row(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self._refresh_preview()

    def _move_row(self, delta: int) -> None:
        row = self.table.currentRow()
        target = row + delta
        if row < 0 or target < 0 or target >= self.table.rowCount():
            return
        tmpl = self.get_template()
        tmpl.fields[row], tmpl.fields[target] = tmpl.fields[target], tmpl.fields[row]
        self.load_template(tmpl)
        self.table.selectRow(target)

    def _on_table_changed(self, _item: QTableWidgetItem) -> None:
        if not self._suppress_sync:
            self._refresh_preview()

    def get_template(self) -> PacketTemplate:
        fields = []
        for r in range(self.table.rowCount()):
            name_item = self.table.item(r, 2)
            val_item = self.table.item(r, 6)
            role_cb = self.table.cellWidget(r, 3)
            type_cb = self.table.cellWidget(r, 4)
            end_cb = self.table.cellWidget(r, 5)
            fields.append(
                PacketField(
                    name=name_item.text() if name_item else f"Field_{r}",
                    role=role_cb.currentText() if isinstance(role_cb, QComboBox) else "Payload",
                    field_type=type_cb.currentText() if isinstance(type_cb, QComboBox) else "UINT8",
                    endianness=end_cb.currentText() if isinstance(end_cb, QComboBox) else "little",
                    value=val_item.text() if val_item else "0",
                )
            )

        hb = HeartbeatConfig(
            enabled=self.hb_enable.isChecked(),
            current_value=self._template.heartbeat.current_value,
            start_value=self.hb_start.value(),
            step=self.hb_step.value(),
            max_value=self.hb_max.value(),
            auto_increment=True,
        )
        cs = ChecksumConfig(
            enabled=self.cs_enable.isChecked(),
            algorithm=self.cs_algo.currentText(),
            start_byte=self.cs_start.value(),
            end_byte=self.cs_end.value(),
            store_byte=self.cs_store.value(),
            endianness=self.cs_endian.currentText(),
        )
        self._template = PacketTemplate(
            name=self.name_edit.text().strip() or "Custom Packet",
            fields=fields,
            heartbeat=hb,
            checksum=cs,
        )
        return self._template

    def _refresh_preview(self) -> None:
        if self._suppress_sync:
            return
        tmpl = self.get_template()
        self._suppress_sync = True
        offset = 0
        for r, fld in enumerate(tmpl.fields):
            length = fld.byte_length()
            if self.table.item(r, 0):
                self.table.item(r, 0).setText(str(offset))
            if self.table.item(r, 1):
                self.table.item(r, 1).setText(str(length))
            offset += length
        self._suppress_sync = False

        try:
            raw = tmpl.build_packet(advance_heartbeat=False)
            indexed = " ".join(f"[{i:02d}]:{b:02X}" for i, b in enumerate(raw))
            self.preview_edit.setText(indexed if indexed else "(empty packet)")
            self.total_len_lbl.setText(f"Total: {len(raw)} B")
            self.hb_val_lbl.setText(f"Cur: {tmpl.heartbeat.current_value}")
            self.template_updated.emit(tmpl)
        except Exception as exc:
            self.preview_edit.setText(f"Encoding error: {exc}")

    def _reset_heartbeat(self) -> None:
        self._template.heartbeat.start_value = self.hb_start.value()
        self._template.heartbeat.reset()
        self._refresh_preview()

    def _send_once(self) -> None:
        tmpl = self.get_template()
        try:
            payload = tmpl.build_packet(advance_heartbeat=True)
            self.hb_val_lbl.setText(f"Cur: {tmpl.heartbeat.current_value}")
            self.send_packet_requested.emit(payload)
            indexed = " ".join(f"[{i:02d}]:{b:02X}" for i, b in enumerate(payload))
            self.preview_edit.setText(indexed)
        except Exception as exc:
            self.preview_edit.setText(f"Send error: {exc}")

    def _toggle_periodic(self, active: bool) -> None:
        if active:
            self._periodic_timer.start(self.period_spin.value())
            self.periodic_btn.setText("Stop Periodic TX")
            self.periodic_btn.setProperty("accent", "danger")
        else:
            self._periodic_timer.stop()
            self.periodic_btn.setText("Start Periodic TX")
            self.periodic_btn.setProperty("accent", "success")
        self.periodic_btn.style().unpolish(self.periodic_btn)
        self.periodic_btn.style().polish(self.periodic_btn)

    def stop_periodic(self) -> None:
        if self.periodic_btn.isChecked():
            self.periodic_btn.setChecked(False)

    def _save_as_sequence(self) -> None:
        tmpl = self.get_template()
        try:
            raw = tmpl.build_packet(advance_heartbeat=False)
            self.save_sequence_requested.emit(tmpl.name, raw)
        except Exception:
            pass
