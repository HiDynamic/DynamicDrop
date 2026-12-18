"""
Qt-Hintergrund-Worker (QThread), damit die Oberfläche bei Verbindungen,
Ordnerwechseln, Uploads und Downloads jederzeit flüssig reagiert.
"""

from typing import Any, Callable, List
from PySide6.QtCore import QThread, Signal

from dynamicdrop.core.models import AppSettings, RemoteEntry
from dynamicdrop.core.transfer_client import TransferCancelledError, TransferClient


class AsyncCallWorker(QThread):
    """Generischer QThread für kurze Server-Aktionen (Verbinden, Ordner auflisten, Mkdir, Rename)."""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], Any], parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn()
            self.succeeded.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class TransferJobWorker(QThread):
    """QThread für Datei-Uploads, Downloads und rekursives Löschen mit Fortschritts-Signalen & Abbruch."""

    progress = Signal(str, int, int, object, object, float)  # filename, idx, total, bytes_done, bytes_total, speed
    log = Signal(str, str)  # message, level
    completed = Signal(str)  # summary text
    cancelled = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        mode: str,  # "upload", "download", "delete", "chmod"
        client: TransferClient,
        remote_dir: str,
        settings: AppSettings,
        local_paths: List[str] = None,
        remote_entries: List[RemoteEntry] = None,
        local_dest_dir: str = "",
        chmod_octal: str = "755",
        chmod_recursive: bool = False,
        chmod_scope: str = "all",
        parent=None,
    ):
        super().__init__(parent)
        self.mode = mode
        self.client = client
        self.remote_dir = remote_dir
        self.settings = settings
        self.local_paths = local_paths or []
        self.remote_entries = remote_entries or []
        self.local_dest_dir = local_dest_dir
        self.chmod_octal = chmod_octal
        self.chmod_recursive = chmod_recursive
        self.chmod_scope = chmod_scope
        self._cancel_requested = False

    def request_cancel(self) -> None:
        self._cancel_requested = True

    def _is_cancelled(self) -> bool:
        return self._cancel_requested

    def run(self) -> None:
        try:
            if self.mode == "upload":
                up_cnt, skip_cnt, total_b = self.client.upload_items(
                    local_paths=self.local_paths,
                    remote_dest_dir=self.remote_dir,
                    settings=self.settings,
                    progress_cb=lambda f, i, t, bd, bt, sp: self.progress.emit(f, i, t, bd, bt, sp),
                    log_cb=lambda msg, lvl: self.log.emit(msg, lvl),
                    cancel_check=self._is_cancelled,
                )
                skip_note = f" ({skip_cnt} unverändert übersprungen)" if skip_cnt else ""
                self.completed.emit(f"Upload abgeschlossen: {up_cnt} Datei(en) übertragen{skip_note}.")
            elif self.mode == "download":
                dl_cnt, _ = self.client.download_items(
                    remote_parent=self.remote_dir,
                    entries=self.remote_entries,
                    local_dest_dir=self.local_dest_dir,
                    progress_cb=lambda f, i, t, bd, bt, sp: self.progress.emit(f, i, t, bd, bt, sp),
                    log_cb=lambda msg, lvl: self.log.emit(msg, lvl),
                    cancel_check=self._is_cancelled,
                )
                self.completed.emit(f"Download abgeschlossen: {dl_cnt} Datei(en) heruntergeladen.")
            elif self.mode == "delete":
                del_cnt = self.client.delete_items(
                    remote_parent=self.remote_dir,
                    items=self.remote_entries,
                    log_cb=lambda msg, lvl: self.log.emit(msg, lvl),
                    cancel_check=self._is_cancelled,
                )
                self.completed.emit(f"{del_cnt} Element(e) auf dem Server gelöscht.")
            elif self.mode == "chmod":
                ch_cnt = self.client.chmod_items(
                    remote_parent=self.remote_dir,
                    items=self.remote_entries,
                    octal_mode=self.chmod_octal,
                    recursive=self.chmod_recursive,
                    apply_scope=self.chmod_scope,
                    log_cb=lambda msg, lvl: self.log.emit(msg, lvl),
                    cancel_check=self._is_cancelled,
                )
                self.completed.emit(f"CHMOD {self.chmod_octal} auf {ch_cnt} Element(e) angewendet.")
        except TransferCancelledError as c_exc:
            self.cancelled.emit(str(c_exc))
        except Exception as exc:
            self.failed.emit(str(exc))
