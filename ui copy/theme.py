"""Modern dark/light themes and DPI-aware SVG UAV icon rendering."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


def load_dpi_aware_svg_icon(
    svg_path: str | Path,
    sizes: Sequence[int] = (16, 24, 32, 48, 64, 128, 256),
) -> QIcon:
    """Render an SVG file into a multi-resolution QIcon for sharp HiDPI & taskbar scaling."""
    path_str = str(Path(svg_path).resolve())
    renderer = QSvgRenderer(path_str)
    icon = QIcon()
    if not renderer.isValid():
        return icon

    for sz in sizes:
        for dpr in (1.0, 2.0):
            px_size = int(sz * dpr)
            pixmap = QPixmap(px_size, px_size)
            pixmap.fill(Qt.GlobalColor.transparent)
            pixmap.setDevicePixelRatio(dpr)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            renderer.render(painter, QRectF(0, 0, sz, sz))
            painter.end()
            icon.addPixmap(pixmap)
    return icon


def render_svg_pixmap(svg_path: str | Path, logical_size: int, dpr: float = 2.0) -> QPixmap:
    """Render a crisp DPI-scaled QPixmap from an SVG asset for toolbars or dialogs."""
    renderer = QSvgRenderer(str(Path(svg_path).resolve()))
    px = int(logical_size * dpr)
    pixmap = QPixmap(px, px)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(dpr)
    if renderer.isValid():
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter, QRectF(0, 0, logical_size, logical_size))
        painter.end()
    return pixmap


DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0B1120;
    color: #E2E8F0;
    font-family: "Segoe UI", "SF Pro Text", "Ubuntu", "Inter", sans-serif;
    font-size: 13px;
}
QWidget {
    color: #E2E8F0;
}
QMenuBar {
    background-color: #0F172A;
    color: #CBD5E1;
    border-bottom: 1px solid #1E293B;
    padding: 2px 6px;
}
QMenuBar::item:selected {
    background-color: #1E293B;
    color: #38BDF8;
    border-radius: 4px;
}
QMenu {
    background-color: #1E293B;
    border: 1px solid #334155;
    padding: 4px;
}
QMenu::item:selected {
    background-color: #0284C7;
    color: #FFFFFF;
    border-radius: 4px;
}
QToolBar {
    background-color: #0F172A;
    border-bottom: 1px solid #1E293B;
    spacing: 8px;
    padding: 6px 10px;
}
QGroupBox {
    background-color: #111827;
    border: 1px solid #1F2937;
    border-radius: 8px;
    margin-top: 12px;
    padding: 10px;
    font-weight: 600;
    color: #94A3B8;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #38BDF8;
}
QTabWidget::pane {
    border: 1px solid #1E293B;
    background-color: #0F172A;
    border-radius: 8px;
}
QTabBar::tab {
    background-color: #1E293B;
    color: #94A3B8;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #0284C7;
    color: #FFFFFF;
}
QTabBar::tab:hover:!selected {
    background-color: #334155;
    color: #E2E8F0;
}
QPushButton {
    background-color: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #38BDF8;
}
QPushButton:pressed {
    background-color: #0F172A;
}
QPushButton[accent="primary"] {
    background-color: #0284C7;
    border-color: #0369A1;
    color: #FFFFFF;
}
QPushButton[accent="primary"]:hover {
    background-color: #0EA5E9;
}
QPushButton[accent="success"] {
    background-color: #059669;
    border-color: #047857;
    color: #FFFFFF;
}
QPushButton[accent="success"]:hover {
    background-color: #10B981;
}
QPushButton[accent="danger"] {
    background-color: #DC2626;
    border-color: #B91C1C;
    color: #FFFFFF;
}
QPushButton[accent="danger"]:hover {
    background-color: #EF4444;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #1E293B;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 5px 8px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #38BDF8;
}
QPlainTextEdit, QTextBrowser {
    background-color: #070B14;
    color: #E2E8F0;
    border: 1px solid #1E293B;
    border-radius: 6px;
    selection-background-color: #0284C7;
}
QTableWidget {
    background-color: #0F172A;
    alternate-background-color: #131C31;
    gridline-color: #1E293B;
    border: 1px solid #1E293B;
    border-radius: 6px;
    selection-background-color: #1D4ED8;
}
QHeaderView::section {
    background-color: #1E293B;
    color: #94A3B8;
    padding: 6px;
    border: none;
    border-right: 1px solid #334155;
    border-bottom: 1px solid #334155;
    font-weight: 600;
}
QStatusBar {
    background-color: #0F172A;
    border-top: 1px solid #1E293B;
    color: #94A3B8;
}
QFrame[card="true"] {
    background-color: #111827;
    border: 1px solid #1F2937;
    border-radius: 8px;
    padding: 8px;
}
"""

LIGHT_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #F8FAFC;
    color: #0F172A;
    font-family: "Segoe UI", "SF Pro Text", "Ubuntu", "Inter", sans-serif;
    font-size: 13px;
}
QWidget {
    color: #0F172A;
}
QToolBar, QMenuBar, QStatusBar {
    background-color: #FFFFFF;
    border-color: #E2E8F0;
}
QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    margin-top: 12px;
    padding: 10px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #0284C7;
}
QPushButton {
    background-color: #F1F5F9;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #E2E8F0;
    border-color: #0284C7;
}
QPushButton[accent="primary"] {
    background-color: #0284C7;
    border-color: #0369A1;
    color: #FFFFFF;
}
QPushButton[accent="success"] {
    background-color: #059669;
    border-color: #047857;
    color: #FFFFFF;
}
QPushButton[accent="danger"] {
    background-color: #DC2626;
    border-color: #B91C1C;
    color: #FFFFFF;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 5px 8px;
}
QPlainTextEdit, QTextBrowser, QTableWidget {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
}
QFrame[card="true"] {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 8px;
}
"""
