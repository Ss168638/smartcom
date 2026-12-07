"""AI Anomaly Diagnostics Panel for the bundled pre-trained AnomalyNet + live ML engine."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.ai_engine import AIAnalysisResult, SmartComAIEngine


class AIPanelWidget(QWidget):
    """Displays real-time AI inference status, sensitivity controls, and detected data issues."""

    sensitivity_changed = Signal(float)
    reset_baseline_requested = Signal()

    def __init__(self, ai_engine: SmartComAIEngine, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._engine = ai_engine
        self._max_rows = 500
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        bar = QHBoxLayout()
        init_state = "READY (Pre-trained Loaded)" if self._engine.has_pretrained_model else "CALIBRATING"
        self.status_lbl = QLabel(f"Model: {self._engine.engine_backend_name} | State: {init_state}")
        self.status_lbl.setStyleSheet("color:#38BDF8; font-weight:600;")
        bar.addWidget(self.status_lbl)
        bar.addStretch()

        bar.addWidget(QLabel("Sensitivity:"))
        self.sens_spin = QDoubleSpinBox()
        self.sens_spin.setRange(0.01, 0.25)
        self.sens_spin.setSingleStep(0.01)
        self.sens_spin.setValue(0.05)
        self.sens_spin.setToolTip("Anomaly sensitivity ratio (higher = tighter threshold)")
        self.sens_spin.valueChanged.connect(self.sensitivity_changed.emit)
        bar.addWidget(self.sens_spin)

        reset_btn = QPushButton("Retrain Baseline")
        reset_btn.setProperty("accent", "primary")
        reset_btn.clicked.connect(self._on_reset)
        bar.addWidget(reset_btn)

        save_btn = QPushButton("Save Model")
        save_btn.clicked.connect(self._save_model)
        bar.addWidget(save_btn)

        load_btn = QPushButton("Load Model")
        load_btn.clicked.connect(self._load_model)
        bar.addWidget(load_btn)

        clear_btn = QPushButton("Clear Alerts")
        clear_btn.clicked.connect(lambda: self.table.setRowCount(0))
        bar.addWidget(clear_btn)
        root.addLayout(bar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Time", "Severity", "Score", "Len", "Detected Issue / Inference"])
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 95)
        self.table.setColumnWidth(1, 85)
        self.table.setColumnWidth(2, 70)
        self.table.setColumnWidth(3, 55)
        root.addWidget(self.table, 1)

    def handle_result(self, res: AIAnalysisResult) -> None:
        self.status_lbl.setText(f"Model: {self._engine.engine_backend_name} | State: {res.model_state}")
        if not res.is_anomaly:
            return

        if self.table.rowCount() >= self._max_rows:
            self.table.removeRow(self.table.rowCount() - 1)

        self.table.insertRow(0)
        ts_str = datetime.fromtimestamp(res.timestamp).strftime("%H:%M:%S.%f")[:-3]
        sev_item = QTableWidgetItem(res.severity)
        if res.severity == "CRITICAL":
            sev_item.setForeground(QColor("#F87171"))
        elif res.severity == "WARNING":
            sev_item.setForeground(QColor("#FBBF24"))
        else:
            sev_item.setForeground(QColor("#38BDF8"))

        self.table.setItem(0, 0, QTableWidgetItem(ts_str))
        self.table.setItem(0, 1, sev_item)
        self.table.setItem(0, 2, QTableWidgetItem(f"{res.anomaly_score:.3f}"))
        self.table.setItem(0, 3, QTableWidgetItem(f"{res.packet_len} B"))
        self.table.setItem(0, 4, QTableWidgetItem(" ; ".join(res.issues)))

    def _on_reset(self) -> None:
        self.reset_baseline_requested.emit()
        state = "READY (Pre-trained Loaded)" if self._engine.has_pretrained_model else "CALIBRATING"
        self.status_lbl.setText(f"Model: {self._engine.engine_backend_name} | State: {state}")

    def _save_model(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save AI Baseline Model", "smartcom_ai.pkl", "Model Files (*.pkl)")
        if path:
            self._engine.save_model(Path(path))

    def _load_model(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Load AI Model", "", "SmartCom Models (*.npz *.pkl)"
        )
        if path:
            ok = self._engine.load_model(Path(path))
            if ok:
                self.status_lbl.setText(f"Model: {self._engine.engine_backend_name} | State: LOADED")
