"""
Modernes HiDynamic Dark & Light Theme (Qt Stylesheets) sowie Vektor-App-Icon.
"""

import os
import sys
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap


def format_size(num_bytes: int) -> str:
    """Formatiert Dateigrößen lesbar (B, KB, MB, GB)."""
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} TB"


def create_app_icon(size: int = 128) -> QIcon:
    """Lädt das bereinigte DynamicDrop-Logo aus assets/icon.png (kompatibel mit PyInstaller _MEIPASS)."""
    base_dir = getattr(
        sys,
        "_MEIPASS",
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    )
    icon_file = os.path.join(base_dir, "assets", "icon.png")
    if os.path.isfile(icon_file):
        icon = QIcon(icon_file)
        if not icon.isNull():
            return icon

    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    rect = QRectF(size * 0.06, size * 0.06, size * 0.88, size * 0.88)
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0.0, QColor("#0ea5e9"))
    grad.setColorAt(0.55, QColor("#2563eb"))
    grad.setColorAt(1.0, QColor("#1d4ed8"))

    bg_path = QPainterPath()
    bg_path.addRoundedRect(rect, size * 0.22, size * 0.22)
    painter.fillPath(bg_path, grad)

    # Dezente Wolke / Plattform unten
    pen_white = QPen(QColor("#ffffff"), size * 0.065, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen_white)

    tray = QPainterPath()
    tray.moveTo(size * 0.26, size * 0.62)
    tray.lineTo(size * 0.26, size * 0.73)
    tray.lineTo(size * 0.74, size * 0.73)
    tray.lineTo(size * 0.74, size * 0.62)
    painter.drawPath(tray)

    # Dynamischer Upload-Pfeil in der Mitte
    painter.drawLine(QPointF(size * 0.50, size * 0.60), QPointF(size * 0.50, size * 0.28))
    painter.drawLine(QPointF(size * 0.36, size * 0.42), QPointF(size * 0.50, size * 0.27))
    painter.drawLine(QPointF(size * 0.64, size * 0.42), QPointF(size * 0.50, size * 0.27))

    painter.end()
    return QIcon(pix)


DARK_QSS = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #e2e8f0;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QFrame#TopBar {
    background-color: #1e293b;
    border-bottom: 1px solid #334155;
}

QFrame#Card {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 8px;
}

QFrame#PaneContainer {
    background-color: #162032;
    border: 1px solid #334155;
    border-radius: 8px;
}

QFrame#PaneContainer[dropActive="true"] {
    border: 2px solid #38bdf8;
    background-color: #172554;
}

QLabel#BrandTitle {
    font-size: 16px;
    font-weight: 700;
    color: #38bdf8;
    background: transparent;
}

QLabel#PaneTitle {
    font-size: 13px;
    font-weight: 700;
    color: #f8fafc;
    background: transparent;
}

QLabel#SectionTitle {
    font-size: 15px;
    font-weight: 700;
    color: #f8fafc;
    background: transparent;
}

QLabel#MutedLabel {
    color: #94a3b8;
    font-size: 12px;
    background: transparent;
}

QLabel {
    background: transparent;
}

QLineEdit, QSpinBox, QComboBox, QPlainTextEdit {
    background-color: #0f172a;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 9px;
    selection-background-color: #2563eb;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #38bdf8;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    background-color: #1e293b;
    color: #f1f5f9;
    border: 1px solid #475569;
    selection-background-color: #2563eb;
}

QPushButton {
    background-color: #263449;
    color: #f1f5f9;
    border: 1px solid #3b4d68;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}

QPushButton:pressed {
    background-color: #1e293b;
}

QPushButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #263449;
}

QPushButton#PrimaryBtn {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #3b82f6;
}

QPushButton#PrimaryBtn:hover {
    background-color: #1d4ed8;
}

QPushButton#DangerBtn {
    background-color: #7f1d1d;
    color: #fecaca;
    border: 1px solid #991b1b;
}

QPushButton#DangerBtn:hover {
    background-color: #991b1b;
}

QPushButton#NavTabBtn {
    background-color: transparent;
    border: 1px solid transparent;
    padding: 6px 14px;
    border-radius: 6px;
    color: #cbd5e1;
}

QPushButton#NavTabBtn:checked {
    background-color: #2563eb;
    color: #ffffff;
    border-color: #3b82f6;
}

QPushButton#NavTabBtn:hover:!checked {
    background-color: #334155;
}

