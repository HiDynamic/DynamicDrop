"""
Zwei-Spalten-Dateiexplorer (Links: Lokaler PC, Rechts: FTP/FTPS/SFTP-Server)
mit echtem Drag & Drop (zwischen beiden Fenstern UND direkt aus dem Datei-Explorer!).
"""

from datetime import datetime
import json
import os
from pathlib import Path
import posixpath
import shutil
from typing import List

from PySide6.QtCore import QFileInfo, QMimeData, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QFileIconProvider,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from dynamicdrop.core.models import RemoteEntry
from dynamicdrop.i18n import tr
from dynamicdrop.ui.chmod_dialog import ChmodDialog
from dynamicdrop.ui.theme import format_size

REMOTE_DRAG_MIME = "application/x-dynamicdrop-remote-items"


# ==============================================================================
# LOKALE DATEI-TABELLE & EXPLORER (LINKS)
# ==============================================================================


class LocalFileTable(QTableWidget):
    """Unterstützt Dragging lokaler Dateien (als echte OS-URLs) und Drop von Remote-Elementen (Download)."""

    remote_items_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(0, 3, parent)
        self.setHorizontalHeaderLabels(["Name", "Size", "Modified"])
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)

        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)

    def selected_local_paths(self) -> List[str]:
        rows = sorted({idx.row() for idx in self.selectedIndexes()})
        paths: List[str] = []
        for r in rows:
            item = self.item(r, 0)
            if not item:
                continue
            p = item.data(Qt.ItemDataRole.UserRole)
            if p and p != "..":
                paths.append(str(p))
        return paths

    def startDrag(self, supportedActions) -> None:
        paths = self.selected_local_paths()
        if not paths:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(REMOTE_DRAG_MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(REMOTE_DRAG_MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        if event.mimeData().hasFormat(REMOTE_DRAG_MIME):
            raw = bytes(event.mimeData().data(REMOTE_DRAG_MIME)).decode("utf-8")
            items_data = json.loads(raw)
            entries = [RemoteEntry(**d) for d in items_data]
            if entries:
                self.remote_items_dropped.emit(entries)
            event.acceptProposedAction()
        else:
            event.ignore()


class LocalExplorerPane(QFrame):
    """Linke Spalte: Lokaler PC mit Navigation, Upload-Button, Drag & Drop und Kontextmenü."""

    upload_requested = Signal(list)
    download_dropped_requested = Signal(list)
    directory_changed = Signal(str)

    def __init__(self, initial_dir: str = "", show_hidden: bool = True, lang: str = "en", parent=None):
        super().__init__(parent)
        self.setObjectName("PaneContainer")
        self._icon_provider = QFileIconProvider()
        self.show_hidden = show_hidden
        self.lang = lang
        self.current_dir = initial_dir if (initial_dir and os.path.isdir(initial_dir)) else str(Path.home())

        self._build_ui()
        self.retranslate_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        top_row = QHBoxLayout()
        self.title_label = QLabel()
        self.title_label.setObjectName("PaneTitle")
        top_row.addWidget(self.title_label)
        top_row.addStretch()

        self.btn_upload = QPushButton()
        self.btn_upload.setObjectName("PrimaryBtn")
        self.btn_upload.clicked.connect(self._emit_selected_upload)
        top_row.addWidget(self.btn_upload)
        layout.addLayout(top_row)

        nav_row = QHBoxLayout()
        nav_row.setSpacing(5)

        self.btn_up = QPushButton("⬆️")
        self.btn_up.setFixedWidth(34)
        self.btn_up.clicked.connect(self.go_up)
        nav_row.addWidget(self.btn_up)

        self.btn_home = QPushButton("🏠")
        self.btn_home.setFixedWidth(34)
        self.btn_home.clicked.connect(lambda: self.set_directory(str(Path.home())))
        nav_row.addWidget(self.btn_home)

        self.path_edit = QLineEdit(self.current_dir)
        self.path_edit.returnPressed.connect(self._on_path_entered)
        nav_row.addWidget(self.path_edit, 1)

        self.btn_browse = QPushButton("📂")
        self.btn_browse.setFixedWidth(36)
        self.btn_browse.clicked.connect(self._choose_folder)
        nav_row.addWidget(self.btn_browse)

        self.btn_refresh = QPushButton("🔄")
        self.btn_refresh.setFixedWidth(36)
        self.btn_refresh.clicked.connect(self.refresh)
        nav_row.addWidget(self.btn_refresh)

        self.btn_mkdir = QPushButton("📁+")
        self.btn_mkdir.setFixedWidth(42)
        self.btn_mkdir.clicked.connect(self._create_local_folder)
        nav_row.addWidget(self.btn_mkdir)

        layout.addLayout(nav_row)

        self.table = LocalFileTable(self)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        self.table.remote_items_dropped.connect(self.download_dropped_requested.emit)
        layout.addWidget(self.table, 1)

        self.info_label = QLabel("")
        self.info_label.setObjectName("MutedLabel")
        layout.addWidget(self.info_label)

    def set_language(self, lang: str) -> None:
        self.lang = lang
        self.retranslate_ui()
        self.refresh()

    def retranslate_ui(self) -> None:
        self.title_label.setText(tr(self.lang, "local_title"))
        self.btn_upload.setText(tr(self.lang, "btn_upload"))
        self.btn_upload.setToolTip(tr(self.lang, "btn_upload_tip"))
        self.btn_up.setToolTip(tr(self.lang, "tip_up"))
        self.btn_home.setToolTip(tr(self.lang, "tip_home"))
        self.btn_browse.setToolTip(tr(self.lang, "tip_browse"))
        self.btn_refresh.setToolTip(tr(self.lang, "tip_refresh"))
        self.btn_mkdir.setToolTip(tr(self.lang, "tip_mkdir_local"))
        self.table.setHorizontalHeaderLabels([
            tr(self.lang, "col_name"),
            tr(self.lang, "col_size"),
            tr(self.lang, "col_modified"),
        ])

    def set_show_hidden(self, show_hidden: bool) -> None:
        self.show_hidden = show_hidden
        self.refresh()

    def set_directory(self, folder: str) -> None:
        norm = os.path.abspath(folder)
        if not os.path.isdir(norm):
            QMessageBox.warning(
                self,
                tr(self.lang, "dlg_not_found_title"),
                tr(self.lang, "dlg_not_found_body", path=norm),
            )
            self.path_edit.setText(self.current_dir)
            return
        self.current_dir = norm
        self.path_edit.setText(self.current_dir)
        self.directory_changed.emit(self.current_dir)
        self.refresh()

    def go_up(self) -> None:
        parent = os.path.dirname(self.current_dir.rstrip("/\\"))
        if parent and os.path.isdir(parent) and parent != self.current_dir:
            self.set_directory(parent)

    def _on_path_entered(self) -> None:
        self.set_directory(self.path_edit.text().strip())

    def _choose_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, tr(self.lang, "dlg_pick_local"), self.current_dir)
        if chosen:
            self.set_directory(chosen)

    def refresh(self) -> None:
        self.path_edit.setText(self.current_dir)
        self.table.setRowCount(0)

        dirs = []
        files = []
        try:
            with os.scandir(self.current_dir) as it:
                for entry in it:
                    if not self.show_hidden and entry.name.startswith("."):
                        continue
                    try:
                        st = entry.stat()
                        is_d = entry.is_dir()
                        mtime = datetime.fromtimestamp(st.st_mtime).strftime("%d.%m.%Y %H:%M")
                        if is_d:
                            dirs.append((entry.name, entry.path, mtime))
                        else:
                            files.append((entry.name, entry.path, st.st_size, mtime))
                    except OSError:
                        continue
        except PermissionError:
            QMessageBox.warning(
                self,
                tr(self.lang, "dlg_perm_title"),
                tr(self.lang, "dlg_perm_body", path=self.current_dir),
            )
            return

        dirs.sort(key=lambda x: x[0].lower())
        files.sort(key=lambda x: x[0].lower())

        parent_dir = os.path.dirname(self.current_dir.rstrip("/\\"))
        has_parent = bool(parent_dir and parent_dir != self.current_dir)
        total_rows = (1 if has_parent else 0) + len(dirs) + len(files)
        self.table.setRowCount(total_rows)

        row = 0
        if has_parent:
            up_item = QTableWidgetItem(self._icon_provider.icon(QFileIconProvider.IconType.Folder), "..")
            up_item.setData(Qt.ItemDataRole.UserRole, "..")
            self.table.setItem(row, 0, up_item)
            self.table.setItem(row, 1, QTableWidgetItem(""))
            self.table.setItem(row, 2, QTableWidgetItem(""))
            row += 1

        folder_tag = tr(self.lang, "tag_folder")
        for name, full_p, mtime in dirs:
            icon = self._icon_provider.icon(QFileInfo(full_p))
            name_item = QTableWidgetItem(icon, name)
            name_item.setData(Qt.ItemDataRole.UserRole, full_p)
            name_item.setData(Qt.ItemDataRole.UserRole + 1, True)
            sz_item = QTableWidgetItem(folder_tag)
            sz_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, sz_item)
            self.table.setItem(row, 2, QTableWidgetItem(mtime))
            row += 1

        for name, full_p, size, mtime in files:
            icon = self._icon_provider.icon(QFileInfo(full_p))
            name_item = QTableWidgetItem(icon, name)
            name_item.setData(Qt.ItemDataRole.UserRole, full_p)
            name_item.setData(Qt.ItemDataRole.UserRole + 1, False)
            sz_item = QTableWidgetItem(format_size(size))
            sz_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, sz_item)
            self.table.setItem(row, 2, QTableWidgetItem(mtime))
            row += 1

        self.info_label.setText(tr(self.lang, "local_counts", dirs=len(dirs), files=len(files)))

    def _on_double_click(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if not item:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if data == "..":
            self.go_up()
        elif data and os.path.isdir(str(data)):
            self.set_directory(str(data))

    def _emit_selected_upload(self) -> None:
        paths = self.table.selected_local_paths()
        if not paths:
            QMessageBox.information(
                self,
                tr(self.lang, "dlg_sel_empty_title"),
                tr(self.lang, "dlg_sel_empty_local"),
            )
            return
        self.upload_requested.emit(paths)

    def _create_local_folder(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            tr(self.lang, "dlg_new_local_title"),
            tr(self.lang, "dlg_folder_name"),
        )
        if ok and name.strip():
            target = os.path.join(self.current_dir, name.strip())
            try:
                os.makedirs(target, exist_ok=False)
                self.refresh()
            except Exception as exc:
                QMessageBox.critical(self, "Error", str(exc))

    def _delete_selected_local(self) -> None:
        paths = self.table.selected_local_paths()
        if not paths:
            return
        ans = QMessageBox.question(
            self,
            tr(self.lang, "dlg_del_local_title"),
            tr(self.lang, "dlg_del_local_body", count=len(paths)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        for p in paths:
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
            except Exception as exc:
                QMessageBox.warning(self, "Error", f"{p}:\n{exc}")
        self.refresh()

    def _show_context_menu(self, pos) -> None:
        menu = QMenu(self)
        paths = self.table.selected_local_paths()

        if paths:
            act_up = QAction(tr(self.lang, "ctx_upload"), self)
            act_up.triggered.connect(lambda: self.upload_requested.emit(paths))
            menu.addAction(act_up)
            menu.addSeparator()

            act_del = QAction(tr(self.lang, "ctx_del_local"), self)
            act_del.triggered.connect(self._delete_selected_local)
            menu.addAction(act_del)

        act_mkdir = QAction(tr(self.lang, "ctx_mkdir"), self)
        act_mkdir.triggered.connect(self._create_local_folder)
        menu.addAction(act_mkdir)

        act_open_exp = QAction(tr(self.lang, "ctx_open_fm"), self)
        act_open_exp.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.current_dir)))
        menu.addAction(act_open_exp)

        act_ref = QAction(tr(self.lang, "ctx_refresh"), self)
        act_ref.triggered.connect(self.refresh)
        menu.addAction(act_ref)

        menu.exec(self.table.viewport().mapToGlobal(pos))


