"""
Vollständige Einstellungen- & Server-Profil-Seite von DynamicDrop (EN/DE).
Inklusive 1-Klick FileZilla-Direktimport (sitemanager.xml), XML/JSON-Dateiimport mit Auswahldialog,
Live-Verbindungstest und sicherer Passwort-Speicherung via keyring.
"""

import copy
import os
from typing import List, Optional, Set, Tuple

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from dynamicdrop.core.models import AppSettings, DEFAULT_IGNORE_PATTERNS, ServerProfile
from dynamicdrop.core.storage import (
    ConfigStore,
    HAS_KEYRING,
    get_default_filezilla_xml_path,
    parse_filezilla_xml,
)
from dynamicdrop.core.transfer_client import TransferClient
from dynamicdrop.core.workers import AsyncCallWorker
from dynamicdrop.i18n import tr


class ProfileImportDialog(QDialog):
    """Übersichtlicher Auswahldialog beim Importieren von FileZilla- oder JSON-Serverprofilen."""

    def __init__(
        self,
        source_title: str,
        candidates: List[ServerProfile],
        existing_sigs: Set[Tuple[str, int, str, str]],
        crypt_pw_count: int = 0,
        lang: str = "en",
        parent=None,
    ):
        super().__init__(parent)
        self.lang = lang
        self.setWindowTitle(tr(lang, "imp_win_title", src=source_title))
        self.resize(620, 480)
        self.candidates = candidates

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        header = QLabel(tr(lang, "imp_header", count=len(candidates), src=source_title))
        header.setObjectName("SectionTitle")
        layout.addWidget(header)

        hint_text = tr(lang, "imp_hint")
        if crypt_pw_count > 0:
            hint_text += tr(lang, "imp_crypt_warn", cnt=crypt_pw_count)
        lbl_hint = QLabel(hint_text)
        lbl_hint.setObjectName("MutedLabel")
        lbl_hint.setWordWrap(True)
        layout.addWidget(lbl_hint)

        sel_btns = QHBoxLayout()
        btn_all = QPushButton(tr(lang, "imp_all"))
        btn_all.clicked.connect(lambda: self._set_all_checked(True))
        sel_btns.addWidget(btn_all)

        btn_none = QPushButton(tr(lang, "imp_none"))
        btn_none.clicked.connect(lambda: self._set_all_checked(False))
        sel_btns.addWidget(btn_none)
        sel_btns.addStretch()
        layout.addLayout(sel_btns)

        self.list_widget = QListWidget(self)
        for idx, prof in enumerate(candidates):
            sig = ConfigStore.profile_signature(prof)
            is_dup = sig in existing_sigs
            pw_tag = tr(lang, "imp_pw_yes" if prof.password else "imp_pw_no")
            dup_tag = tr(lang, "imp_dup") if is_dup else ""
            rdir_tag = f" → {prof.remote_default_dir}" if prof.remote_default_dir not in ("", "/") else ""

            label = (
                f"[{prof.protocol.upper()}] {prof.name}  —  "
                f"{prof.username}@{prof.host}:{prof.port}{rdir_tag} ({pw_tag}){dup_tag}"
            )
            item = QListWidgetItem(label)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if is_dup else Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, idx)
            self.list_widget.addItem(item)

        layout.addWidget(self.list_widget, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        btn_cancel = QPushButton(tr(lang, "btn_cancel_plain"))
        btn_cancel.clicked.connect(self.reject)
        footer.addWidget(btn_cancel)

        btn_ok = QPushButton(tr(lang, "imp_ok"))
        btn_ok.setObjectName("PrimaryBtn")
        btn_ok.clicked.connect(self.accept)
        footer.addWidget(btn_ok)
        layout.addLayout(footer)

    def _set_all_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.list_widget.count()):
            self.list_widget.item(i).setCheckState(state)

    def selected_profiles(self) -> List[ServerProfile]:
        chosen: List[ServerProfile] = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                idx = int(item.data(Qt.ItemDataRole.UserRole))
                chosen.append(self.candidates[idx])
        return chosen