QTableWidget, QListWidget {
    background-color: #0f172a;
    alternate-background-color: #131c2e;
    color: #e2e8f0;
    border: 1px solid #263449;
    border-radius: 6px;
    gridline-color: transparent;
    selection-background-color: #1d4ed8;
    selection-color: #ffffff;
    outline: none;
}

QHeaderView::section {
    background-color: #1e293b;
    color: #94a3b8;
    font-weight: 600;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #334155;
}

QProgressBar {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    text-align: center;
    color: #f8fafc;
    font-weight: 600;
    height: 20px;
}

QProgressBar::chunk {
    background-color: #0ea5e9;
    border-radius: 5px;
}

QCheckBox {
    spacing: 8px;
    background: transparent;
}

QSplitter::handle {
    background-color: #1e293b;
    width: 6px;
    height: 6px;
}

QMenu {
    background-color: #1e293b;
    color: #f1f5f9;
    border: 1px solid #475569;
    padding: 4px;
}

QMenu::item {
    padding: 6px 20px;
    border-radius: 4px;
}

QMenu::item:selected {
    background-color: #2563eb;
}

QMenu::item:disabled {
    color: #64748b;
}

QMenuBar {
    background-color: #0f172a;
    color: #e2e8f0;
    border-bottom: 1px solid #1e293b;
    padding: 2px 6px;
}

QMenuBar::item {
    background: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}

QMenuBar::item:selected {
    background-color: #1e293b;
}

QScrollArea {
    border: none;
    background: transparent;
}
"""


LIGHT_QSS = """
QMainWindow, QWidget {
    background-color: #f1f5f9;
    color: #0f172a;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QFrame#TopBar {
    background-color: #ffffff;
    border-bottom: 1px solid #cbd5e1;
}

QFrame#Card, QFrame#PaneContainer {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
}

QFrame#PaneContainer[dropActive="true"] {
    border: 2px solid #2563eb;
    background-color: #eff6ff;
}

QLabel#BrandTitle {
    font-size: 16px;
    font-weight: 700;
    color: #1d4ed8;
    background: transparent;
}

QLabel#PaneTitle {
    font-size: 13px;
    font-weight: 700;
    color: #0f172a;
    background: transparent;
}

QLabel#SectionTitle {
    font-size: 15px;
    font-weight: 700;
    color: #0f172a;
    background: transparent;
}

QLabel#MutedLabel {
    color: #64748b;
    font-size: 12px;
    background: transparent;
}

QLabel {
    background: transparent;
}

QLineEdit, QSpinBox, QComboBox, QPlainTextEdit {
    background-color: #f8fafc;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 9px;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #2563eb;
    background-color: #ffffff;
}

QPushButton {
    background-color: #f8fafc;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #e2e8f0;
}

QPushButton:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
}

QPushButton#PrimaryBtn {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #1d4ed8;
}

QPushButton#PrimaryBtn:hover {
    background-color: #1d4ed8;
}

QPushButton#DangerBtn {
    background-color: #fee2e2;
    color: #991b1b;
    border: 1px solid #fca5a5;
}

QPushButton#DangerBtn:hover {
    background-color: #fecaca;
}

QPushButton#NavTabBtn {
    background-color: transparent;
    border: 1px solid transparent;
    padding: 6px 14px;
    border-radius: 6px;
    color: #334155;
}

QPushButton#NavTabBtn:checked {
    background-color: #2563eb;
    color: #ffffff;
}

QTableWidget, QListWidget {
    background-color: #ffffff;
    alternate-background-color: #f8fafc;
    color: #0f172a;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    gridline-color: transparent;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
    outline: none;
}

QHeaderView::section {
    background-color: #f8fafc;
    color: #475569;
    font-weight: 600;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #e2e8f0;
}

QProgressBar {
    background-color: #e2e8f0;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    text-align: center;
    color: #0f172a;
    font-weight: 600;
    height: 20px;
}

QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 5px;
}

QCheckBox {
    spacing: 8px;
    background: transparent;
}

QMenu {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    padding: 4px;
}

QMenu::item:selected {
    background-color: #2563eb;
    color: #ffffff;
}

QMenu::item:disabled {
    color: #94a3b8;
}

QMenuBar {
    background-color: #f8fafc;
    color: #0f172a;
    border-bottom: 1px solid #cbd5e1;
    padding: 2px 6px;
}

QMenuBar::item {
    background: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}

QMenuBar::item:selected {
    background-color: #e2e8f0;
}

QScrollArea {
    border: none;
    background: transparent;
}
"""


def get_stylesheet(theme: str) -> str:
    return LIGHT_QSS if theme == "light" else DARK_QSS
