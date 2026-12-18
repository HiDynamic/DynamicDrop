"""
Hauptfenster von DynamicDrop:
Vereint die Menüleiste, die Schnell-Verbindungsleiste (inkl. Live-Sprachumschalter EN/DE),
die Zwei-Spalten-Transferansicht (Lokal <-> Server) sowie die Einstellungen-Seite.
"""

from datetime import datetime
import os
from typing import List, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from dynamicdrop import (
    APP_NAME,
    APP_VERSION,
    GITHUB_URL,
    LICENSE_NAME,
    ORG_LEGAL_NAME,
    ORG_NAME,
    SUPPORT_URL,
    WEBSITE_URL,
)
from dynamicdrop.core.models import RemoteEntry, ServerProfile
from dynamicdrop.core.storage import ConfigStore
from dynamicdrop.core.transfer_client import TransferClient
from dynamicdrop.core.workers import AsyncCallWorker, TransferJobWorker
from dynamicdrop.i18n import tr
from dynamicdrop.ui.file_panes import LocalExplorerPane, RemoteExplorerPane
from dynamicdrop.ui.settings_page import SettingsPage
from dynamicdrop.ui.theme import create_app_icon, format_size, get_stylesheet


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.store = ConfigStore()
        self.settings = self.store.load_settings()
        self.profiles: List[ServerProfile] = self.store.load_profiles()

        self.client: Optional[TransferClient] = None
        self.active_profile: Optional[ServerProfile] = None
        self._nav_worker: Optional[AsyncCallWorker] = None
        self._job_worker: Optional[TransferJobWorker] = None

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} — by {ORG_NAME}")
        self.setWindowIcon(create_app_icon(128))
        self.resize(1240, 780)
        self.setMinimumSize(920, 600)

        self._build_ui()
        self._build_menu_bar()
        self._apply_theme()
        self._retranslate_all()
        self._refresh_profile_combo(select_id=self.settings.last_profile_id)
        self._sync_menu_states()

        if not self.profiles:
            self._append_log(tr(self.lang, "welcome_no_profiles"), "info")
        else:
            self._append_log(tr(self.lang, "welcome_loaded", count=len(self.profiles)), "info")

    @property
    def lang(self) -> str:
        return "de" if self.settings.language == "de" else "en"

    # ==========================================================================
    # UI AUFBAU
    # ==========================================================================

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ---------------- Obere Navigations- & Verbindungsleiste ----------------
        top_bar = QFrame(self)
        top_bar.setObjectName("TopBar")
        tb_layout = QHBoxLayout(top_bar)
        tb_layout.setContentsMargins(14, 10, 14, 10)
        tb_layout.setSpacing(10)

        brand = QLabel(f"⚡ {APP_NAME}")
        brand.setObjectName("BrandTitle")
        tb_layout.addWidget(brand)

        self.btn_tab_transfer = QPushButton()
        self.btn_tab_transfer.setObjectName("NavTabBtn")
        self.btn_tab_transfer.setCheckable(True)
        self.btn_tab_transfer.setChecked(True)

        self.btn_tab_settings = QPushButton()
        self.btn_tab_settings.setObjectName("NavTabBtn")
        self.btn_tab_settings.setCheckable(True)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_group.addButton(self.btn_tab_transfer, 0)
        self._nav_group.addButton(self.btn_tab_settings, 1)
        self._nav_group.idClicked.connect(self._switch_page)

        tb_layout.addWidget(self.btn_tab_transfer)
        tb_layout.addWidget(self.btn_tab_settings)

        tb_layout.addSpacing(12)

        self.lbl_server_combo = QLabel()
        tb_layout.addWidget(self.lbl_server_combo)
        self.cmb_profiles = QComboBox(self)
        self.cmb_profiles.setMinimumWidth(240)
        tb_layout.addWidget(self.cmb_profiles)

        self.btn_connect = QPushButton()
        self.btn_connect.setObjectName("PrimaryBtn")
        self.btn_connect.clicked.connect(self._on_connect_clicked)
        tb_layout.addWidget(self.btn_connect)

        self.btn_disconnect = QPushButton()
        self.btn_disconnect.setEnabled(False)
        self.btn_disconnect.clicked.connect(self.disconnect_server)
        tb_layout.addWidget(self.btn_disconnect)

        tb_layout.addStretch()

        self.lbl_conn_badge = QLabel()
        self.lbl_conn_badge.setStyleSheet("color: #94a3b8; font-weight: 600;")
        tb_layout.addWidget(self.lbl_conn_badge)

        self.btn_lang = QPushButton()
        self.btn_lang.clicked.connect(self._toggle_language)
        tb_layout.addWidget(self.btn_lang)

        main_layout.addWidget(top_bar)

        # ---------------- Hauptbereich (Transfer vs. Einstellungen) ----------------
        self.stack = QStackedWidget(self)

        transfer_page = QWidget(self)
        tp_layout = QVBoxLayout(transfer_page)
        tp_layout.setContentsMargins(12, 12, 12, 12)
        tp_layout.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal, transfer_page)
        self.local_pane = LocalExplorerPane(
            initial_dir=self.settings.last_local_dir,
            show_hidden=self.settings.show_hidden_files,
            lang=self.lang,
            parent=splitter,
        )
        self.remote_pane = RemoteExplorerPane(lang=self.lang, parent=splitter)
        splitter.addWidget(self.local_pane)
        splitter.addWidget(self.remote_pane)
        splitter.setSizes([600, 600])
        tp_layout.addWidget(splitter, 1)

        bottom_card = QFrame(transfer_page)
        bottom_card.setObjectName("Card")
        bc_layout = QVBoxLayout(bottom_card)
        bc_layout.setContentsMargins(12, 8, 12, 8)
        bc_layout.setSpacing(6)

        prog_row = QHBoxLayout()
        self.lbl_transfer_status = QLabel()
        self.lbl_transfer_status.setMinimumWidth(260)
        prog_row.addWidget(self.lbl_transfer_status, 1)

        self.progress_bar = QProgressBar(bottom_card)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(280)
        prog_row.addWidget(self.progress_bar)

        self.lbl_speed = QLabel("")
        self.lbl_speed.setObjectName("MutedLabel")
        self.lbl_speed.setFixedWidth(95)
        self.lbl_speed.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        prog_row.addWidget(self.lbl_speed)

        self.btn_cancel_job = QPushButton()
        self.btn_cancel_job.setObjectName("DangerBtn")
        self.btn_cancel_job.setEnabled(False)
        self.btn_cancel_job.clicked.connect(self._cancel_active_job)
        prog_row.addWidget(self.btn_cancel_job)

        bc_layout.addLayout(prog_row)

        self.log_box = QPlainTextEdit(bottom_card)
        self.log_box.setReadOnly(True)
        self.log_box.setFixedHeight(78)
        bc_layout.addWidget(self.log_box)

        tp_layout.addWidget(bottom_card)

        self.settings_page = SettingsPage(
            store=self.store,
            profiles=self.profiles,
            settings=self.settings,
            parent=self,
        )

        self.stack.addWidget(transfer_page)
        self.stack.addWidget(self.settings_page)
        main_layout.addWidget(self.stack, 1)

        # ---------------- Signale verknüpfen ----------------
        self.local_pane.directory_changed.connect(self._on_local_dir_changed)
        self.local_pane.upload_requested.connect(self._start_upload)
        self.local_pane.download_dropped_requested.connect(self._start_download)

        self.remote_pane.navigate_requested.connect(self._navigate_remote)
        self.remote_pane.refresh_requested.connect(
            lambda: self._navigate_remote(self.remote_pane.current_remote_dir)
        )
        self.remote_pane.upload_dropped_requested.connect(self._start_upload)
        self.remote_pane.download_requested.connect(self._start_download)
        self.remote_pane.mkdir_requested.connect(self._mkdir_remote)
        self.remote_pane.rename_requested.connect(self._rename_remote)
        self.remote_pane.delete_requested.connect(self._start_delete_remote)
        self.remote_pane.chmod_requested.connect(self._start_chmod_remote)

        self.settings_page.profiles_updated.connect(
            lambda: self._refresh_profile_combo(
                select_id=self.cmb_profiles.currentData() or self.settings.last_profile_id
            )
        )
        self.settings_page.settings_updated.connect(self._on_settings_changed)
        self.settings_page.connect_profile_requested.connect(self._connect_profile_by_id)

    def _build_menu_bar(self) -> None:
        mb = self.menuBar()

        # Datei / File
        self.m_file = mb.addMenu("")
        self.act_connect = QAction(self)
        self.act_connect.setShortcut(QKeySequence("Ctrl+K"))
        self.act_connect.triggered.connect(self._on_connect_clicked)
        self.m_file.addAction(self.act_connect)

        self.act_disconnect = QAction(self)
        self.act_disconnect.setShortcut(QKeySequence("Ctrl+D"))
        self.act_disconnect.triggered.connect(self.disconnect_server)
        self.m_file.addAction(self.act_disconnect)

        self.m_file.addSeparator()

        self.act_fz_imp = QAction(self)
        self.act_fz_imp.triggered.connect(
            lambda: (self._switch_page(1), self.settings_page._import_from_local_filezilla())
        )
        self.m_file.addAction(self.act_fz_imp)

        self.act_file_imp = QAction(self)
        self.act_file_imp.triggered.connect(
            lambda: (self._switch_page(1), self.settings_page._import_from_file())
        )
        self.m_file.addAction(self.act_file_imp)

        self.m_file.addSeparator()

        self.act_settings = QAction(self)
        self.act_settings.setShortcut(QKeySequence("Ctrl+,"))
        self.act_settings.triggered.connect(lambda: self._switch_page(1))
        self.m_file.addAction(self.act_settings)

        self.m_file.addSeparator()

        self.act_exit = QAction(self)
        self.act_exit.setShortcut(QKeySequence("Ctrl+Q"))
        self.act_exit.triggered.connect(self.close)
        self.m_file.addAction(self.act_exit)

        # Transfer
        self.m_transfer = mb.addMenu("")
        self.act_upload = QAction(self)
        self.act_upload.setShortcut(QKeySequence("Ctrl+U"))
        self.act_upload.triggered.connect(self.local_pane._emit_selected_upload)
        self.m_transfer.addAction(self.act_upload)

        self.act_download = QAction(self)
        self.act_download.triggered.connect(self.remote_pane._emit_selected_download)
        self.m_transfer.addAction(self.act_download)

        self.act_chmod = QAction(self)
        self.act_chmod.triggered.connect(self.remote_pane._prompt_chmod)
        self.m_transfer.addAction(self.act_chmod)

        self.m_transfer.addSeparator()

        self.act_cancel = QAction(self)
        self.act_cancel.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        self.act_cancel.triggered.connect(self._cancel_active_job)
        self.m_transfer.addAction(self.act_cancel)

        # Ansicht / View
        self.m_view = mb.addMenu("")
        self.act_refresh_all = QAction(self)
        self.act_refresh_all.setShortcut(QKeySequence("F5"))
        self.act_refresh_all.triggered.connect(self._refresh_all_panes)
        self.m_view.addAction(self.act_refresh_all)

        self.act_show_hidden = QAction(self)
        self.act_show_hidden.setCheckable(True)
        self.act_show_hidden.setChecked(self.settings.show_hidden_files)
        self.act_show_hidden.toggled.connect(self._toggle_hidden_files_from_menu)
        self.m_view.addAction(self.act_show_hidden)

        self.act_toggle_theme = QAction(self)
        self.act_toggle_theme.triggered.connect(self._toggle_theme_from_menu)
        self.m_view.addAction(self.act_toggle_theme)

        # Hilfe / Help
        self.m_help = mb.addMenu("")
        self.act_website = QAction(self)
        self.act_website.triggered.connect(lambda: QDesktopServices.openUrl(QUrl(WEBSITE_URL)))
        self.m_help.addAction(self.act_website)

        if GITHUB_URL:
            self.act_github = QAction(self)
            self.act_github.triggered.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_URL)))
            self.m_help.addAction(self.act_github)

        self.act_support = QAction(self)
        self.act_support.triggered.connect(self._show_support_dialog)
        self.m_help.addAction(self.act_support)

        self.m_help.addSeparator()

        self.act_about = QAction(self)
        self.act_about.setShortcut(QKeySequence("F1"))
        self.act_about.triggered.connect(self._show_about_dialog)
        self.m_help.addAction(self.act_about)

    def _toggle_language(self) -> None:
        self.settings.language = "de" if self.lang == "en" else "en"
        self.store.save_settings(self.settings)
        self._retranslate_all()

    def _retranslate_all(self) -> None:
        l = self.lang

        # Top Bar
        self.btn_tab_transfer.setText(tr(l, "tab_transfer"))
        self.btn_tab_settings.setText(tr(l, "tab_settings"))
        self.lbl_server_combo.setText(tr(l, "lbl_server"))
        self.btn_connect.setText(tr(l, "btn_connect"))
        self.btn_disconnect.setText(tr(l, "btn_disconnect"))
        self.btn_lang.setText(tr(l, "btn_lang_label"))
        self.btn_lang.setToolTip(tr(l, "btn_lang_tooltip"))

        if self.client and self.client.connected and self.active_profile:
            self.lbl_conn_badge.setText(
                tr(l, "badge_connected", name=self.active_profile.name, proto=self.active_profile.protocol.upper())
            )
        else:
            self.lbl_conn_badge.setText(tr(l, "badge_disconnected"))

        # Menu Bar
        self.m_file.setTitle(tr(l, "menu_file"))
        self.act_connect.setText(tr(l, "act_connect"))
        self.act_disconnect.setText(tr(l, "act_disconnect"))
        self.act_fz_imp.setText(tr(l, "act_fz_import"))
        self.act_file_imp.setText(tr(l, "act_file_import"))
        self.act_settings.setText(tr(l, "act_settings"))
        self.act_exit.setText(tr(l, "act_exit"))

        self.m_transfer.setTitle(tr(l, "menu_transfer"))
        self.act_upload.setText(tr(l, "act_upload"))
        self.act_download.setText(tr(l, "act_download"))
        self.act_chmod.setText(tr(l, "act_chmod"))
        self.act_cancel.setText(tr(l, "act_cancel"))

        self.m_view.setTitle(tr(l, "menu_view"))
        self.act_refresh_all.setText(tr(l, "act_refresh_all"))
        self.act_show_hidden.setText(tr(l, "act_show_hidden"))
        self.act_toggle_theme.setText(tr(l, "act_toggle_theme"))

        self.m_help.setTitle(tr(l, "menu_help"))
        self.act_website.setText(tr(l, "act_website"))
        if hasattr(self, "act_github"):
            self.act_github.setText(tr(l, "act_github"))
        self.act_support.setText(tr(l, "act_support"))
        self.act_about.setText(tr(l, "act_about", app=APP_NAME))

        # Bottom bar
        if not (self._job_worker and self._job_worker.isRunning()):
            self.lbl_transfer_status.setText(tr(l, "status_ready"))
        self.btn_cancel_job.setText(tr(l, "btn_cancel"))

        # Child panes & settings page
        self.local_pane.set_language(l)
        self.remote_pane.set_language(l)
        self.settings_page.set_language(l)

        if not self.profiles and self.cmb_profiles.count() > 0:
            self.cmb_profiles.setItemText(0, tr(l, "no_server_combo"))

    def _sync_menu_states(self) -> None:
        if not hasattr(self, "act_connect"):
            return
        connected = bool(self.client and self.client.connected)
        busy = bool(self._job_worker and self._job_worker.isRunning())
        has_profiles = bool(self.profiles)

        self.act_connect.setEnabled(has_profiles and not busy)
        self.act_disconnect.setEnabled(connected)
        self.act_upload.setEnabled(connected and not busy)
        self.act_download.setEnabled(connected and not busy)
        self.act_chmod.setEnabled(connected and not busy)
        self.act_cancel.setEnabled(busy)

    def _refresh_all_panes(self) -> None:
        self.local_pane.refresh()
        if self.client and self.client.connected:
            self._navigate_remote(self.remote_pane.current_remote_dir)

    def _toggle_hidden_files_from_menu(self, checked: bool) -> None:
        self.settings.show_hidden_files = checked
        self.store.save_settings(self.settings)
        self.settings_page.chk_show_hidden.setChecked(checked)
        self.local_pane.set_show_hidden(checked)
        if self.client and self.client.connected:
            self._navigate_remote(self.remote_pane.current_remote_dir)

    def _toggle_theme_from_menu(self) -> None:
        new_theme = "light" if self.settings.theme == "dark" else "dark"
        self.settings.theme = new_theme
        self.store.save_settings(self.settings)
        idx = self.settings_page.cmb_theme.findData(new_theme)
        if idx >= 0:
            self.settings_page.cmb_theme.setCurrentIndex(idx)
        self._apply_theme()

    def _show_support_dialog(self) -> None:
        if SUPPORT_URL:
            QDesktopServices.openUrl(QUrl(SUPPORT_URL))
            return
        QMessageBox.information(
            self,
            tr(self.lang, "support_title", app=APP_NAME),
            tr(self.lang, "support_body", app=APP_NAME, url=WEBSITE_URL),
        )

    def _show_about_dialog(self) -> None:
        l = self.lang
        dlg = QDialog(self)
        dlg.setWindowTitle(tr(l, "about_title", app=APP_NAME))
        dlg.setFixedWidth(440)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        top = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setPixmap(create_app_icon(64).pixmap(64, 64))
        top.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        t_lbl = QLabel(f"⚡ {APP_NAME} v{APP_VERSION}")
        t_lbl.setObjectName("SectionTitle")
        title_col.addWidget(t_lbl)
        sub_lbl = QLabel(tr(l, "about_dev", org=ORG_LEGAL_NAME))
        sub_lbl.setObjectName("MutedLabel")
        title_col.addWidget(sub_lbl)
        top.addLayout(title_col, 1)
        layout.addLayout(top)

        desc = QLabel(tr(l, "about_body", lic=LICENSE_NAME, url=WEBSITE_URL))
        desc.setOpenExternalLinks(True)
        desc.setWordWrap(True)
        layout.addWidget(desc)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_ok = QPushButton(tr(l, "btn_close"))
        btn_ok.setObjectName("PrimaryBtn")
        btn_ok.clicked.connect(dlg.accept)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

        dlg.exec()

    # ==========================================================================
    # NAVIGATION & DESIGN
    # ==========================================================================

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        self.btn_tab_transfer.setChecked(idx == 0)
        self.btn_tab_settings.setChecked(idx == 1)

    def _apply_theme(self) -> None:
        app = QApplication.instance()
        if app:
            app.setStyleSheet(get_stylesheet(self.settings.theme))

    def _on_settings_changed(self) -> None:
        self._apply_theme()
        self._retranslate_all()
        if hasattr(self, "act_show_hidden"):
            self.act_show_hidden.setChecked(self.settings.show_hidden_files)
        self.local_pane.set_show_hidden(self.settings.show_hidden_files)
        if self.client and self.client.connected:
            self._navigate_remote(self.remote_pane.current_remote_dir)

    def _on_local_dir_changed(self, new_dir: str) -> None:
        self.settings.last_local_dir = new_dir

    def _refresh_profile_combo(self, select_id: str = "") -> None:
        self.cmb_profiles.clear()
        if not self.profiles:
            self.cmb_profiles.addItem(tr(self.lang, "no_server_combo"), "")
            self.btn_connect.setEnabled(False)
            self._sync_menu_states()
            return

        self.btn_connect.setEnabled(True)
        sel_idx = 0
        for idx, p in enumerate(self.profiles):
            self.cmb_profiles.addItem(f"[{p.protocol.upper()}] {p.name} ({p.host})", p.id)
            if select_id and p.id == select_id:
                sel_idx = idx
        self.cmb_profiles.setCurrentIndex(sel_idx)
        self._sync_menu_states()

    def _append_log(self, message: str, level: str = "info") -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        prefix = {"ok": "✔", "warn": "⚠", "err": "✖"}.get(level, "•")
        self.log_box.appendPlainText(f"[{ts}] {prefix} {message}")
        sb = self.log_box.verticalScrollBar()
        if sb:
            sb.setValue(sb.maximum())

    def _is_busy(self) -> bool:
        return bool(
            (self._nav_worker and self._nav_worker.isRunning())
            or (self._job_worker and self._job_worker.isRunning())
        )

    # ==========================================================================
    # VERBINDUNG AUFBAUEN / TRENNEN / ORDNER WECHSELN
    # ==========================================================================

    def _connect_profile_by_id(self, profile_id: str) -> None:
        self._refresh_profile_combo(select_id=profile_id)
        self._switch_page(0)
        self._on_connect_clicked()

    def _on_connect_clicked(self) -> None:
        if self._is_busy():
            return
        pid = self.cmb_profiles.currentData()
        if not pid:
            self._switch_page(1)
            return

        prof = next((p for p in self.profiles if p.id == pid), None)
        if not prof:
            return

        self.disconnect_server(silent=True)
        self.active_profile = prof
        self.settings.last_profile_id = prof.id
        self.store.save_settings(self.settings)

        if prof.local_default_dir and os.path.isdir(prof.local_default_dir):
            self.local_pane.set_directory(prof.local_default_dir)

        self.client = TransferClient(prof, timeout=self.settings.timeout_seconds)
        self.btn_connect.setEnabled(False)
        self.lbl_conn_badge.setText(tr(self.lang, "badge_connecting", host=prof.host))
        self.lbl_conn_badge.setStyleSheet("color: #38bdf8; font-weight: 600;")
        self._append_log(
            tr(self.lang, "log_connecting", proto=prof.protocol.upper(), user=prof.username, host=prof.host, port=prof.port),
            "info",
        )

        def _connect_and_list():
            assert self.client is not None
            pwd = self.client.connect(max_retries=3)
            canonical, entries = self.client.list_dir(pwd)
            return canonical, entries

        self._nav_worker = AsyncCallWorker(_connect_and_list, self)
        self._nav_worker.succeeded.connect(self._on_connect_succeeded)
        self._nav_worker.failed.connect(self._on_connect_failed)
        self._nav_worker.start()

    def _on_connect_succeeded(self, result) -> None:
        canonical, entries = result
        prof = self.active_profile
        self.btn_connect.setEnabled(True)
        self.btn_disconnect.setEnabled(True)

        if prof:
            self.lbl_conn_badge.setText(
                tr(self.lang, "badge_connected", name=prof.name, proto=prof.protocol.upper())
            )
            self.lbl_conn_badge.setStyleSheet("color: #22c55e; font-weight: 700;")
            self.remote_pane.populate_entries(
                server_label=f"{prof.name} ({prof.host})",
                canonical_path=canonical,
                entries=entries,
                show_hidden=self.settings.show_hidden_files,
            )
            self._append_log(tr(self.lang, "log_connected", host=prof.host, path=canonical), "ok")
        self._sync_menu_states()

    def _on_connect_failed(self, err: str) -> None:
        self.btn_connect.setEnabled(True)
        self.btn_disconnect.setEnabled(False)
        self.lbl_conn_badge.setText(tr(self.lang, "badge_conn_error"))
        self.lbl_conn_badge.setStyleSheet("color: #ef4444; font-weight: 600;")
        self.remote_pane.set_disconnected_state()
        self._append_log(tr(self.lang, "log_conn_failed", err=err), "err")
        self._sync_menu_states()
        QMessageBox.critical(self, tr(self.lang, "dlg_conn_err_title"), err)

    def disconnect_server(self, silent: bool = False) -> None:
        if self._job_worker and self._job_worker.isRunning():
            self._job_worker.request_cancel()
            self._job_worker.wait(1500)
        if self.client:
            self.client.close()
            self.client = None
        self.active_profile = None
        self.btn_disconnect.setEnabled(False)
        self.remote_pane.set_disconnected_state()
        self.lbl_conn_badge.setText(tr(self.lang, "badge_disconnected"))
        self.lbl_conn_badge.setStyleSheet("color: #94a3b8; font-weight: 600;")
        if not silent:
            self._append_log(tr(self.lang, "log_disconnected"), "info")
        self._sync_menu_states()

    def _navigate_remote(self, target_path: str) -> None:
        if not self.client or self._is_busy():
            return
        self.lbl_transfer_status.setText(tr(self.lang, "log_loading_dir", path=target_path))

        def _do_list():
            assert self.client is not None
            return self.client.list_dir(target_path)

        self._nav_worker = AsyncCallWorker(_do_list, self)
        self._nav_worker.succeeded.connect(self._on_remote_listed)
        self._nav_worker.failed.connect(self._on_remote_action_failed)
        self._nav_worker.start()

    def _on_remote_listed(self, result) -> None:
        canonical, entries = result
        prof = self.active_profile
        label = f"{prof.name} ({prof.host})" if prof else "Server"
        self.remote_pane.populate_entries(
            server_label=label,
            canonical_path=canonical,
            entries=entries,
            show_hidden=self.settings.show_hidden_files,
        )
        self.lbl_transfer_status.setText(tr(self.lang, "status_ready"))

    def _on_remote_action_failed(self, err: str) -> None:
        self.lbl_transfer_status.setText(tr(self.lang, "dlg_server_err_title"))
        self._append_log(tr(self.lang, "log_server_err", err=err), "err")
        QMessageBox.warning(self, tr(self.lang, "dlg_server_err_title"), err)

    def _mkdir_remote(self, folder_name: str) -> None:
        if not self.client or self._is_busy():
            return
        curr = self.remote_pane.current_remote_dir

        def _do_mkdir():
            assert self.client is not None
            self.client.make_dir(curr, folder_name)
            return self.client.list_dir(curr)

        self._nav_worker = AsyncCallWorker(_do_mkdir, self)
        self._nav_worker.succeeded.connect(
            lambda res: (
                self._on_remote_listed(res),
                self._append_log(tr(self.lang, "log_mkdir_ok", name=folder_name), "ok"),
            )
        )
        self._nav_worker.failed.connect(self._on_remote_action_failed)
        self._nav_worker.start()

    def _rename_remote(self, old_name: str, new_name: str) -> None:
        if not self.client or self._is_busy():
            return
        curr = self.remote_pane.current_remote_dir

        def _do_rename():
            assert self.client is not None
            self.client.rename_item(curr, old_name, new_name)
            return self.client.list_dir(curr)

        self._nav_worker = AsyncCallWorker(_do_rename, self)
        self._nav_worker.succeeded.connect(
            lambda res: (
                self._on_remote_listed(res),
                self._append_log(tr(self.lang, "log_rename_ok", old=old_name, new=new_name), "ok"),
            )
        )
        self._nav_worker.failed.connect(self._on_remote_action_failed)
        self._nav_worker.start()

    # ==========================================================================
    # UPLOAD / DOWNLOAD / DELETE / CHMOD WORKER
    # ==========================================================================

    def _start_upload(self, local_paths: List[str]) -> None:
        if not self.client or not self.remote_pane.is_connected:
            QMessageBox.information(
                self,
                tr(self.lang, "msg_not_connected_title"),
                tr(self.lang, "msg_not_connected_body"),
            )
            return
        if self._is_busy():
            QMessageBox.information(
                self,
                tr(self.lang, "msg_busy_title"),
                tr(self.lang, "msg_busy_body"),
            )
            return

        worker = TransferJobWorker(
            mode="upload",
            client=self.client,
            remote_dir=self.remote_pane.current_remote_dir,
            settings=self.settings,
            local_paths=local_paths,
            parent=self,
        )
        self._launch_job_worker(worker, tr(self.lang, "log_start_upload", count=len(local_paths)))

    def _start_download(self, entries: List[RemoteEntry]) -> None:
        if not self.client or not self.remote_pane.is_connected or self._is_busy():
            return

        worker = TransferJobWorker(
            mode="download",
            client=self.client,
            remote_dir=self.remote_pane.current_remote_dir,
            settings=self.settings,
            remote_entries=entries,
            local_dest_dir=self.local_pane.current_dir,
            parent=self,
        )
        self._launch_job_worker(worker, tr(self.lang, "log_start_download", count=len(entries)))

    def _start_delete_remote(self, entries: List[RemoteEntry]) -> None:
        if not self.client or not self.remote_pane.is_connected or self._is_busy():
            return

        worker = TransferJobWorker(
            mode="delete",
            client=self.client,
            remote_dir=self.remote_pane.current_remote_dir,
            settings=self.settings,
            remote_entries=entries,
            parent=self,
        )
        self._launch_job_worker(worker, tr(self.lang, "log_start_delete", count=len(entries)))

    def _start_chmod_remote(
        self,
        entries: List[RemoteEntry],
        octal_mode: str,
        recursive: bool,
        scope: str,
    ) -> None:
        if not self.client or not self.remote_pane.is_connected or self._is_busy():
            return

        rec_note = (" (rekursiv)" if self.lang == "de" else " (recursive)") if recursive else ""
        worker = TransferJobWorker(
            mode="chmod",
            client=self.client,
            remote_dir=self.remote_pane.current_remote_dir,
            settings=self.settings,
            remote_entries=entries,
            chmod_octal=octal_mode,
            chmod_recursive=recursive,
            chmod_scope=scope,
            parent=self,
        )
        self._launch_job_worker(
            worker,
            tr(self.lang, "log_start_chmod", mode=octal_mode, rec=rec_note, count=len(entries)),
        )

    def _launch_job_worker(self, worker: TransferJobWorker, start_msg: str) -> None:
        self._job_worker = worker
        self.progress_bar.setValue(0)
        self.lbl_transfer_status.setText(start_msg)
        self.lbl_speed.setText("")
        self.btn_cancel_job.setEnabled(True)
        self.local_pane.btn_upload.setEnabled(False)
        self._append_log(start_msg, "info")

        worker.progress.connect(self._on_job_progress)
        worker.log.connect(self._append_log)
        worker.completed.connect(self._on_job_completed)
        worker.cancelled.connect(self._on_job_cancelled)
        worker.failed.connect(self._on_job_failed)
        worker.start()
        self._sync_menu_states()

    def _on_job_progress(
        self,
        filename: str,
        file_idx: int,
        total_files: int,
        bytes_done: int,
        bytes_total: int,
        speed_bps: float,
    ) -> None:
        pct = min(100, int((bytes_done / max(1, bytes_total)) * 100))
        self.progress_bar.setValue(pct)
        self.lbl_transfer_status.setText(f"[{file_idx}/{total_files}] {filename}")
        self.lbl_speed.setText(f"{format_size(int(speed_bps))}/s")

    def _finish_job_ui(self) -> None:
        self.btn_cancel_job.setEnabled(False)
        self.local_pane.btn_upload.setEnabled(True)
        self.lbl_speed.setText("")
        self._sync_menu_states()

    def _on_job_completed(self, summary: str) -> None:
        mode = self._job_worker.mode if self._job_worker else ""
        self._finish_job_ui()
        self.progress_bar.setValue(100)
        self.lbl_transfer_status.setText(summary)
        self._append_log(summary, "ok")

        if mode == "download":
            self.local_pane.refresh()
        else:
            self._navigate_remote(self.remote_pane.current_remote_dir)

    def _on_job_cancelled(self, msg: str) -> None:
        self._finish_job_ui()
        self.progress_bar.setValue(0)
        self.lbl_transfer_status.setText(msg)
        self._append_log(msg, "warn")
        self._navigate_remote(self.remote_pane.current_remote_dir)

    def _on_job_failed(self, err: str) -> None:
        self._finish_job_ui()
        self.lbl_transfer_status.setText(tr(self.lang, "dlg_transfer_err_title"))
        self._append_log(tr(self.lang, "log_error", err=err), "err")
        QMessageBox.critical(self, tr(self.lang, "dlg_transfer_err_title"), err)

    def _cancel_active_job(self) -> None:
        if self._job_worker and self._job_worker.isRunning():
            self.lbl_transfer_status.setText(tr(self.lang, "log_cancelling"))
            self._job_worker.request_cancel()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.store.save_settings(self.settings)
        self.disconnect_server(silent=True)
        super().closeEvent(event)