class SettingsPage(QWidget):
    """Eigene Einstellungs-Seite für Server-Profile (Username, Passwort, Host, Port) & App-Optionen."""

    profiles_updated = Signal()
    settings_updated = Signal()
    connect_profile_requested = Signal(str)

    def __init__(self, store: ConfigStore, profiles: List[ServerProfile], settings: AppSettings, parent=None):
        super().__init__(parent)
        self.store = store
        self.profiles = profiles
        self.settings = settings
        self.lang = settings.language or "en"
        self._current_profile_id: Optional[str] = None
        self._test_worker: Optional[AsyncCallWorker] = None

        self._build_ui()
        self.retranslate_ui()
        self._reload_profile_list()
        self._load_general_settings_into_form()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(14)

        # ---------------- Linke Spalte: Serverliste ----------------
        left_card = QFrame(self)
        left_card.setObjectName("Card")
        left_card.setFixedWidth(320)
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(8)

        self.lbl_servers = QLabel()
        self.lbl_servers.setObjectName("SectionTitle")
        left_layout.addWidget(self.lbl_servers)

        self.sub_lbl = QLabel()
        self.sub_lbl.setObjectName("MutedLabel")
        self.sub_lbl.setWordWrap(True)
        left_layout.addWidget(self.sub_lbl)

        self.profile_list = QListWidget(self)
        self.profile_list.currentRowChanged.connect(self._on_profile_selected)
        left_layout.addWidget(self.profile_list, 1)

        btn_row1 = QHBoxLayout()
        self.btn_new = QPushButton()
        self.btn_new.setObjectName("PrimaryBtn")
        self.btn_new.clicked.connect(self._create_new_profile)
        btn_row1.addWidget(self.btn_new)

        self.btn_dup = QPushButton()
        self.btn_dup.clicked.connect(self._duplicate_profile)
        btn_row1.addWidget(self.btn_dup)

        self.btn_del = QPushButton()
        self.btn_del.setObjectName("DangerBtn")
        self.btn_del.clicked.connect(self._delete_current_profile)
        btn_row1.addWidget(self.btn_del)
        left_layout.addLayout(btn_row1)

        self.btn_fz_auto = QPushButton()
        self.btn_fz_auto.clicked.connect(self._import_from_local_filezilla)
        left_layout.addWidget(self.btn_fz_auto)

        self.btn_import_file = QPushButton()
        self.btn_import_file.clicked.connect(self._import_from_file)
        left_layout.addWidget(self.btn_import_file)

        root.addWidget(left_card)

        # ---------------- Rechte Spalte: Formular & Optionen ----------------
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        right_container = QWidget()
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 4, 0)
        right_layout.setSpacing(14)

        # Karte 1: Server-Zugangsdaten
        server_card = QFrame()
        server_card.setObjectName("Card")
        sc_layout = QVBoxLayout(server_card)
        sc_layout.setContentsMargins(16, 16, 16, 16)
        sc_layout.setSpacing(12)

        self.sc_title = QLabel()
        self.sc_title.setObjectName("SectionTitle")
        sc_layout.addWidget(self.sc_title)

        form = QFormLayout()
        self._server_form = form
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.inp_name = QLineEdit()
        self.lbl_profile_name = QLabel()
        form.addRow(self.lbl_profile_name, self.inp_name)

        proto_port_row = QHBoxLayout()
        self.cmb_protocol = QComboBox()
        self.cmb_protocol.addItem("", "ftps")
        self.cmb_protocol.addItem("", "ftp")
        self.cmb_protocol.addItem("", "sftp")
        self.cmb_protocol.currentIndexChanged.connect(self._on_protocol_changed)
        proto_port_row.addWidget(self.cmb_protocol, 1)

        self.lbl_port = QLabel()
        proto_port_row.addWidget(self.lbl_port)
        self.spn_port = QSpinBox()
        self.spn_port.setRange(1, 65535)
        self.spn_port.setValue(21)
        self.spn_port.setFixedWidth(90)
        proto_port_row.addWidget(self.spn_port)
        self.lbl_protocol = QLabel()
        form.addRow(self.lbl_protocol, proto_port_row)

        self.inp_host = QLineEdit()
        self.lbl_host = QLabel()
        form.addRow(self.lbl_host, self.inp_host)

        self.inp_user = QLineEdit()
        self.lbl_user = QLabel()
        form.addRow(self.lbl_user, self.inp_user)

        pw_row = QHBoxLayout()
        self.inp_password = QLineEdit()
        self.inp_password.setEchoMode(QLineEdit.EchoMode.Password)
        pw_row.addWidget(self.inp_password, 1)

        self.btn_toggle_pw = QPushButton()
        self.btn_toggle_pw.setCheckable(True)
        self.btn_toggle_pw.toggled.connect(self._on_toggle_pw)
        pw_row.addWidget(self.btn_toggle_pw)
        self.lbl_pass = QLabel()
        form.addRow(self.lbl_pass, pw_row)

        # SSH Private-Key Felder
        key_row = QHBoxLayout()
        self.inp_key_file = QLineEdit()
        key_row.addWidget(self.inp_key_file, 1)

        self.btn_pick_key = QPushButton()
        self.btn_pick_key.clicked.connect(self._pick_ssh_key_file)
        key_row.addWidget(self.btn_pick_key)

        self.btn_clear_key = QPushButton("✖")
        self.btn_clear_key.setFixedWidth(32)
        self.btn_clear_key.clicked.connect(self.inp_key_file.clear)
        key_row.addWidget(self.btn_clear_key)
        self._row_key_file = key_row
        self.lbl_key_file = QLabel()
        form.addRow(self.lbl_key_file, key_row)

        self.inp_key_passphrase = QLineEdit()
        self.inp_key_passphrase.setEchoMode(QLineEdit.EchoMode.Password)
        self.lbl_key_pass = QLabel()
        form.addRow(self.lbl_key_pass, self.inp_key_passphrase)

        self.chk_ssh_agent = QCheckBox()
        self.lbl_ssh_agent = QLabel()
        form.addRow(self.lbl_ssh_agent, self.chk_ssh_agent)

        local_dir_row = QHBoxLayout()
        self.inp_local_dir = QLineEdit()
        local_dir_row.addWidget(self.inp_local_dir, 1)
        self.btn_pick_local = QPushButton()
        self.btn_pick_local.clicked.connect(self._pick_default_local_dir)
        local_dir_row.addWidget(self.btn_pick_local)
        self.lbl_local_dir = QLabel()
        form.addRow(self.lbl_local_dir, local_dir_row)

        self.inp_remote_dir = QLineEdit("/")
        self.lbl_remote_dir = QLabel()
        form.addRow(self.lbl_remote_dir, self.inp_remote_dir)

        opts_row = QHBoxLayout()
        self.chk_passive = QCheckBox()
        self.chk_passive.setChecked(True)
        opts_row.addWidget(self.chk_passive)

        self.chk_strict_tls = QCheckBox()
        opts_row.addWidget(self.chk_strict_tls)
        opts_row.addStretch()
        self.lbl_conn_opts = QLabel()
        form.addRow(self.lbl_conn_opts, opts_row)

        sc_layout.addLayout(form)

        action_row = QHBoxLayout()
        self.btn_save_profile = QPushButton()
        self.btn_save_profile.setObjectName("PrimaryBtn")
        self.btn_save_profile.clicked.connect(self._save_current_profile)
        action_row.addWidget(self.btn_save_profile)

        self.btn_test_conn = QPushButton()
        self.btn_test_conn.clicked.connect(self._test_connection)
        action_row.addWidget(self.btn_test_conn)

        self.btn_save_and_connect = QPushButton()
        self.btn_save_and_connect.clicked.connect(self._save_and_connect)
        action_row.addWidget(self.btn_save_and_connect)

        action_row.addStretch()
        sc_layout.addLayout(action_row)

        self.lbl_test_status = QLabel("")
        self.lbl_test_status.setWordWrap(True)
        sc_layout.addWidget(self.lbl_test_status)

        right_layout.addWidget(server_card)

        # Karte 2: Allgemeine Einstellungen
        gen_card = QFrame()
        gen_card.setObjectName("Card")
        gc_layout = QVBoxLayout(gen_card)
        gc_layout.setContentsMargins(16, 16, 16, 16)
        gc_layout.setSpacing(12)

        self.gc_title = QLabel()
        self.gc_title.setObjectName("SectionTitle")
        gc_layout.addWidget(self.gc_title)

        gen_form = QFormLayout()
        gen_form.setSpacing(10)
        gen_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.cmb_language = QComboBox()
        self.cmb_language.addItem("English (Default)", "en")
        self.cmb_language.addItem("Deutsch (German)", "de")
        self.lbl_language = QLabel()
        gen_form.addRow(self.lbl_language, self.cmb_language)

        self.cmb_theme = QComboBox()
        self.cmb_theme.addItem("", "dark")
        self.cmb_theme.addItem("", "light")
        self.lbl_theme = QLabel()
        gen_form.addRow(self.lbl_theme, self.cmb_theme)

        self.cmb_overwrite = QComboBox()
        self.cmb_overwrite.addItem("", "always")
        self.cmb_overwrite.addItem("", "smart")
        self.lbl_overwrite = QLabel()
        gen_form.addRow(self.lbl_overwrite, self.cmb_overwrite)

        self.spn_timeout = QSpinBox()
        self.spn_timeout.setRange(5, 300)
        self.spn_timeout.setSuffix(" s")
        self.spn_timeout.setFixedWidth(110)
        self.lbl_timeout = QLabel()
        gen_form.addRow(self.lbl_timeout, self.spn_timeout)

        self.chk_show_hidden = QCheckBox()
        self.lbl_display = QLabel()
        gen_form.addRow(self.lbl_display, self.chk_show_hidden)

        self.chk_use_ignore = QCheckBox()
        self.lbl_upload_guard = QLabel()
        gen_form.addRow(self.lbl_upload_guard, self.chk_use_ignore)

        self.txt_ignore = QPlainTextEdit()
        self.txt_ignore.setFixedHeight(74)
        self.lbl_ignore_list = QLabel()
        gen_form.addRow(self.lbl_ignore_list, self.txt_ignore)

        gc_layout.addLayout(gen_form)

        gen_btn_row = QHBoxLayout()
        self.btn_save_gen = QPushButton()
        self.btn_save_gen.setObjectName("PrimaryBtn")
        self.btn_save_gen.clicked.connect(self._save_general_settings)
        gen_btn_row.addWidget(self.btn_save_gen)

        self.btn_reset_ignore = QPushButton()
        self.btn_reset_ignore.clicked.connect(lambda: self.txt_ignore.setPlainText(", ".join(DEFAULT_IGNORE_PATTERNS)))
        gen_btn_row.addWidget(self.btn_reset_ignore)
        gen_btn_row.addStretch()
        gc_layout.addLayout(gen_btn_row)

        right_layout.addWidget(gen_card)

        # Karte 3: Sicherheit & Konfig-Ordner
        sec_card = QFrame()
        sec_card.setObjectName("Card")
        sec_layout = QHBoxLayout(sec_card)
        sec_layout.setContentsMargins(16, 12, 16, 12)

        self.sec_lbl = QLabel()
        self.sec_lbl.setObjectName("MutedLabel")
        self.sec_lbl.setWordWrap(True)
        sec_layout.addWidget(self.sec_lbl, 1)

        self.btn_open_cfg = QPushButton()
        self.btn_open_cfg.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.config_dir)))
        )
        sec_layout.addWidget(self.btn_open_cfg)

        right_layout.addWidget(sec_card)
        right_layout.addStretch()

        scroll.setWidget(right_container)
        root.addWidget(scroll, 1)

    def set_language(self, lang: str) -> None:
        self.lang = lang
        idx_lang = self.cmb_language.findData(lang)
        if idx_lang >= 0:
            self.cmb_language.setCurrentIndex(idx_lang)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        l = self.lang
        self.lbl_servers.setText(tr(l, "set_saved_servers"))
        self.sub_lbl.setText(tr(l, "set_servers_sub"))
        self.btn_new.setText(tr(l, "set_btn_new"))
        self.btn_dup.setText(tr(l, "set_btn_copy"))
        self.btn_del.setText(tr(l, "set_btn_del"))
        self.btn_fz_auto.setText(tr(l, "set_btn_fz"))
        self.btn_fz_auto.setToolTip(tr(l, "set_btn_fz_tip"))
        self.btn_import_file.setText(tr(l, "set_btn_imp"))
        self.btn_import_file.setToolTip(tr(l, "set_btn_imp_tip"))

        self.sc_title.setText(tr(l, "set_card_creds"))
        self.lbl_profile_name.setText(tr(l, "lbl_profile_name"))
        self.inp_name.setPlaceholderText(tr(l, "ph_profile_name"))
        self.lbl_protocol.setText(tr(l, "lbl_protocol"))
        self.lbl_port.setText(tr(l, "lbl_port"))
        self.cmb_protocol.setItemText(0, tr(l, "proto_ftps"))
        self.cmb_protocol.setItemText(1, tr(l, "proto_ftp"))
        self.cmb_protocol.setItemText(2, tr(l, "proto_sftp"))

        self.lbl_host.setText(tr(l, "lbl_host"))
        self.inp_host.setPlaceholderText(tr(l, "ph_host"))
        self.lbl_user.setText(tr(l, "lbl_user"))
        self.inp_user.setPlaceholderText(tr(l, "ph_user"))
        self.lbl_pass.setText(tr(l, "lbl_pass"))
        self.inp_password.setPlaceholderText(tr(l, "ph_pass"))
        self.btn_toggle_pw.setText(tr(l, "btn_hide_pw" if self.btn_toggle_pw.isChecked() else "btn_show_pw"))

        self.lbl_key_file.setText(tr(l, "lbl_key_file"))
        self.inp_key_file.setPlaceholderText(tr(l, "ph_key_file"))
        self.btn_pick_key.setText(tr(l, "btn_pick_key"))
        self.btn_clear_key.setToolTip(tr(l, "tip_clear_key"))
        self.lbl_key_pass.setText(tr(l, "lbl_key_pass"))
        self.inp_key_passphrase.setPlaceholderText(tr(l, "ph_key_pass"))
        self.lbl_ssh_agent.setText(tr(l, "lbl_ssh_agent"))
        self.chk_ssh_agent.setText(tr(l, "chk_ssh_agent"))

        self.lbl_local_dir.setText(tr(l, "lbl_local_dir"))
        self.inp_local_dir.setPlaceholderText(tr(l, "ph_local_dir"))
        self.btn_pick_local.setText(tr(l, "btn_pick_dir"))
        self.lbl_remote_dir.setText(tr(l, "lbl_remote_dir"))
        self.inp_remote_dir.setPlaceholderText(tr(l, "ph_remote_dir"))
        self.lbl_conn_opts.setText(tr(l, "lbl_conn_opts"))
        self.chk_passive.setText(tr(l, "chk_passive"))
        self.chk_strict_tls.setText(tr(l, "chk_strict_tls"))
        self.chk_strict_tls.setToolTip(tr(l, "tip_strict_tls"))

        self.btn_save_profile.setText(tr(l, "btn_save_profile"))
        self.btn_test_conn.setText(tr(l, "btn_test_conn"))
        self.btn_save_and_connect.setText(tr(l, "btn_save_connect"))

        self.gc_title.setText(tr(l, "set_card_general"))
        self.lbl_language.setText(tr(l, "lbl_language"))
        self.lbl_theme.setText(tr(l, "lbl_theme"))
        self.cmb_theme.setItemText(0, tr(l, "theme_dark"))
        self.cmb_theme.setItemText(1, tr(l, "theme_light"))
        self.lbl_overwrite.setText(tr(l, "lbl_overwrite"))
        self.cmb_overwrite.setItemText(0, tr(l, "ow_always"))
        self.cmb_overwrite.setItemText(1, tr(l, "ow_smart"))
        self.lbl_timeout.setText(tr(l, "lbl_timeout"))
        self.lbl_display.setText(tr(l, "lbl_display"))
        self.chk_show_hidden.setText(tr(l, "chk_show_hidden"))
        self.lbl_upload_guard.setText(tr(l, "lbl_upload_guard"))
        self.chk_use_ignore.setText(tr(l, "chk_use_ignore"))
        self.lbl_ignore_list.setText(tr(l, "lbl_ignore_list"))
        self.txt_ignore.setPlaceholderText(tr(l, "ph_ignore_list"))
        self.btn_save_gen.setText(tr(l, "btn_save_general"))
        self.btn_reset_ignore.setText(tr(l, "btn_reset_ignore"))
        self.btn_open_cfg.setText(tr(l, "btn_open_cfg"))

        vault_line = tr(l, "vault_ok" if HAS_KEYRING else "vault_warn")
        cfg_line = tr(l, "cfg_path_line", path=self.store.config_dir)
        self.sec_lbl.setText(f"{vault_line}\n{cfg_line}")

    def _on_toggle_pw(self, checked: bool) -> None:
        self.inp_password.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)
        self.btn_toggle_pw.setText(tr(self.lang, "btn_hide_pw" if checked else "btn_show_pw"))

    def _reload_profile_list(self, select_id: Optional[str] = None) -> None:
        self.profile_list.blockSignals(True)
        self.profile_list.clear()

        target_row = 0
        for idx, prof in enumerate(self.profiles):
            proto_badge = prof.protocol.upper()
            host_info = f" — {prof.host}" if prof.host else ""
            item = QListWidgetItem(f"[{proto_badge}] {prof.name}{host_info}")
            item.setData(Qt.ItemDataRole.UserRole, prof.id)
            self.profile_list.addItem(item)
            if select_id and prof.id == select_id:
                target_row = idx

        self.profile_list.blockSignals(False)

        if self.profiles:
            self.profile_list.setCurrentRow(target_row)
            self._on_profile_selected(target_row)
        else:
            self._current_profile_id = None
            self._clear_profile_form()

    def _clear_profile_form(self) -> None:
        self.inp_name.setText("My FTP Server")
        self.cmb_protocol.setCurrentIndex(0)
        self.spn_port.setValue(21)
        self.inp_host.clear()
        self.inp_user.clear()
        self.inp_password.clear()
        self.inp_key_file.clear()
        self.inp_key_passphrase.clear()
        self.chk_ssh_agent.setChecked(False)
        self.inp_local_dir.clear()
        self.inp_remote_dir.setText("/")
        self.chk_passive.setChecked(True)
        self.chk_strict_tls.setChecked(False)
        self.lbl_test_status.clear()
        self._update_protocol_fields_visibility()

    def _on_profile_selected(self, row: int) -> None:
        if row < 0 or row >= len(self.profiles):
            return
        prof = self.profiles[row]
        self._current_profile_id = prof.id

        self.inp_name.setText(prof.name)
        idx = self.cmb_protocol.findData(prof.protocol)
        self.cmb_protocol.blockSignals(True)
        self.cmb_protocol.setCurrentIndex(max(0, idx))
        self.cmb_protocol.blockSignals(False)

        self.spn_port.setValue(prof.port)
        self.inp_host.setText(prof.host)
        self.inp_user.setText(prof.username)
        self.inp_password.setText(prof.password)
        self.inp_key_file.setText(prof.key_file)
        self.inp_key_passphrase.setText(prof.key_passphrase)
        self.chk_ssh_agent.setChecked(prof.use_ssh_agent)
        self.inp_local_dir.setText(prof.local_default_dir)
        self.inp_remote_dir.setText(prof.remote_default_dir or "/")
        self.chk_passive.setChecked(prof.passive_mode)
        self.chk_strict_tls.setChecked(prof.strict_tls)
        self.lbl_test_status.clear()
        self._update_protocol_fields_visibility()

    def _update_protocol_fields_visibility(self) -> None:
        is_sftp = self.cmb_protocol.currentData() == "sftp"
        self._server_form.setRowVisible(self._row_key_file, is_sftp)
        self._server_form.setRowVisible(self.inp_key_passphrase, is_sftp)
        self._server_form.setRowVisible(self.chk_ssh_agent, is_sftp)
        self.chk_passive.setEnabled(not is_sftp)
        self.chk_strict_tls.setEnabled(self.cmb_protocol.currentData() == "ftps")

    def _on_protocol_changed(self) -> None:
        proto = self.cmb_protocol.currentData()
        curr_port = self.spn_port.value()
        if proto == "sftp" and curr_port == 21:
            self.spn_port.setValue(22)
        elif proto in ("ftp", "ftps") and curr_port == 22:
            self.spn_port.setValue(21)
        self._update_protocol_fields_visibility()

    def _pick_ssh_key_file(self) -> None:
        ssh_dir = os.path.join(os.path.expanduser("~"), ".ssh")
        start_dir = ssh_dir if os.path.isdir(ssh_dir) else os.path.expanduser("~")
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            tr(self.lang, "btn_pick_key"),
            start_dir,
            "SSH Keys (*id_* *.pem *.key *);;All Files (*)",
        )
        if chosen:
            self.inp_key_file.setText(chosen)

    def _pick_default_local_dir(self) -> None:
        start = self.inp_local_dir.text().strip() or os.path.expanduser("~")
        chosen = QFileDialog.getExistingDirectory(self, tr(self.lang, "dlg_pick_local"), start)
        if chosen:
            self.inp_local_dir.setText(chosen)

    def _build_profile_from_form(self, existing_id: Optional[str] = None) -> ServerProfile:
        prof = ServerProfile(
            name=self.inp_name.text().strip() or "Server",
            protocol=str(self.cmb_protocol.currentData()),
            host=self.inp_host.text().strip(),
            port=int(self.spn_port.value()),
            username=self.inp_user.text().strip(),
            password=self.inp_password.text(),
            key_file=self.inp_key_file.text().strip(),
            key_passphrase=self.inp_key_passphrase.text(),
            use_ssh_agent=self.chk_ssh_agent.isChecked(),
            local_default_dir=self.inp_local_dir.text().strip(),
            remote_default_dir=self.inp_remote_dir.text().strip() or "/",
            passive_mode=self.chk_passive.isChecked(),
            strict_tls=self.chk_strict_tls.isChecked(),
        )
        if existing_id:
            prof.id = existing_id
        return prof

    def _create_new_profile(self) -> None:
        new_p = ServerProfile(name=f"Server {len(self.profiles) + 1}")
        self.profiles.append(new_p)
        self.store.save_profiles(self.profiles)
        self._reload_profile_list(select_id=new_p.id)
        self.inp_name.setFocus()
        self.inp_name.selectAll()
        self.profiles_updated.emit()

    def _duplicate_profile(self) -> None:
        if not self._current_profile_id:
            return
        orig = next((p for p in self.profiles if p.id == self._current_profile_id), None)
        if not orig:
            return
        dup = copy.deepcopy(orig)
        dup.id = ServerProfile().id
        dup.name = f"{orig.name} (Copy)"
        self.profiles.append(dup)
        self.store.save_profiles(self.profiles)
        self._reload_profile_list(select_id=dup.id)
        self.profiles_updated.emit()

    def _delete_current_profile(self) -> None:
        if not self._current_profile_id:
            return
        prof = next((p for p in self.profiles if p.id == self._current_profile_id), None)
        if not prof:
            return
        ans = QMessageBox.question(
            self,
            tr(self.lang, "msg_del_prof_title"),
            tr(self.lang, "msg_del_prof_body", name=prof.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.profiles[:] = self.store.delete_profile(self.profiles, prof.id)
        self._reload_profile_list()
        self.profiles_updated.emit()

    def _save_current_profile(self) -> Optional[ServerProfile]:
        if not self.inp_host.text().strip():
            QMessageBox.warning(self, "Host", tr(self.lang, "msg_host_missing"))
            self.inp_host.setFocus()
            return None

        if self._current_profile_id:
            updated = self._build_profile_from_form(existing_id=self._current_profile_id)
            for idx, p in enumerate(self.profiles):
                if p.id == self._current_profile_id:
                    self.profiles[idx] = updated
                    break
        else:
            updated = self._build_profile_from_form()
            self.profiles.append(updated)
            self._current_profile_id = updated.id

        self.store.save_profiles(self.profiles)
        self._reload_profile_list(select_id=updated.id)
        self.lbl_test_status.setText(tr(self.lang, "msg_profile_saved"))
        self.lbl_test_status.setStyleSheet("color: #22c55e; font-weight: 600;")
        self.profiles_updated.emit()
        return updated

    def _save_and_connect(self) -> None:
        saved = self._save_current_profile()
        if saved:
            self.connect_profile_requested.emit(saved.id)

    def _test_connection(self) -> None:
        temp_prof = self._build_profile_from_form(existing_id=self._current_profile_id)
        if not temp_prof.host:
            QMessageBox.warning(self, "Host", tr(self.lang, "msg_host_missing"))
            return

        self.btn_test_conn.setEnabled(False)
        self.lbl_test_status.setText(tr(self.lang, "msg_testing_conn", host=temp_prof.host, port=temp_prof.port))
        self.lbl_test_status.setStyleSheet("color: #38bdf8; font-weight: 600;")

        timeout = int(self.spn_timeout.value())

        def _do_test():
            client = TransferClient(temp_prof, timeout=timeout)
            try:
                pwd = client.connect(max_retries=1)
                _, items = client.list_dir(pwd)
                return pwd, len(items)
            finally:
                client.close()

        self._test_worker = AsyncCallWorker(_do_test, self)
        self._test_worker.succeeded.connect(self._on_test_ok)
        self._test_worker.failed.connect(self._on_test_fail)
        self._test_worker.start()

    def _on_test_ok(self, res) -> None:
        self.btn_test_conn.setEnabled(True)
        pwd, count = res
        self.lbl_test_status.setText(tr(self.lang, "msg_test_ok", pwd=pwd, count=count))
        self.lbl_test_status.setStyleSheet("color: #22c55e; font-weight: 600;")

    def _on_test_fail(self, err: str) -> None:
        self.btn_test_conn.setEnabled(True)
        self.lbl_test_status.setText(tr(self.lang, "msg_test_fail", err=err))
        self.lbl_test_status.setStyleSheet("color: #ef4444; font-weight: 600;")

    def _run_import_dialog_and_merge(
        self,
        source_title: str,
        candidates: List[ServerProfile],
        crypt_pw_count: int = 0,
    ) -> None:
        if not candidates:
            return

        existing_sigs = {ConfigStore.profile_signature(p) for p in self.profiles}
        dlg = ProfileImportDialog(
            source_title=source_title,
            candidates=candidates,
            existing_sigs=existing_sigs,
            crypt_pw_count=crypt_pw_count,
            lang=self.lang,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        chosen = dlg.selected_profiles()
        if not chosen:
            return

        new_list, added, skipped = self.store.merge_profiles(chosen, self.profiles)
        self.profiles[:] = new_list
        if self.profiles:
            self._reload_profile_list(select_id=self.profiles[-1].id)
        self.profiles_updated.emit()

        dup_info = tr(self.lang, "imp_dup_note", skipped=skipped) if skipped else ""
        QMessageBox.information(
            self,
            tr(self.lang, "imp_done_title"),
            tr(self.lang, "imp_done_body", added=added, dup=dup_info),
        )

    def _import_from_local_filezilla(self) -> None:
        fz_path = get_default_filezilla_xml_path()
        if not fz_path:
            ans = QMessageBox.question(
                self,
                tr(self.lang, "imp_fz_missing_title"),
                tr(self.lang, "imp_fz_missing_body"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._import_from_file()
            return

        try:
            candidates, crypt_cnt = parse_filezilla_xml(str(fz_path))
            self._run_import_dialog_and_merge("FileZilla (sitemanager.xml)", candidates, crypt_cnt)
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))

    def _import_from_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr(self.lang, "set_btn_imp"),
            os.path.expanduser("~"),
            "Server Profiles (*.xml *.json);;FileZilla XML (*.xml);;JSON (*.json)",
        )
        if not file_path:
            return

        try:
            if file_path.lower().endswith(".xml"):
                candidates, crypt_cnt = parse_filezilla_xml(file_path)
                self._run_import_dialog_and_merge(os.path.basename(file_path), candidates, crypt_cnt)
            else:
                candidates = self.store.parse_external_json(file_path)
                self._run_import_dialog_and_merge(os.path.basename(file_path), candidates, 0)
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))

    def _load_general_settings_into_form(self) -> None:
        idx_lang = self.cmb_language.findData(self.settings.language)
        self.cmb_language.setCurrentIndex(max(0, idx_lang))

        idx_theme = self.cmb_theme.findData(self.settings.theme)
        self.cmb_theme.setCurrentIndex(max(0, idx_theme))

        idx_ow = self.cmb_overwrite.findData(self.settings.overwrite_mode)
        self.cmb_overwrite.setCurrentIndex(max(0, idx_ow))

        self.spn_timeout.setValue(self.settings.timeout_seconds)
        self.chk_show_hidden.setChecked(self.settings.show_hidden_files)
        self.chk_use_ignore.setChecked(self.settings.use_ignore_filter)
        self.txt_ignore.setPlainText(", ".join(self.settings.ignore_patterns))

    def _save_general_settings(self) -> None:
        self.settings.language = str(self.cmb_language.currentData())
        self.settings.theme = str(self.cmb_theme.currentData())
        self.settings.overwrite_mode = str(self.cmb_overwrite.currentData())
        self.settings.timeout_seconds = int(self.spn_timeout.value())
        self.settings.show_hidden_files = self.chk_show_hidden.isChecked()
        self.settings.use_ignore_filter = self.chk_use_ignore.isChecked()

        raw_ig = self.txt_ignore.toPlainText().replace("\n", ",")
        self.settings.ignore_patterns = [x.strip() for x in raw_ig.split(",") if x.strip()]

        self.store.save_settings(self.settings)
        self.settings_updated.emit()
        QMessageBox.information(
            self,
            tr(self.lang, "msg_gen_saved_title"),
            tr(self.lang, "msg_gen_saved_body"),
        )
