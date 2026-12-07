"""SmartCom Main Window orchestrating transport I/O, batched UI updates, AI engine, and logging."""

from __future__ import annotations

import json
import queue
import time
from pathlib import Path
from typing import List

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from core.ai_engine import AIAnalysisResult, SmartComAIEngine
from core.logger import DataLogger
from core.packet_builder import PacketTemplate
from core.transport import DataFrame, TransportConfig, TransportManager, list_serial_ports
from ui.ai_panel_widget import AIPanelWidget
from ui.console_widget import ConsoleWidget
from ui.dashboard_widget import DashboardWidget
from ui.help_dialog import HelpDialog
from ui.packet_editor_widget import PacketEditorWidget
from ui.sequences_widget import SequencesWidget
from ui.theme import DARK_STYLESHEET, LIGHT_STYLESHEET, load_dpi_aware_svg_icon, render_svg_pixmap


class MainWindow(QMainWindow):
    """Main application window for SmartCom."""

    def __init__(self, app_root: Path) -> None:
        super().__init__()
        self._app_root = app_root
        self._icon_path = app_root / "assets" / "uav_icon.svg"
        self._docs_path = app_root / "docs" / "manual.html"
        self._dark_mode = True
        self._log_dir = Path.home() / "SmartCom_Logs"

        # Thread-safe queues for zero-stall batched UI rendering
        self._frame_queue: "queue.Queue[DataFrame]" = queue.Queue(maxsize=8192)
        self._ai_queue: "queue.Queue[AIAnalysisResult]" = queue.Queue(maxsize=4096)
        self._status_queue: "queue.Queue[tuple[bool, str]]" = queue.Queue(maxsize=64)

        # Core engines
        self.logger = DataLogger()
        self.ai_engine = SmartComAIEngine(
            baseline_samples=40,
            contamination=0.05,
            on_result=self._on_ai_result_bg,
            pretrained_model_path=app_root / "models" / "smartcom_anomaly_net.npz",
        )
        self.ai_engine.start_worker()
        self.transport = TransportManager(
            on_frame=self._on_frame_bg,
            on_status=self._on_status_bg,
        )

        self.setWindowTitle("SmartCom — Intelligent Serial & Network Protocol Analyzer")
        self.setWindowIcon(load_dpi_aware_svg_icon(self._icon_path))
        self.setMinimumSize(860, 560)

        self._build_menus()
        self._build_toolbar()
        self._build_central()
        self._build_statusbar()
        self._fit_to_screen()

        # Sync initial packet template rules to AI engine
        self._on_packet_template_updated(self.packet_editor.get_template())

        # Batched UI flush timer (30 Hz) keeps UI silky smooth under heavy traffic
        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(33)
        self._ui_timer.timeout.connect(self._flush_queues)
        self._ui_timer.start()

        # Dashboard refresh timer (4 Hz)
        self._dash_timer = QTimer(self)
        self._dash_timer.setInterval(250)
        self._dash_timer.timeout.connect(self.dashboard.refresh_ui)
        self._dash_timer.start()

        self._refresh_serial_ports()

    def _fit_to_screen(self) -> None:
        """Clamp initial window size safely within the primary monitor's available geometry."""
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w = min(1260, max(880, avail.width() - 60))
            h = min(780, max(580, avail.height() - 80))
            self.resize(w, h)
        else:
            self.resize(1200, 740)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_menus(self) -> None:
        mb = self.menuBar()

        file_menu = mb.addMenu("&File")
        save_proj = QAction("Save Project (.smartcom.json)...", self)
        save_proj.setShortcut(QKeySequence.StandardKey.Save)
        save_proj.triggered.connect(self._save_project)
        file_menu.addAction(save_proj)

        load_proj = QAction("Load Project...", self)
        load_proj.setShortcut(QKeySequence.StandardKey.Open)
        load_proj.triggered.connect(self._load_project)
        file_menu.addAction(load_proj)

        file_menu.addSeparator()
        choose_log = QAction("Choose Log Directory...", self)
        choose_log.triggered.connect(self._choose_log_dir)
        file_menu.addAction(choose_log)

        file_menu.addSeparator()
        exit_act = QAction("Exit", self)
        exit_act.setShortcut(QKeySequence.StandardKey.Quit)
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        view_menu = mb.addMenu("&View")
        self.theme_act = QAction("Switch to Light Theme", self)
        self.theme_act.triggered.connect(self._toggle_theme)
        view_menu.addAction(self.theme_act)

        help_menu = mb.addMenu("&Help")
        docs_act = QAction("SmartCom Documentation", self)
        docs_act.setShortcut(QKeySequence("F1"))
        docs_act.triggered.connect(self._open_help)
        help_menu.addAction(docs_act)

        about_act = QAction("About SmartCom", self)
        about_act.triggered.connect(self._show_about)
        help_menu.addAction(about_act)

    def _build_toolbar(self) -> None:
        tb = QToolBar("Connection & Logging")
        tb.setMovable(False)
        self.addToolBar(tb)

        # Brand badge with DPI-scaled SVG UAV icon
        brand = QLabel()
        brand.setPixmap(render_svg_pixmap(self._icon_path, 26, dpr=self.devicePixelRatioF() or 2.0))
        brand.setToolTip("SmartCom UAV Protocol Analyzer")
        tb.addWidget(brand)

        title = QLabel(" SmartCom ")
        title.setStyleSheet("font-weight:700; font-size:14px; color:#38BDF8;")
        tb.addWidget(title)

        # Transport selector
        self.transport_combo = QComboBox()
        self.transport_combo.addItems(["Serial", "TCP Client", "TCP Server", "UDP"])
        self.transport_combo.currentIndexChanged.connect(self._on_transport_type_changed)
        tb.addWidget(self.transport_combo)

        # Stacked config controls (Serial vs Network)
        self.conn_stack = QStackedWidget()
        self.conn_stack.setMaximumHeight(34)
        self.conn_stack.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        # Page 0: Serial
        ser_w = QWidget()
        ser_lay = QHBoxLayout(ser_w)
        ser_lay.setContentsMargins(2, 0, 2, 0)
        ser_lay.setSpacing(4)
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(120)
        self.port_combo.setMaximumWidth(200)
        ser_lay.addWidget(self.port_combo)

        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self._refresh_serial_ports)
        ser_lay.addWidget(ref_btn)

        self.baud_combo = QComboBox()
        self.baud_combo.setEditable(True)
        self.baud_combo.setMaximumWidth(95)
        self.baud_combo.addItems(["9600", "19200", "38400", "57600", "115200", "230400", "460800", "921600"])
        self.baud_combo.setCurrentText("115200")
        ser_lay.addWidget(self.baud_combo)

        self.parity_combo = QComboBox()
        self.parity_combo.setMaximumWidth(65)
        self.parity_combo.addItems(["8N1", "8E1", "8O1", "8N2"])
        ser_lay.addWidget(self.parity_combo)
        self.conn_stack.addWidget(ser_w)

        # Page 1: TCP / UDP
        net_w = QWidget()
        net_lay = QHBoxLayout(net_w)
        net_lay.setContentsMargins(2, 0, 2, 0)
        net_lay.setSpacing(4)
        net_lay.addWidget(QLabel("Host:"))
        self.host_edit = QLineEdit("127.0.0.1")
        self.host_edit.setMaximumWidth(115)
        net_lay.addWidget(self.host_edit)
        net_lay.addWidget(QLabel("Port:"))
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(5000)
        self.port_spin.setMaximumWidth(75)
        net_lay.addWidget(self.port_spin)
        net_lay.addWidget(QLabel("Local:"))
        self.local_udp_spin = QSpinBox()
        self.local_udp_spin.setRange(1, 65535)
        self.local_udp_spin.setValue(5001)
        self.local_udp_spin.setMaximumWidth(75)
        net_lay.addWidget(self.local_udp_spin)
        self.conn_stack.addWidget(net_w)

        tb.addWidget(self.conn_stack)

        # Connect / Disconnect button
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setProperty("accent", "success")
        self.connect_btn.clicked.connect(self._toggle_connection)
        tb.addWidget(self.connect_btn)

        tb.addSeparator()

        # Logging controls
        self.log_fmt_combo = QComboBox()
        self.log_fmt_combo.setMaximumWidth(68)
        self.log_fmt_combo.addItems(["TXT", "CSV", "HTML", "RAW"])
        tb.addWidget(self.log_fmt_combo)

        dir_btn = QPushButton("Log Dir...")
        dir_btn.setToolTip("Select folder where communication logs are saved")
        dir_btn.clicked.connect(self._choose_log_dir)
        tb.addWidget(dir_btn)

        self.log_btn = QPushButton("Start Log")
        self.log_btn.setCheckable(True)
        self.log_btn.setProperty("accent", "primary")
        self.log_btn.toggled.connect(self._toggle_logging)
        tb.addWidget(self.log_btn)

        tb.addSeparator()

        help_btn = QPushButton("Help (F1)")
        help_btn.clicked.connect(self._open_help)
        tb.addWidget(help_btn)

    def _build_central(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_lay = QVBoxLayout(central)
        main_lay.setContentsMargins(8, 8, 8, 8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # Left Workspace Tabs: Console, Custom Packet Builder, Send/Receive Sequences
        self.left_tabs = QTabWidget()
        self.left_tabs.setMinimumWidth(420)
        self.console = ConsoleWidget()
        self.console.send_requested.connect(self._send_bytes)
        self.left_tabs.addTab(self.console, "Live Console")

        self.packet_editor = PacketEditorWidget()
        self.packet_editor.send_packet_requested.connect(self._send_bytes)
        self.packet_editor.save_sequence_requested.connect(self._save_packet_to_sequences)
        self.packet_editor.template_updated.connect(self._on_packet_template_updated)
        self.left_tabs.addTab(self.packet_editor, "Custom Packet Builder")

        self.sequences = SequencesWidget()
        self.sequences.send_sequence_bytes.connect(self._send_sequence_bytes)
        self.left_tabs.addTab(self.sequences, "Send / Receive Sequences")
        splitter.addWidget(self.left_tabs)

        # Right Intelligence Tabs: Minimal Dashboard & AI Diagnostics
        self.right_tabs = QTabWidget()
        self.right_tabs.setMinimumWidth(340)
        self.dashboard = DashboardWidget()
        self.right_tabs.addTab(self.dashboard, "Quick Visualization")

        self.ai_panel = AIPanelWidget(self.ai_engine)
        self.ai_panel.sensitivity_changed.connect(self.ai_engine.set_contamination)
        self.ai_panel.reset_baseline_requested.connect(self.ai_engine.reset_baseline)
        self.right_tabs.addTab(self.ai_panel, "AI Diagnostics")
        splitter.addWidget(self.right_tabs)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        main_lay.addWidget(splitter)

    def _build_statusbar(self) -> None:
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.conn_status_lbl = QLabel("Disconnected")
        self.conn_status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.conn_status_lbl.setStyleSheet("color:#F59E0B; font-weight:600;")
        self.log_status_lbl = QLabel(f"Log Dir: {self._log_dir}")
        self.log_status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.log_status_lbl.setMaximumWidth(360)
        self.log_status_lbl.setToolTip(str(self._log_dir))
        self.log_status_lbl.setStyleSheet("color:#94A3B8;")
        sb.addWidget(self.conn_status_lbl, 1)
        sb.addPermanentWidget(self.log_status_lbl)

    # ------------------------------------------------------------------
    # Transport & Logging Actions
    # ------------------------------------------------------------------
    def _on_transport_type_changed(self, idx: int) -> None:
        self.conn_stack.setCurrentIndex(0 if idx == 0 else 1)
        is_udp = self.transport_combo.currentText() == "UDP"
        self.local_udp_spin.setEnabled(is_udp)

    def _refresh_serial_ports(self) -> None:
        self.port_combo.clear()
        ports = list_serial_ports()
        if not ports:
            self.port_combo.addItem("(No serial ports)", "")
        else:
            for dev, label in ports:
                self.port_combo.addItem(label, dev)

    def _current_transport_config(self) -> TransportConfig:
        t_type = self.transport_combo.currentText()
        framing = self.parity_combo.currentText()
        parity = framing[1] if len(framing) >= 2 else "N"
        stop = float(framing[2]) if len(framing) >= 3 else 1.0
        try:
            baud = int(self.baud_combo.currentText().strip())
        except ValueError:
            baud = 115200

        return TransportConfig(
            transport_type=t_type,
            port=self.port_combo.currentData() or "",
            baudrate=baud,
            bytesize=8,
            parity=parity,
            stopbits=stop,
            host=self.host_edit.text().strip() or "127.0.0.1",
            tcp_udp_port=self.port_spin.value(),
            local_udp_port=self.local_udp_spin.value(),
        )

    def _toggle_connection(self) -> None:
        if self.transport.is_connected:
            self.packet_editor.stop_periodic()
            self.transport.disconnect()
        else:
            cfg = self._current_transport_config()
            self.transport.connect(cfg)

    def _send_bytes(self, data: bytes) -> None:
        if not self.transport.is_connected:
            self._on_frame_bg(DataFrame(time.time(), "SYS", b"Not connected. Connect to a Serial or TCP/UDP endpoint first."))
            return
        self.transport.send(data)

    def _send_sequence_bytes(self, data: bytes, seq_name: str) -> None:
        if not self.transport.is_connected:
            self._on_frame_bg(DataFrame(time.time(), "SYS", f"Cannot send '{seq_name}': not connected.".encode()))
            return
        self.transport.send(data)

    def _save_packet_to_sequences(self, name: str, data: bytes) -> None:
        self.sequences.add_send_sequence_from_bytes(name, data)
        self.left_tabs.setCurrentWidget(self.sequences)

    def _on_packet_template_updated(self, tmpl: PacketTemplate) -> None:
        hb_span = tmpl.find_heartbeat_span() if tmpl.heartbeat.enabled else None
        self.ai_engine.configure_protocol_checks(
            checksum_cfg=tmpl.checksum if tmpl.checksum.enabled else None,
            heartbeat_span=hb_span,
            heartbeat_max=tmpl.heartbeat.max_value,
        )

    def _choose_log_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Data Log Directory", str(self._log_dir))
        if chosen:
            self._log_dir = Path(chosen)
            self.log_status_lbl.setText(f"Log Dir: {self._log_dir}")
            self.log_status_lbl.setToolTip(str(self._log_dir))

    def _toggle_logging(self, checked: bool) -> None:
        if checked:
            fmt = self.log_fmt_combo.currentText()
            try:
                path = self.logger.start(self._log_dir, fmt=fmt)
                self.log_btn.setText("Stop Log")
                self.log_btn.setProperty("accent", "danger")
                self.log_status_lbl.setText(f"Logging ({fmt}): {path.name}")
                self._on_frame_bg(DataFrame(time.time(), "SYS", f"Logging started -> {path}".encode()))
            except Exception as exc:
                self.log_btn.setChecked(False)
                QMessageBox.warning(self, "Logging Error", str(exc))
        else:
            saved = self.logger.current_file
            self.logger.stop()
            self.log_btn.setText("Start Log")
            self.log_btn.setProperty("accent", "primary")
            self.log_status_lbl.setText(f"Log Dir: {self._log_dir}")
            if saved:
                self._on_frame_bg(DataFrame(time.time(), "SYS", f"Logging stopped -> {saved}".encode()))
        self.log_btn.style().unpolish(self.log_btn)
        self.log_btn.style().polish(self.log_btn)

    # ------------------------------------------------------------------
    # Background Callbacks -> Thread-Safe Queues -> Batched UI Flush
    # ------------------------------------------------------------------
    def _on_frame_bg(self, frame: DataFrame) -> None:
        try:
            self._frame_queue.put_nowait(frame)
        except queue.Full:
            pass
        if frame.direction in ("RX", "CH1", "CH2"):
            self.ai_engine.submit_frame(frame.timestamp, frame.direction, frame.data)
        self.logger.log_frame(frame.timestamp, frame.direction, frame.data)

    def _on_ai_result_bg(self, res: AIAnalysisResult) -> None:
        try:
            self._ai_queue.put_nowait(res)
        except queue.Full:
            pass

    def _on_status_bg(self, connected: bool, message: str) -> None:
        try:
            self._status_queue.put_nowait((connected, message))
        except queue.Full:
            pass

    def _flush_queues(self) -> None:
        while not self._status_queue.empty():
            connected, msg = self._status_queue.get_nowait()
            self.conn_status_lbl.setText(msg)
            self.conn_status_lbl.setStyleSheet(
                "color:#10B981; font-weight:600;" if connected else "color:#F59E0B; font-weight:600;"
            )
            self.connect_btn.setText("Disconnect" if connected else "Connect")
            self.connect_btn.setProperty("accent", "danger" if connected else "success")
            self.connect_btn.style().unpolish(self.connect_btn)
            self.connect_btn.style().polish(self.connect_btn)

        batch: List[DataFrame] = []
        for _ in range(250):
            try:
                fr = self._frame_queue.get_nowait()
                batch.append(fr)
                self.dashboard.record_traffic(fr.direction, len(fr.data))
                if fr.direction in ("RX", "CH1", "CH2"):
                    matched = self.sequences.evaluate_incoming(fr.data)
                    for name in matched:
                        batch.append(DataFrame(fr.timestamp, "SYS", f"Receive Sequence matched: {name}".encode()))
            except queue.Empty:
                break

        if batch:
            self.console.append_frames(batch)

        ai_alerts: List[DataFrame] = []
        for _ in range(100):
            try:
                res = self._ai_queue.get_nowait()
                self.dashboard.record_ai_point(res.timestamp, res.anomaly_score, res.is_anomaly)
                self.ai_panel.handle_result(res)
                if res.is_anomaly:
                    issue_text = " ; ".join(res.issues)
                    ai_alerts.append(DataFrame(res.timestamp, "AI", f"[{res.severity}] {issue_text}".encode()))
                    self.logger.log_frame(res.timestamp, "AI", issue_text.encode(), ai_note=res.severity)
            except queue.Empty:
                break
        if ai_alerts:
            self.console.append_frames(ai_alerts)

    # ------------------------------------------------------------------
    # Project Persistence, Theme, Help & Shutdown
    # ------------------------------------------------------------------
    def _save_project(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save SmartCom Project", "project.smartcom.json", "SmartCom Project (*.json)")
        if not path:
            return
        payload = {
            "transport": self._current_transport_config().to_dict(),
            "packet_template": self.packet_editor.get_template().to_dict(),
            "sequences": self.sequences.export_data(),
            "log_dir": str(self._log_dir),
        }
        Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _load_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load SmartCom Project", "", "SmartCom Project (*.json)")
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            if "packet_template" in payload:
                self.packet_editor.load_template(PacketTemplate.from_dict(payload["packet_template"]))
            if "sequences" in payload:
                self.sequences.import_data(payload["sequences"])
            if "log_dir" in payload:
                self._log_dir = Path(payload["log_dir"])
                self.log_status_lbl.setText(f"Log Dir: {self._log_dir}")
        except Exception as exc:
            QMessageBox.warning(self, "Load Error", f"Could not load project: {exc}")

    def _toggle_theme(self) -> None:
        self._dark_mode = not self._dark_mode
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(DARK_STYLESHEET if self._dark_mode else LIGHT_STYLESHEET)
        self.theme_act.setText("Switch to Light Theme" if self._dark_mode else "Switch to Dark Theme")

    def _open_help(self) -> None:
        dlg = HelpDialog(self._docs_path, self._icon_path, self)
        dlg.exec()

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About SmartCom",
            "<b>SmartCom v1.0</b><br>"
            "Cross-Platform Intelligent Serial & Network Protocol Analyzer.<br><br>"
            "Built with Python, PySide6, PySerial, PyQtGraph, NumPy & scikit-learn.<br>"
            "Includes Docklight-inspired Send/Receive Sequences, Tabular Packet Builder "
            "with Heartbeat & Byte-Range Checksums, and Bundled Pre-Trained AnomalyNet (< 1 MB).",
        )

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.packet_editor.stop_periodic()
        self.transport.disconnect()
        self.ai_engine.stop_worker()
        self.logger.stop()
        super().closeEvent(event)
