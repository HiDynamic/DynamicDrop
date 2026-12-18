"""
Visueller CHMOD-Dialog (Datei- & Ordnerberechtigungen wie in FileZilla):
- Zwei-Wege-Synchronisation zwischen r/w/x-Checkboxen und Oktalzahl (z. B. 755, 644, 775)
- Schnellauswahl-Presets
- Rekursive Option für Ordner (Alle / Nur Verzeichnisse / Nur Dateien)
"""

import re
from typing import List, Tuple

from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from dynamicdrop.core.models import RemoteEntry
from dynamicdrop.i18n import tr


def parse_permissions_to_octal(perm_str: str, is_dir: bool) -> str:
    """Konvertiert '0755', '755' oder 'drwxr-xr-x' zuverlässig in eine 3-stellige Oktalzahl."""
    s = (perm_str or "").strip()
    if re.fullmatch(r"0?[0-7]{3}", s):
        return s[-3:]

    clean = s.rstrip("+@.")
    if len(clean) >= 9 and all(c in "rwxstST-" for c in clean[-9:]):
        rwx = clean[-9:]
        digits = []
        for grp in (rwx[0:3], rwx[3:6], rwx[6:9]):
            val = 0
            if grp[0] == "r":
                val += 4
            if grp[1] == "w":
                val += 2
            if grp[2] in ("x", "s", "t"):
                val += 1
            digits.append(str(val))
        return "".join(digits)

    return "755" if is_dir else "644"


def octal_to_symbolic(octal_str: str) -> str:
    if not re.fullmatch(r"[0-7]{3}", octal_str):
        return "--- --- ---"
    parts = []
    for ch in octal_str:
        v = int(ch)
        r = "r" if (v & 4) else "-"
        w = "w" if (v & 2) else "-"
        x = "x" if (v & 1) else "-"
        parts.append(f"{r}{w}{x}")
    return "".join(parts)


