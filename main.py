"""SmartCom — Cross-Platform Intelligent Serial & Network Protocol Analyzer.

Entry point with HiDPI SVG scaling and native taskbar/dock icon registration
across Windows 10/11, macOS, and Linux.
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui.theme import DARK_STYLESHEET, load_dpi_aware_svg_icon


def _configure_platform_taskbar_identity() -> None:
    """Ensure the custom SVG UAV icon displays properly in the OS taskbar."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SmartCom.UAV.ProtocolAnalyzer.1.0")
        except Exception:
            pass


def main() -> int:
    _configure_platform_taskbar_identity()

    # Enable crisp fractional HiDPI scaling across monitors
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("SmartCom")
    app.setOrganizationName("SmartCom")
    app.setApplicationVersion("1.0.0")
    app.setDesktopFileName("smartcom")

    app_root = Path(__file__).resolve().parent
    icon = load_dpi_aware_svg_icon(app_root / "assets" / "uav_icon.svg")
    app.setWindowIcon(icon)
    app.setStyleSheet(DARK_STYLESHEET)

    window = MainWindow(app_root=app_root)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
