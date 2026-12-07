"""Built-in searchable Help & Documentation viewer dialog (F1)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ui.theme import render_svg_pixmap


class HelpDialog(QDialog):
    """Displays the embedded SmartCom HTML manual with keyword search and UAV branding."""

    def __init__(self, docs_path: Path, icon_path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("SmartCom Documentation & Help")
        self.resize(920, 680)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # Header banner with DPI-scaled SVG UAV icon
        header = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_svg_pixmap(icon_path, 48, dpr=self.devicePixelRatioF() or 2.0))
        header.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        t1 = QLabel("SmartCom — Cross-Platform Serial & Network Protocol Analyzer")
        t1.setStyleSheet("font-size:16px; font-weight:700; color:#38BDF8;")
        t2 = QLabel("User Manual, Protocol Reference, AI Anomaly Engine Guide & Architecture")
        t2.setStyleSheet("color:#94A3B8; font-size:12px;")
        title_box.addWidget(t1)
        title_box.addWidget(t2)
        header.addLayout(title_box)
        header.addStretch()

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search documentation...")
        self.search_edit.setMaximumWidth(240)
        self.search_edit.returnPressed.connect(self._find_next)
        header.addWidget(self.search_edit)

        find_btn = QPushButton("Find")
        find_btn.clicked.connect(self._find_next)
        header.addWidget(find_btn)
        root.addLayout(header)

        # HTML Documentation Viewer
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        if docs_path.exists():
            self.browser.setHtml(docs_path.read_text(encoding="utf-8"))
        else:
            self.browser.setHtml("<h2>Documentation file not found.</h2>")
        root.addWidget(self.browser, 1)

        # Footer close button
        footer = QHBoxLayout()
        footer.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setProperty("accent", "primary")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _find_next(self) -> None:
        query = self.search_edit.text().strip()
        if not query:
            return
        if not self.browser.find(query):
            # Wrap around to top
            cursor = self.browser.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            self.browser.setTextCursor(cursor)
            self.browser.find(query)
