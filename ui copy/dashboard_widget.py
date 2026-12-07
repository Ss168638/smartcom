"""Minimal Quick Visualization Dashboard: TX/RX throughput, packet counters, and AI anomaly timeline."""

from __future__ import annotations

import time
from collections import deque
from typing import Deque, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

try:
    import pyqtgraph as pg

    pg.setConfigOptions(antialias=True, background="#0B1120", foreground="#94A3B8")
    HAS_PYQTGRAPH = True
except ImportError:
    pg = None  # type: ignore
    HAS_PYQTGRAPH = False


class _KpiCard(QFrame):
    """Compact metric card for the minimal dashboard header."""

    def __init__(self, title: str, accent_hex: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(2)

        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet("color:#94A3B8; font-size:11px; font-weight:600;")
        self.val_lbl = QLabel("0")
        self.val_lbl.setStyleSheet(f"color:{accent_hex}; font-size:20px; font-weight:700;")
        self.sub_lbl = QLabel("")
        self.sub_lbl.setStyleSheet("color:#64748B; font-size:11px;")

        lay.addWidget(self.title_lbl)
        lay.addWidget(self.val_lbl)
        lay.addWidget(self.sub_lbl)

    def set_value(self, main_text: str, sub_text: str = "") -> None:
        self.val_lbl.setText(main_text)
        self.sub_lbl.setText(sub_text)


class DashboardWidget(QWidget):
    """Minimal high-speed dashboard: KPI counters, TX/RX throughput graph, and AI anomaly timeline."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._start_ts = time.time()
        self._tx_bytes_total = 0
        self._rx_bytes_total = 0
        self._tx_pkts_total = 0
        self._rx_pkts_total = 0
        self._anomaly_total = 0

        # Rolling 1-second buckets for throughput
        self._bucket_tx_bytes = 0
        self._bucket_rx_bytes = 0
        self._last_bucket_ts = time.time()

        self._t_hist: Deque[float] = deque(maxlen=120)
        self._tx_rate_hist: Deque[float] = deque(maxlen=120)
        self._rx_rate_hist: Deque[float] = deque(maxlen=120)

        # AI anomaly score timeline
        self._ai_t: Deque[float] = deque(maxlen=300)
        self._ai_score: Deque[float] = deque(maxlen=300)
        self._ai_anom_pts: Deque[Tuple[float, float]] = deque(maxlen=150)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(8)

        # Row 1: KPI Cards
        cards_row = QGridLayout()
        self.card_tx = _KpiCard("TX TRAFFIC", "#38BDF8")
        self.card_rx = _KpiCard("RX TRAFFIC", "#10B981")
        self.card_rate = _KpiCard("THROUGHPUT", "#A78BFA")
        self.card_ai = _KpiCard("AI ANOMALIES", "#F87171")

        cards_row.addWidget(self.card_tx, 0, 0)
        cards_row.addWidget(self.card_rx, 0, 1)
        cards_row.addWidget(self.card_rate, 0, 2)
        cards_row.addWidget(self.card_ai, 0, 3)
        root.addLayout(cards_row)

        # Controls bar
        ctrl = QHBoxLayout()
        ctrl.addStretch()
        reset_btn = QPushButton("Reset Counters & Plots")
        reset_btn.clicked.connect(self.reset_stats)
        ctrl.addWidget(reset_btn)
        root.addLayout(ctrl)

        # Row 2: Live Plots (PyQtGraph)
        if HAS_PYQTGRAPH and pg is not None:
            # Plot 1: TX / RX Throughput (Bytes/s)
            self.tput_plot = pg.PlotWidget(title="TX / RX Throughput (Bytes/sec)")
            self.tput_plot.showGrid(x=True, y=True, alpha=0.2)
            self.tput_plot.setLabel("left", "Bytes/s")
            self.tput_plot.setLabel("bottom", "Elapsed (s)")
            self.tput_plot.addLegend(offset=(10, 10))
            self.tx_curve = self.tput_plot.plot(pen=pg.mkPen("#38BDF8", width=2), name="TX B/s")
            self.rx_curve = self.tput_plot.plot(pen=pg.mkPen("#10B981", width=2), name="RX B/s")
            root.addWidget(self.tput_plot, 1)

            # Plot 2: AI Anomaly Score Timeline
            self.ai_plot = pg.PlotWidget(title="AI Anomaly Score Timeline (< 0.0 = Anomaly)")
            self.ai_plot.showGrid(x=True, y=True, alpha=0.2)
            self.ai_plot.setLabel("left", "ML Score")
            self.ai_plot.setLabel("bottom", "Elapsed (s)")
            self.ai_plot.addLine(y=0.0, pen=pg.mkPen("#F59E0B", style=Qt.PenStyle.DashLine, width=1.5))
            self.ai_curve = self.ai_plot.plot(pen=pg.mkPen("#A78BFA", width=2), name="Score")
            self.ai_scatter = pg.ScatterPlotItem(
                size=9,
                pen=pg.mkPen("#FFFFFF", width=1),
                brush=pg.mkBrush("#EF4444"),
                name="Detected Issue",
            )
            self.ai_plot.addItem(self.ai_scatter)
            root.addWidget(self.ai_plot, 1)
        else:
            fallback = QLabel("Install pyqtgraph (`pip install pyqtgraph`) to enable real-time 60 FPS charts.")
            fallback.setAlignment(Qt.AlignmentFlag.AlignCenter)
            fallback.setStyleSheet("color:#94A3B8; padding:24px;")
            root.addWidget(fallback, 1)

    def record_traffic(self, direction: str, byte_count: int) -> None:
        if direction == "TX":
            self._tx_bytes_total += byte_count
            self._tx_pkts_total += 1
            self._bucket_tx_bytes += byte_count
        elif direction in ("RX", "CH1", "CH2"):
            self._rx_bytes_total += byte_count
            self._rx_pkts_total += 1
            self._bucket_rx_bytes += byte_count

    def record_ai_point(self, timestamp: float, score: float, is_anomaly: bool) -> None:
        t_rel = max(0.0, timestamp - self._start_ts)
        self._ai_t.append(t_rel)
        self._ai_score.append(score)
        if is_anomaly:
            self._anomaly_total += 1
            self._ai_anom_pts.append((t_rel, score))

    def refresh_ui(self) -> None:
        """Called periodically (e.g. every 250ms) on the UI thread to update cards and charts."""
        now = time.time()
        dt = now - self._last_bucket_ts
        if dt >= 0.5:
            tx_bps = self._bucket_tx_bytes / dt
            rx_bps = self._bucket_rx_bytes / dt
            self._bucket_tx_bytes = 0
            self._bucket_rx_bytes = 0
            self._last_bucket_ts = now

            t_rel = now - self._start_ts
            self._t_hist.append(t_rel)
            self._tx_rate_hist.append(tx_bps)
            self._rx_rate_hist.append(rx_bps)

            self.card_rate.set_value(f"{(tx_bps + rx_bps):.0f} B/s", f"TX {tx_bps:.0f} | RX {rx_bps:.0f}")

        self.card_tx.set_value(f"{self._tx_pkts_total:,} pkts", f"{self._tx_bytes_total:,} bytes")
        self.card_rx.set_value(f"{self._rx_pkts_total:,} pkts", f"{self._rx_bytes_total:,} bytes")
        self.card_ai.set_value(f"{self._anomaly_total:,}", "Active alerts")

        if HAS_PYQTGRAPH and pg is not None:
            if self._t_hist:
                tx_list = list(self._t_hist)
                self.tx_curve.setData(tx_list, list(self._tx_rate_hist))
                self.rx_curve.setData(tx_list, list(self._rx_rate_hist))
            if self._ai_t:
                self.ai_curve.setData(list(self._ai_t), list(self._ai_score))
                if self._ai_anom_pts:
                    xs, ys = zip(*self._ai_anom_pts)
                    self.ai_scatter.setData(list(xs), list(ys))
                else:
                    self.ai_scatter.setData([], [])

    def reset_stats(self) -> None:
        self._start_ts = time.time()
        self._last_bucket_ts = self._start_ts
        self._tx_bytes_total = 0
        self._rx_bytes_total = 0
        self._tx_pkts_total = 0
        self._rx_pkts_total = 0
        self._anomaly_total = 0
        self._bucket_tx_bytes = 0
        self._bucket_rx_bytes = 0
        self._t_hist.clear()
        self._tx_rate_hist.clear()
        self._rx_rate_hist.clear()
        self._ai_t.clear()
        self._ai_score.clear()
        self._ai_anom_pts.clear()
        self.refresh_ui()