# ==============================================================================
# SERVER DATEI-TABELLE & EXPLORER (RECHTS)
# ==============================================================================


class RemoteFileTable(QTableWidget):
    local_files_dropped = Signal(list)
    drop_hover_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(0, 4, parent)
        self.setHorizontalHeaderLabels(["Name", "Size", "Modified", "Permissions"])
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)

        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)

    def selected_remote_entries(self) -> List[RemoteEntry]:
        rows = sorted({idx.row() for idx in self.selectedIndexes()})
        entries: List[RemoteEntry] = []
        for r in rows:
            item = self.item(r, 0)
            if not item:
                continue
            entry = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(entry, RemoteEntry):
                entries.append(entry)
        return entries

    def startDrag(self, supportedActions) -> None:
        entries = self.selected_remote_entries()
        if not entries:
            return
        payload = [
            {
                "name": e.name,
                "is_dir": e.is_dir,
                "size": e.size,
                "modified": e.modified,
                "permissions": e.permissions,
            }
            for e in entries
        ]
        mime = QMimeData()
        mime.setData(REMOTE_DRAG_MIME, json.dumps(payload).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            local_paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if local_paths:
                self.drop_hover_changed.emit(True)
                event.acceptProposedAction()
                return
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self.drop_hover_changed.emit(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self.drop_hover_changed.emit(False)
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile() and os.path.exists(u.toLocalFile())]
            if paths:
                self.local_files_dropped.emit(paths)
                event.acceptProposedAction()
                return
        event.ignore()


class RemoteExplorerPane(QFrame):
    """Rechte Spalte: Remote FTP/FTPS/SFTP-Server-Ansicht."""

    navigate_requested = Signal(str)
    refresh_requested = Signal()
    download_requested = Signal(list)
    upload_dropped_requested = Signal(list)
    mkdir_requested = Signal(str)
    rename_requested = Signal(str, str)
    delete_requested = Signal(list)
    chmod_requested = Signal(list, str, bool, str)

    def __init__(self, lang: str = "en", parent=None):
        super().__init__(parent)
        self.setObjectName("PaneContainer")
        self._icon_provider = QFileIconProvider()
        self.lang = lang
        self.current_remote_dir = "/"
        self.is_connected = False
        self._last_server_label = ""
        self._last_entries: List[RemoteEntry] = []
        self._last_show_hidden = True

        self._build_ui()
        self.retranslate_ui()
        self.set_disconnected_state()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        top_row = QHBoxLayout()
        self.title_label = QLabel()
        self.title_label.setObjectName("PaneTitle")
        top_row.addWidget(self.title_label)
        top_row.addStretch()

        self.btn_download = QPushButton()
        self.btn_download.clicked.connect(self._emit_selected_download)
        top_row.addWidget(self.btn_download)

        self.btn_chmod = QPushButton()
        self.btn_chmod.clicked.connect(self._prompt_chmod)
        top_row.addWidget(self.btn_chmod)

        self.btn_delete = QPushButton()
        self.btn_delete.setObjectName("DangerBtn")
        self.btn_delete.clicked.connect(self._emit_selected_delete)
        top_row.addWidget(self.btn_delete)
        layout.addLayout(top_row)

        nav_row = QHBoxLayout()
        nav_row.setSpacing(5)

        self.btn_up = QPushButton("⬆️")
        self.btn_up.setFixedWidth(34)
        self.btn_up.clicked.connect(self.go_up)
        nav_row.addWidget(self.btn_up)

        self.path_edit = QLineEdit("/")
        self.path_edit.returnPressed.connect(lambda: self.navigate_requested.emit(self.path_edit.text().strip() or "/"))
        nav_row.addWidget(self.path_edit, 1)

        self.btn_refresh = QPushButton("🔄")
        self.btn_refresh.setFixedWidth(36)
        self.btn_refresh.clicked.connect(self.refresh_requested.emit)
        nav_row.addWidget(self.btn_refresh)

        self.btn_mkdir = QPushButton("📁+")
        self.btn_mkdir.setFixedWidth(42)
        self.btn_mkdir.clicked.connect(self._prompt_mkdir)
        nav_row.addWidget(self.btn_mkdir)

        layout.addLayout(nav_row)

        self.table = RemoteFileTable(self)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        self.table.local_files_dropped.connect(self.upload_dropped_requested.emit)
        self.table.drop_hover_changed.connect(self._set_drop_highlight)
        layout.addWidget(self.table, 1)

        self.info_label = QLabel("")
        self.info_label.setObjectName("MutedLabel")
        layout.addWidget(self.info_label)

    def set_language(self, lang: str) -> None:
        self.lang = lang
        self.retranslate_ui()
        if self.is_connected:
            self.populate_entries(
                self._last_server_label,
                self.current_remote_dir,
                self._last_entries,
                self._last_show_hidden,
            )
        else:
            self.set_disconnected_state()

    def retranslate_ui(self) -> None:
        self.btn_download.setText(tr(self.lang, "btn_download"))
        self.btn_download.setToolTip(tr(self.lang, "btn_download_tip"))
        self.btn_chmod.setText(tr(self.lang, "btn_chmod"))
        self.btn_chmod.setToolTip(tr(self.lang, "btn_chmod_tip"))
        self.btn_delete.setText(tr(self.lang, "btn_delete"))
        self.btn_up.setToolTip(tr(self.lang, "tip_remote_up"))
        self.btn_refresh.setToolTip(tr(self.lang, "tip_remote_refresh"))
        self.btn_mkdir.setToolTip(tr(self.lang, "tip_remote_mkdir"))
        self.table.setHorizontalHeaderLabels([
            tr(self.lang, "col_name"),
            tr(self.lang, "col_size"),
            tr(self.lang, "col_modified"),
            tr(self.lang, "col_perms"),
        ])

    def _set_drop_highlight(self, active: bool) -> None:
        self.setProperty("dropActive", "true" if active else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def set_disconnected_state(self) -> None:
        self.is_connected = False
        self.current_remote_dir = "/"
        self._last_entries = []
        self.title_label.setText(tr(self.lang, "remote_title_disc"))
        self.path_edit.setText("/")
        self.table.setRowCount(0)
        for w in (
            self.btn_download,
            self.btn_chmod,
            self.btn_delete,
            self.btn_up,
            self.path_edit,
            self.btn_refresh,
            self.btn_mkdir,
        ):
            w.setEnabled(False)
        self.info_label.setText(tr(self.lang, "remote_hint_disc"))

    def populate_entries(
        self,
        server_label: str,
        canonical_path: str,
        entries: List[RemoteEntry],
        show_hidden: bool = True,
    ) -> None:
        self.is_connected = True
        self._last_server_label = server_label
        self._last_entries = entries
        self._last_show_hidden = show_hidden
        self.current_remote_dir = canonical_path or "/"
        self.title_label.setText(tr(self.lang, "remote_title_conn", label=server_label))
        self.path_edit.setText(self.current_remote_dir)

        for w in (
            self.btn_download,
            self.btn_chmod,
            self.btn_delete,
            self.btn_up,
            self.path_edit,
            self.btn_refresh,
            self.btn_mkdir,
        ):
            w.setEnabled(True)

        visible = [e for e in entries if show_hidden or not e.name.startswith(".")]
        has_parent = self.current_remote_dir not in ("/", "")
        self.table.setRowCount((1 if has_parent else 0) + len(visible))

        folder_icon = self._icon_provider.icon(QFileIconProvider.IconType.Folder)
        file_icon = self._icon_provider.icon(QFileIconProvider.IconType.File)

        row = 0
        if has_parent:
            up_item = QTableWidgetItem(folder_icon, "..")
            up_item.setData(Qt.ItemDataRole.UserRole, "..")
            self.table.setItem(row, 0, up_item)
            self.table.setItem(row, 1, QTableWidgetItem(""))
            self.table.setItem(row, 2, QTableWidgetItem(""))
            self.table.setItem(row, 3, QTableWidgetItem(""))
            row += 1

        dir_cnt = 0
        file_cnt = 0
        folder_tag = tr(self.lang, "tag_folder")
        for entry in visible:
            icon = folder_icon if entry.is_dir else file_icon
            name_item = QTableWidgetItem(icon, entry.name)
            name_item.setData(Qt.ItemDataRole.UserRole, entry)

            if entry.is_dir:
                dir_cnt += 1
                sz_text = folder_tag
            else:
                file_cnt += 1
                sz_text = format_size(entry.size)

            sz_item = QTableWidgetItem(sz_text)
            sz_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, sz_item)
            self.table.setItem(row, 2, QTableWidgetItem(entry.modified))
            self.table.setItem(row, 3, QTableWidgetItem(entry.permissions))
            row += 1

        self.info_label.setText(tr(self.lang, "remote_counts", dirs=dir_cnt, files=file_cnt))

    def go_up(self) -> None:
        if not self.is_connected:
            return
        parent = posixpath.dirname(self.current_remote_dir.rstrip("/")) or "/"
        self.navigate_requested.emit(parent)

    def _on_double_click(self, row: int, _col: int) -> None:
        if not self.is_connected:
            return
        item = self.table.item(row, 0)
        if not item:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if data == "..":
            self.go_up()
        elif isinstance(data, RemoteEntry) and data.is_dir:
            next_path = posixpath.join(self.current_remote_dir, data.name)
            self.navigate_requested.emit(next_path)

    def _emit_selected_download(self) -> None:
        entries = self.table.selected_remote_entries()
        if not entries:
            QMessageBox.information(
                self,
                tr(self.lang, "dlg_sel_empty_title"),
                tr(self.lang, "dlg_sel_empty_dl"),
            )
            return
        self.download_requested.emit(entries)

    def _emit_selected_delete(self) -> None:
        entries = self.table.selected_remote_entries()
        if not entries:
            QMessageBox.information(
                self,
                tr(self.lang, "dlg_sel_empty_title"),
                tr(self.lang, "dlg_sel_empty_del"),
            )
            return
        names_preview = ", ".join(e.name for e in entries[:5])
        if len(entries) > 5:
            names_preview += f" (+{len(entries) - 5})"
        ans = QMessageBox.warning(
            self,
            tr(self.lang, "dlg_del_remote_title"),
            tr(self.lang, "dlg_del_remote_body", count=len(entries), preview=names_preview),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.delete_requested.emit(entries)

    def _prompt_mkdir(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            tr(self.lang, "dlg_new_remote_title"),
            tr(self.lang, "dlg_new_remote_prompt"),
        )
        if ok and name.strip():
            self.mkdir_requested.emit(name.strip())

    def _prompt_rename(self, entry: RemoteEntry) -> None:
        new_name, ok = QInputDialog.getText(
            self,
            tr(self.lang, "dlg_rename_title"),
            tr(self.lang, "dlg_rename_prompt"),
            text=entry.name,
        )
        if ok and new_name.strip() and new_name.strip() != entry.name:
            self.rename_requested.emit(entry.name, new_name.strip())

    def _prompt_chmod(self) -> None:
        entries = self.table.selected_remote_entries()
        if not entries:
            QMessageBox.information(
                self,
                tr(self.lang, "dlg_sel_empty_title"),
                tr(self.lang, "dlg_sel_empty_chmod"),
            )
            return
        dlg = ChmodDialog(entries, lang=self.lang, parent=self)
        if dlg.exec() == ChmodDialog.DialogCode.Accepted:
            code, recursive, scope = dlg.result_values()
            self.chmod_requested.emit(entries, code, recursive, scope)

    def _show_context_menu(self, pos) -> None:
        if not self.is_connected:
            return
        menu = QMenu(self)
        entries = self.table.selected_remote_entries()

        if entries:
            act_dl = QAction(tr(self.lang, "ctx_download"), self)
            act_dl.triggered.connect(lambda: self.download_requested.emit(entries))
            menu.addAction(act_dl)

            act_chmod = QAction(tr(self.lang, "ctx_chmod"), self)
            act_chmod.triggered.connect(self._prompt_chmod)
            menu.addAction(act_chmod)

            if len(entries) == 1:
                act_ren = QAction(tr(self.lang, "ctx_rename"), self)
                act_ren.triggered.connect(lambda: self._prompt_rename(entries[0]))
                menu.addAction(act_ren)

                full_p = posixpath.join(self.current_remote_dir, entries[0].name)
                act_copy = QAction(tr(self.lang, "ctx_copy_path"), self)
                act_copy.triggered.connect(lambda: self._copy_to_clipboard(full_p))
                menu.addAction(act_copy)

            menu.addSeparator()
            act_del = QAction(tr(self.lang, "ctx_del_remote"), self)
            act_del.triggered.connect(self._emit_selected_delete)
            menu.addAction(act_del)
            menu.addSeparator()

        act_mkdir = QAction(tr(self.lang, "ctx_mkdir"), self)
        act_mkdir.triggered.connect(self._prompt_mkdir)
        menu.addAction(act_mkdir)

        act_ref = QAction(tr(self.lang, "ctx_refresh"), self)
        act_ref.triggered.connect(self.refresh_requested.emit)
        menu.addAction(act_ref)

        menu.exec(self.table.viewport().mapToGlobal(pos))

    @staticmethod
    def _copy_to_clipboard(text: str) -> None:
        cb = QApplication.clipboard()
        if cb:
            cb.setText(text)
