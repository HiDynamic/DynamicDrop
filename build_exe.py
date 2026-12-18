#!/usr/bin/env python3
"""
Erzeugt eine schlanke, komplett eigenständige portable DynamicDrop.exe im Ordner dist/.
Schließt unbenutzte große Qt-Module (wie QtWebEngine, QML, 3D, Multimedia) automatisch aus.
"""

import os
import subprocess
import sys

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))

EXCLUDED_MODULES = [
    "tkinter",
    "unittest",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtSql",
    "PySide6.QtDesigner",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
]


def build() -> int:
    sep = ";" if sys.platform == "win32" else ":"
    icon_ico = os.path.join(ROOT_DIR, "assets", "icon.ico")
    assets_arg = f"{os.path.join(ROOT_DIR, 'assets')}{sep}assets"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noconsole",
        "--onefile",
        "--name",
        "DynamicDrop",
        f"--icon={icon_ico}",
        f"--add-data={assets_arg}",
        "--copy-metadata=keyring",
        "--hidden-import=keyring.backends.Windows",
        "--hidden-import=keyring.backends.macOS",
        "--hidden-import=keyring.backends.SecretService",
    ]

    for mod in EXCLUDED_MODULES:
        cmd.append(f"--exclude-module={mod}")

    cmd.append(os.path.join(ROOT_DIR, "main.py"))

    print("Starte PyInstaller Build für DynamicDrop.exe ...")
    res = subprocess.run(cmd, cwd=ROOT_DIR)
    if res.returncode == 0:
        out_exe = os.path.join(ROOT_DIR, "dist", "DynamicDrop.exe" if sys.platform == "win32" else "DynamicDrop")
        if os.path.isfile(out_exe):
            mb = os.path.getsize(out_exe) / (1024 * 1024)
            print(f"\nFertig! Portable Datei erstellt: {out_exe} ({mb:.1f} MB)")
    return res.returncode


if __name__ == "__main__":
    raise SystemExit(build())
