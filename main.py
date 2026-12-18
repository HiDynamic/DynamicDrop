#!/usr/bin/env python3
"""
DynamicDrop — Modern FTP / FTPS / SFTP Client by HiDynamic.
Run with: python main.py
"""

import ctypes
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from dynamicdrop import APP_NAME, APP_VERSION, ORG_NAME
from dynamicdrop.ui.main_window import MainWindow
from dynamicdrop.ui.theme import create_app_icon


def main() -> int:
    self_test = "--self-test" in sys.argv
    if self_test:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    # Set Windows AppUserModelID so the custom icon is shown on the taskbar
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                f"{ORG_NAME}.{APP_NAME}.{APP_VERSION}"
            )
        except Exception:
            pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(APP_VERSION)
    icon = create_app_icon(128)
    app.setWindowIcon(icon)

    win = MainWindow()
    win.show()

    if self_test:
        import keyring
        backend_name = type(keyring.get_keyring()).__name__
        if icon.isNull() or "fail" in backend_name.lower():
            win.close()
            return 2
        win.close()
        return 0

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