class ChmodDialog(QDialog):
    def __init__(self, entries: List[RemoteEntry], lang: str = "en", parent=None):
        super().__init__(parent)
        self.entries = entries
        self.lang = lang
        self.has_dirs = any(e.is_dir for e in entries)
        self._updating = False

        self.setWindowTitle(tr(self.lang, "chmod_win_title"))
        self.setMinimumWidth(460)

        first = entries[0]
        initial_octal = parse_permissions_to_octal(first.permissions, first.is_dir)

        self._build_ui()
        self._set_octal_value(initial_octal)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        if len(self.entries) == 1:
            e = self.entries[0]
            kind = tr(self.lang, "kind_folder" if e.is_dir else "kind_file")
            target_text = tr(self.lang, "chmod_one", kind=kind, name=e.name)
        else:
            target_text = tr(self.lang, "chmod_many", count=len(self.entries))

        title = QLabel(target_text)
        title.setObjectName("SectionTitle")
        title.setWordWrap(True)
        layout.addWidget(title)

        matrix_card = QFrame(self)
        matrix_card.setObjectName("Card")
        grid = QGridLayout(matrix_card)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)

        rows = [
            tr(self.lang, "chmod_owner"),
            tr(self.lang, "chmod_group"),
            tr(self.lang, "chmod_public"),
        ]
        cols = [
            (tr(self.lang, "chmod_read"), 4),
            (tr(self.lang, "chmod_write"), 2),
            (tr(self.lang, "chmod_exec"), 1),
        ]

        self._checks: List[List[Tuple[QCheckBox, int]]] = []
        for r_idx, r_label in enumerate(rows):
            lbl = QLabel(r_label)
            lbl.setStyleSheet("font-weight: 600;")
            grid.addWidget(lbl, r_idx, 0)
            row_list = []
            for c_idx, (c_label, bit_val) in enumerate(cols, 1):
                chk = QCheckBox(c_label)
                chk.toggled.connect(self._on_checkbox_toggled)
                grid.addWidget(chk, r_idx, c_idx)
                row_list.append((chk, bit_val))
            self._checks.append(row_list)

        layout.addWidget(matrix_card)

        num_row = QHBoxLayout()
        num_row.addWidget(QLabel(tr(self.lang, "chmod_numeric")))

        self.inp_octal = QLineEdit()
        self.inp_octal.setMaxLength(4)
        self.inp_octal.setFixedWidth(75)
        self.inp_octal.textChanged.connect(self._on_octal_edited)
        num_row.addWidget(self.inp_octal)

        self.lbl_symbolic = QLabel("rwxr-xr-x")
        self.lbl_symbolic.setObjectName("MutedLabel")
        self.lbl_symbolic.setStyleSheet("font-family: Consolas, monospace; font-size: 13px; font-weight: 700;")
        num_row.addWidget(self.lbl_symbolic)
        num_row.addStretch()
        layout.addLayout(num_row)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel(tr(self.lang, "chmod_presets")))
        for code, key in [("755", "chmod_p755"), ("644", "chmod_p644"), ("775", "chmod_p775")]:
            btn = QPushButton(tr(self.lang, key))
            btn.clicked.connect(lambda _=False, c=code: self._set_octal_value(c))
            preset_row.addWidget(btn)
        preset_row.addStretch()
        layout.addLayout(preset_row)

        self.chk_recursive = QCheckBox(tr(self.lang, "chmod_rec"))
        self.rad_all = QRadioButton(tr(self.lang, "chmod_scope_all"))
        self.rad_dirs = QRadioButton(tr(self.lang, "chmod_scope_dirs"))
        self.rad_files = QRadioButton(tr(self.lang, "chmod_scope_files"))
        self.rad_all.setChecked(True)

        self._scope_group = QButtonGroup(self)
        self._scope_group.addButton(self.rad_all)
        self._scope_group.addButton(self.rad_dirs)
        self._scope_group.addButton(self.rad_files)

        if self.has_dirs:
            rec_card = QFrame(self)
            rec_card.setObjectName("Card")
            rec_layout = QVBoxLayout(rec_card)
            rec_layout.setContentsMargins(14, 12, 14, 12)
            rec_layout.setSpacing(6)
            rec_layout.addWidget(self.chk_recursive)

            self.rec_sub_widget = QWidget(rec_card)
            sub_l = QVBoxLayout(self.rec_sub_widget)
            sub_l.setContentsMargins(20, 4, 0, 0)
            sub_l.setSpacing(4)
            sub_l.addWidget(self.rad_all)
            sub_l.addWidget(self.rad_dirs)
            sub_l.addWidget(self.rad_files)
            self.rec_sub_widget.setEnabled(False)
            rec_layout.addWidget(self.rec_sub_widget)

            self.chk_recursive.toggled.connect(self.rec_sub_widget.setEnabled)
            layout.addWidget(rec_card)

        footer = QHBoxLayout()
        footer.addStretch()
        btn_cancel = QPushButton(tr(self.lang, "btn_cancel_plain"))
        btn_cancel.clicked.connect(self.reject)
        footer.addWidget(btn_cancel)

        self.btn_apply = QPushButton(tr(self.lang, "chmod_apply"))
        self.btn_apply.setObjectName("PrimaryBtn")
        self.btn_apply.clicked.connect(self.accept)
        footer.addWidget(self.btn_apply)
        layout.addLayout(footer)

    def _set_octal_value(self, code: str) -> None:
        self._updating = True
        clean = code[-3:].zfill(3)
        self.inp_octal.setText(clean)
        for r_idx, ch in enumerate(clean):
            val = int(ch)
            for chk, bit_val in self._checks[r_idx]:
                chk.setChecked(bool(val & bit_val))
        self.lbl_symbolic.setText(octal_to_symbolic(clean))
        self.btn_apply.setEnabled(True)
        self._updating = False

    def _on_checkbox_toggled(self) -> None:
        if self._updating:
            return
        self._updating = True
        digits = []
        for row in self._checks:
            val = sum(bit_val for chk, bit_val in row if chk.isChecked())
            digits.append(str(val))
        code = "".join(digits)
        self.inp_octal.setText(code)
        self.lbl_symbolic.setText(octal_to_symbolic(code))
        self.btn_apply.setEnabled(True)
        self._updating = False

    def _on_octal_edited(self, text: str) -> None:
        if self._updating:
            return
        s = text.strip()
        if re.fullmatch(r"0?[0-7]{3}", s):
            self._updating = True
            clean = s[-3:]
            for r_idx, ch in enumerate(clean):
                val = int(ch)
                for chk, bit_val in self._checks[r_idx]:
                    chk.setChecked(bool(val & bit_val))
            self.lbl_symbolic.setText(octal_to_symbolic(clean))
            self.btn_apply.setEnabled(True)
            self._updating = False
        else:
            self.lbl_symbolic.setText(tr(self.lang, "chmod_invalid"))
            self.btn_apply.setEnabled(False)

    def result_values(self) -> Tuple[str, bool, str]:
        code = self.inp_octal.text().strip()[-3:]
        recursive = self.has_dirs and self.chk_recursive.isChecked()
        if not recursive or self.rad_all.isChecked():
            scope = "all"
        elif self.rad_dirs.isChecked():
            scope = "dirs_only"
        else:
            scope = "files_only"
        return code, recursive, scope
