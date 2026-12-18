"""
Einheitlicher, robuster Transfer-Client für FTP, FTPS (TLS mit Session-Reuse) und SFTP.
Enthält Auto-Reconnect, All-Inkl-freundliches Retry, rekursiven Ordner-Upload/-Download/-Delete
sowie Path-Traversal-Schutz für sichere Open-Source-Nutzung.
"""

from datetime import datetime
import fnmatch
from ftplib import FTP, FTP_TLS, error_perm, error_temp
import os
import posixpath
import re
import socket
import ssl
import stat
import threading
import time
from typing import Callable, Dict, List, Optional, Set, Tuple

from dynamicdrop.core.models import AppSettings, RemoteEntry, ServerProfile

try:
    import paramiko
    HAS_PARAMIKO = True
except Exception:
    paramiko = None
    HAS_PARAMIKO = False


class TransferCancelledError(Exception):
    """Wird ausgelöst, wenn der Benutzer eine Übertragung abbricht."""


class ReusableFTP_TLS(FTP_TLS):
    """
    Erweitert Python FTP_TLS um TLS-Session-Reuse auf dem Datenkanal.
    Dadurch funktionieren sowohl All-Inkl/KAS als auch strikte Pure-FTPd/vsftpd-Server problemlos.
    """

    def ntransfercmd(self, cmd, rest=None):
        conn, size = FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            session = getattr(self.sock, "session", None)
            kwargs = {"server_hostname": self.host}
            if session is not None:
                kwargs["session"] = session
            conn = self.context.wrap_socket(conn, **kwargs)
        return conn, size


def matches_ignore(name: str, patterns: List[str]) -> bool:
    """Prüft, ob ein Datei- oder Ordnername einem der Ignorier-Muster entspricht."""
    for pat in patterns:
        clean = pat.strip().rstrip("/\\")
        if not clean:
            continue
        if fnmatch.fnmatch(name, clean) or fnmatch.fnmatch(name.lower(), clean.lower()):
            return True
    return False


def format_mlsd_time(raw: str) -> str:
    """Formatiert YYYYMMDDHHMMSS aus MLSD in lesbares Datum."""
    if len(raw) >= 14 and raw[:14].isdigit():
        try:
            dt = datetime.strptime(raw[:14], "%Y%m%d%H%M%S")
            return dt.strftime("%d.%m.%Y %H:%M")
        except ValueError:
            pass
    return raw


class TransferClient:
    """Kapselt FTP-, FTPS- und SFTP-Verbindungen hinter einer einheitlichen Schnittstelle."""

    def __init__(self, profile: ServerProfile, timeout: int = 30):
        self.profile = profile
        self.timeout = max(5, int(timeout))
        self._lock = threading.RLock()
        self._ftp: Optional[FTP] = None
        self._ssh: Optional["paramiko.SSHClient"] = None
        self._sftp: Optional["paramiko.SFTPClient"] = None
        self._known_remote_dirs: Set[str] = set()
        self.connected = False

    @property
    def is_sftp(self) -> bool:
        return self.profile.protocol.lower() == "sftp"

    @property
    def is_tls(self) -> bool:
        return self.profile.protocol.lower() == "ftps"

    # ---------------- Verbindungsaufbau & Trennen ----------------

    def connect(self, max_retries: int = 3) -> str:
        """Stellt die Verbindung her und gibt das aktuelle Startverzeichnis auf dem Server zurück."""
        with self._lock:
            self.close()
            host = self.profile.host.strip()
            if not host:
                raise ValueError("Kein Host / Servername angegeben.")

            port = int(self.profile.port or (22 if self.is_sftp else 21))
            last_err: Optional[Exception] = None

            for attempt in range(1, max_retries + 1):
                try:
                    if self.is_sftp:
                        return self._connect_sftp(host, port)
                    return self._connect_ftp(host, port)
                except (ConnectionRefusedError, TimeoutError, socket.timeout, OSError, ssl.SSLError, EOFError) as exc:
                    last_err = exc
                    self.close()
                    if attempt < max_retries:
                        time.sleep(2)
                    else:
                        if isinstance(exc, ConnectionRefusedError):
                            raise ConnectionError(
                                f"Verbindung zu {host}:{port} wurde vom Server abgelehnt.\n"
                                "Mögliche Ursachen: Falscher Port, zu viele gleichzeitige FTP-Verbindungen "
                                "oder kurzzeitige Rate-Limit-Sperre beim Hoster."
                            ) from exc
                        raise ConnectionError(f"Verbindung zu {host}:{port} fehlgeschlagen: {exc}") from exc

            raise ConnectionError(f"Verbindung fehlgeschlagen: {last_err}")

    def _connect_ftp(self, host: str, port: int) -> str:
        if self.is_tls:
            if self.profile.strict_tls:
                ctx = ssl.create_default_context()
            else:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            ftp: FTP = ReusableFTP_TLS(context=ctx, timeout=self.timeout)
        else:
            ftp = FTP(timeout=self.timeout)

        ftp.encoding = "utf-8"
        ftp.connect(host, port)
        try:
            ftp.login(self.profile.username, self.profile.password)
            if self.is_tls and isinstance(ftp, FTP_TLS):
                ftp.prot_p()
        except error_perm as auth_err:
            # Wie FileZilla Protocol=0 ("Explizites FTP über TLS falls verfügbar"):
            # Falls ein älterer Server kein AUTH TLS/SSL kennt und strict_tls aus ist -> Fallback auf Plain-FTP
            err_up = str(auth_err).upper()
            if self.is_tls and not self.profile.strict_tls and any(
                tok in err_up for tok in ("AUTH", "TLS", "SSL", "500 ", "502 ", "504 ")
            ) and "530" not in err_up:
                try:
                    ftp.close()
                except Exception:
                    pass
                ftp = FTP(timeout=self.timeout)
                ftp.encoding = "utf-8"
                ftp.connect(host, port)
                ftp.login(self.profile.username, self.profile.password)
            else:
                raise

        ftp.set_pasv(bool(self.profile.passive_mode))

        try:
            ftp.sendcmd("OPTS UTF8 ON")
        except Exception:
            pass

        self._ftp = ftp
        self.connected = True
        self._known_remote_dirs.clear()

        target = (self.profile.remote_default_dir or "/").strip() or "/"
        try:
            ftp.cwd(target)
        except Exception:
            pass
        return ftp.pwd() or "/"

    def _connect_sftp(self, host: str, port: int) -> str:
        if not HAS_PARAMIKO:
            raise RuntimeError("Für SFTP wird das Paket 'paramiko' benötigt.")

        key_path = os.path.expanduser(self.profile.key_file.strip()) if self.profile.key_file.strip() else ""
        if key_path:
            if not os.path.isfile(key_path):
                raise FileNotFoundError(f"SSH Private-Key-Datei wurde nicht gefunden:\n{key_path}")
            try:
                with open(key_path, "rb") as kf:
                    head = kf.read(64)
                if b"PuTTY-User-Key-File" in head:
                    raise ValueError(
                        "Die gewählte Key-Datei ist im PuTTY-Format (.ppk).\n"
                        "Bitte öffne den Key kurz in PuTTYgen -> 'Conversions' -> 'Export OpenSSH key' "
                        "und wähle die exportierte OpenSSH/.pem-Datei aus."
                    )
            except ValueError:
                raise
            except OSError as exc:
                raise PermissionError(f"SSH-Key-Datei konnte nicht gelesen werden:\n{exc}") from exc

        connect_kwargs = {
            "hostname": host,
            "port": port,
            "username": self.profile.username,
            "timeout": self.timeout,
            "banner_timeout": self.timeout,
            "compress": True,
            "allow_agent": bool(self.profile.use_ssh_agent),
            "look_for_keys": bool(self.profile.use_ssh_agent and not key_path),
        }

        if key_path:
            connect_kwargs["key_filename"] = key_path
            if self.profile.key_passphrase:
                connect_kwargs["passphrase"] = self.profile.key_passphrase

        if self.profile.password:
            connect_kwargs["password"] = self.profile.password

        ssh = paramiko.SSHClient()
        ssh.load_system_host_keys()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(**connect_kwargs)
        sftp = ssh.open_sftp()
        self._ssh = ssh
        self._sftp = sftp
        self.connected = True
        self._known_remote_dirs.clear()

        target = (self.profile.remote_default_dir or ".").strip() or "."
        try:
            sftp.chdir(target)
        except Exception:
            sftp.chdir(".")
        return sftp.getcwd() or "/"

    def _ensure_alive(self) -> None:
        if not self.connected:
            self.connect(max_retries=2)
            return
        try:
            if self.is_sftp and self._sftp:
                self._sftp.stat(".")
            elif self._ftp:
                self._ftp.voidcmd("NOOP")
        except Exception:
            self.connect(max_retries=2)

    def close(self) -> None:
        with self._lock:
            self.connected = False
            self._known_remote_dirs.clear()
            if self._ftp is not None:
                try:
                    self._ftp.quit()
                except Exception:
                    try:
                        self._ftp.close()
                    except Exception:
                        pass
                self._ftp = None

            if self._sftp is not None:
                try:
                    self._sftp.close()
                except Exception:
                    pass
                self._sftp = None

            if self._ssh is not None:
                try:
                    self._ssh.close()
                except Exception:
                    pass
                self._ssh = None

    # ---------------- Verzeichnis auflisten ----------------

    def list_dir(self, remote_path: str = "/") -> Tuple[str, List[RemoteEntry]]:
        """Wechselt in remote_path und gibt (aktueller_pfad, sortierte_einträge) zurück."""
        with self._lock:
            self._ensure_alive()
            norm = (remote_path or "/").replace("\\", "/").strip() or "/"

            if self.is_sftp:
                assert self._sftp is not None
                self._sftp.chdir(norm)
                canonical = self._sftp.getcwd() or norm
                entries: List[RemoteEntry] = []
                for attr in self._sftp.listdir_attr("."):
                    if attr.filename in (".", ".."):
                        continue
                    is_d = bool(attr.st_mode and stat.S_ISDIR(attr.st_mode))
                    mtime_str = (
                        datetime.fromtimestamp(attr.st_mtime).strftime("%d.%m.%Y %H:%M")
                        if attr.st_mtime
                        else ""
                    )
                    perm_str = stat.filemode(attr.st_mode) if attr.st_mode else ""
                    entries.append(
                        RemoteEntry(
                            name=attr.filename,
                            is_dir=is_d,
                            size=0 if is_d else int(attr.st_size or 0),
                            modified=mtime_str,
                            permissions=perm_str,
                        )
                    )
            else:
                assert self._ftp is not None
                self._ftp.cwd(norm)
                canonical = self._ftp.pwd() or norm
                entries = self._list_ftp_current_dir()

            entries.sort(key=lambda e: (0 if e.is_dir else 1, e.name.lower()))
            return canonical, entries

    def _list_ftp_current_dir(self) -> List[RemoteEntry]:
        assert self._ftp is not None
        entries: List[RemoteEntry] = []

        # 1. Versuch: Moderner MLSD-Standard (All-Inkl, Pure-FTPd, ProFTPD)
        try:
            for name, facts in self._ftp.mlsd():
                if name in (".", ".."):
                    continue
                ftype = str(facts.get("type", "")).lower()
                if ftype in ("cdir", "pdir"):
                    continue
                is_d = ftype == "dir"
                size = 0 if is_d else int(facts.get("size", 0) or 0)
                mod = format_mlsd_time(str(facts.get("modify", "")))
                perm = str(facts.get("UNIX.mode", facts.get("perm", "")))
                entries.append(RemoteEntry(name=name, is_dir=is_d, size=size, modified=mod, permissions=perm))
            return entries
        except Exception:
            pass

        # 2. Fallback: Klassisches LIST parsen
        raw_lines: List[str] = []
        self._ftp.retrlines("LIST", raw_lines.append)
        unix_re = re.compile(
            r"^([drwxr\-lspbc]{10}\+?)\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(\w+\s+\d+\s+[\d:]+)\s+(.+)$"
        )
        dos_re = re.compile(r"^(\d{2}-\d{2}-\d{2,4}\s+\d{2}:\d{2}[APMapm]{0,2})\s+(<DIR>|\d+)\s+(.+)$")

        for line in raw_lines:
            m_unix = unix_re.match(line)
            if m_unix:
                perms, sz_str, mod_str, fname = m_unix.groups()
                if fname in (".", ".."):
                    continue
                is_d = perms.startswith("d")
                entries.append(
                    RemoteEntry(
                        name=fname,
                        is_dir=is_d,
                        size=0 if is_d else int(sz_str),
                        modified=mod_str,
                        permissions=perms,
                    )
                )
                continue

            m_dos = dos_re.match(line)
            if m_dos:
                mod_str, dir_or_sz, fname = m_dos.groups()
                if fname in (".", ".."):
                    continue
                is_d = dir_or_sz.upper() == "<DIR>"
                entries.append(
                    RemoteEntry(
                        name=fname,
                        is_dir=is_d,
                        size=0 if is_d else int(dir_or_sz),
                        modified=mod_str,
                        permissions="DIR" if is_d else "",
                    )
                )
        return entries

    # ---------------- Ordner erstellen, Umbenennen, Löschen ----------------

    def ensure_remote_dir(self, remote_dir: str) -> None:
        norm = posixpath.normpath(remote_dir.replace("\\", "/"))
        if norm in ("", ".", "/") or norm in self._known_remote_dirs:
            return

        is_abs = norm.startswith("/")
        parts = [p for p in norm.strip("/").split("/") if p]
        curr = "/" if is_abs else ""

        for part in parts:
            curr = posixpath.join(curr, part) if curr else part
            if curr in self._known_remote_dirs:
                continue
            if self.is_sftp:
                assert self._sftp is not None
                try:
                    self._sftp.stat(curr)
                except IOError:
                    self._sftp.mkdir(curr)
            else:
                assert self._ftp is not None
                try:
                    self._ftp.cwd(curr)
                except Exception:
                    try:
                        self._ftp.mkd(curr)
                    except Exception:
                        pass
            self._known_remote_dirs.add(curr)

    def make_dir(self, remote_parent: str, folder_name: str) -> str:
        with self._lock:
            self._ensure_alive()
            clean_name = folder_name.strip().strip("/\\")
            if not clean_name:
                raise ValueError("Ungültiger Ordnername.")
            full = posixpath.join(remote_parent.replace("\\", "/"), clean_name)
            if self.is_sftp:
                assert self._sftp is not None
                self._sftp.mkdir(full)
            else:
                assert self._ftp is not None
                self._ftp.mkd(full)
            self._known_remote_dirs.add(full)
            return full

    def rename_item(self, remote_parent: str, old_name: str, new_name: str) -> None:
        with self._lock:
            self._ensure_alive()
            src = posixpath.join(remote_parent.replace("\\", "/"), old_name)
            dst = posixpath.join(remote_parent.replace("\\", "/"), new_name.strip().strip("/\\"))
            if self.is_sftp:
                assert self._sftp is not None
                self._sftp.rename(src, dst)
            else:
                assert self._ftp is not None
                self._ftp.rename(src, dst)
            self._known_remote_dirs.clear()

    def delete_items(
        self,
        remote_parent: str,
        items: List[RemoteEntry],
        log_cb: Optional[Callable[[str, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> int:
        """Löscht Dateien und (rekursiv) Unterordner auf dem Server."""
        with self._lock:
            self._ensure_alive()
            deleted = 0
            for item in items:
                if cancel_check and cancel_check():
                    raise TransferCancelledError("Löschvorgang abgebrochen.")
                target = posixpath.join(remote_parent.replace("\\", "/"), item.name)
                if item.is_dir:
                    deleted += self._delete_dir_recursive(target, log_cb, cancel_check)
                else:
                    self._delete_single_file(target)
                    deleted += 1
                    if log_cb:
                        log_cb(f"Gelöscht: {target}", "info")
            self._known_remote_dirs.clear()
            return deleted

    def _delete_single_file(self, remote_file: str) -> None:
        if self.is_sftp:
            assert self._sftp is not None
            self._sftp.remove(remote_file)
        else:
            assert self._ftp is not None
            self._ftp.delete(remote_file)

    def _delete_dir_recursive(
        self,
        remote_dir: str,
        log_cb: Optional[Callable[[str, str], None]],
        cancel_check: Optional[Callable[[], bool]],
    ) -> int:
        count = 0
        _, children = self.list_dir(remote_dir)
        for child in children:
            if cancel_check and cancel_check():
                raise TransferCancelledError("Löschvorgang abgebrochen.")
            child_path = posixpath.join(remote_dir, child.name)
            if child.is_dir:
                count += self._delete_dir_recursive(child_path, log_cb, cancel_check)
            else:
                self._delete_single_file(child_path)
                count += 1

        if self.is_sftp:
            assert self._sftp is not None
            self._sftp.rmdir(remote_dir)
        else:
            assert self._ftp is not None
            self._ftp.cwd("..")
            self._ftp.rmd(remote_dir)

        if log_cb:
            log_cb(f"Ordner gelöscht: {remote_dir}", "info")
        return count + 1

    # ---------------- Berechtigungen ändern (CHMOD) ----------------

    def chmod_items(
        self,
        remote_parent: str,
        items: List[RemoteEntry],
        octal_mode: str,
        recursive: bool = False,
        apply_scope: str = "all",  # "all", "dirs_only", "files_only"
        log_cb: Optional[Callable[[str, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> int:
        """
        Ändert Datei-/Ordnerberechtigungen (z. B. '755' oder '644') über SFTP chmod bzw. FTP SITE CHMOD.
        Unterstützt rekursive Anwendung auf Unterordner und/oder Dateien.
        """
        clean_mode = octal_mode.strip().lstrip("0") or "0"
        if not re.fullmatch(r"[0-7]{3,4}", octal_mode.strip()):
            raise ValueError(f"Ungültiger Oktal-CHMOD-Wert: '{octal_mode}' (erwartet z. B. 755 oder 644).")
        mode_int = int(octal_mode.strip(), 8)
        mode_str = octal_mode.strip().zfill(3)

        with self._lock:
            self._ensure_alive()
            changed_count = 0

            def _apply_one(r_path: str, is_d: bool) -> None:
                nonlocal changed_count
                if apply_scope == "dirs_only" and not is_d:
                    return
                if apply_scope == "files_only" and is_d:
                    return

                if self.is_sftp:
                    assert self._sftp is not None
                    self._sftp.chmod(r_path, mode_int)
                else:
                    assert self._ftp is not None
                    try:
                        self._ftp.sendcmd(f"SITE CHMOD {mode_str} {r_path}")
                    except error_perm as exc:
                        err_up = str(exc).upper()
                        if "500" in err_up or "502" in err_up or "UNKNOWN" in err_up or "UNDERSTOOD" in err_up:
                            raise RuntimeError(
                                f"Dieser FTP-Server unterstützt kein 'SITE CHMOD' ({exc})."
                            ) from exc
                        raise

                changed_count += 1
                if log_cb:
                    log_cb(f"CHMOD {mode_str}: {r_path}", "ok")

            def _walk_chmod(base_dir: str, entry_list: List[RemoteEntry]) -> None:
                for entry in entry_list:
                    if cancel_check and cancel_check():
                        raise TransferCancelledError("CHMOD-Vorgang abgebrochen.")
                    full_p = posixpath.join(base_dir.replace("\\", "/"), entry.name)
                    _apply_one(full_p, entry.is_dir)
                    if recursive and entry.is_dir:
                        _, sub_items = self.list_dir(full_p)
                        _walk_chmod(full_p, sub_items)

            _walk_chmod(remote_parent, items)

            try:
                if not self.is_sftp and self._ftp:
                    self._ftp.cwd(remote_parent.replace("\\", "/"))
            except Exception:
                pass

            return changed_count

    # ---------------- Upload (Dateien & ganze Ordner) ----------------

    def upload_items(
        self,
        local_paths: List[str],
        remote_dest_dir: str,
        settings: AppSettings,
        progress_cb: Optional[Callable[[str, int, int, int, int, float], None]] = None,
        log_cb: Optional[Callable[[str, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Tuple[int, int, int]:
        """
        Lädt eine Liste lokaler Dateien und/oder Ordner rekursiv nach remote_dest_dir hoch.
        Rückgabe: (hochgeladene_dateien, übersprungene_dateien, übertragene_bytes)
        """
        # 1. Lokale Dateien sammeln (unter Beachtung des Ignore-Filters)
        queue_items: List[Tuple[str, str, int]] = []  # (local_file, remote_file, size)
        empty_dirs_to_create: List[str] = []
        base_remote = remote_dest_dir.replace("\\", "/")

        for raw_p in local_paths:
            abs_p = os.path.abspath(raw_p)
            if not os.path.exists(abs_p):
                continue
            bname = os.path.basename(abs_p.rstrip("/\\"))

            if os.path.isfile(abs_p):
                sz = os.path.getsize(abs_p)
                queue_items.append((abs_p, posixpath.join(base_remote, bname), sz))
            elif os.path.isdir(abs_p):
                if settings.use_ignore_filter and matches_ignore(bname, settings.ignore_patterns):
                    if log_cb:
                        log_cb(f"Überspringe ignorierten Ordner: {bname}", "warn")
                    continue

                root_remote = posixpath.join(base_remote, bname)
                empty_dirs_to_create.append(root_remote)

                for dirpath, dirnames, filenames in os.walk(abs_p):
                    if settings.use_ignore_filter:
                        dirnames[:] = [
                            d for d in dirnames if not matches_ignore(d, settings.ignore_patterns)
                        ]

                    rel_sub = os.path.relpath(dirpath, abs_p).replace("\\", "/")
                    target_dir = root_remote if rel_sub == "." else posixpath.join(root_remote, rel_sub)
                    if not filenames and not dirnames:
                        empty_dirs_to_create.append(target_dir)

                    for fn in filenames:
                        if settings.use_ignore_filter and matches_ignore(fn, settings.ignore_patterns):
                            continue
                        full_local = os.path.join(dirpath, fn)
                        try:
                            sz = os.path.getsize(full_local)
                        except OSError:
                            continue
                        queue_items.append((full_local, posixpath.join(target_dir, fn), sz))

        total_files = len(queue_items)
        total_bytes = max(1, sum(x[2] for x in queue_items))
        bytes_transferred = 0
        uploaded_count = 0
        skipped_count = 0
        start_ts = time.time()

        with self._lock:
            self._ensure_alive()

            for d in empty_dirs_to_create:
                if cancel_check and cancel_check():
                    raise TransferCancelledError("Upload abgebrochen.")
                self.ensure_remote_dir(d)

            # Optionaler Größen-Cache für Smart-Overwrite
            remote_size_cache: Dict[str, Dict[str, int]] = {}

            for idx, (local_file, remote_file, fsize) in enumerate(queue_items, 1):
                if cancel_check and cancel_check():
                    raise TransferCancelledError("Upload abgebrochen.")

                r_parent = posixpath.dirname(remote_file) or "/"
                r_name = posixpath.basename(remote_file)

                if settings.overwrite_mode == "smart":
                    if r_parent not in remote_size_cache:
                        try:
                            _, existing = self.list_dir(r_parent)
                            remote_size_cache[r_parent] = {e.name: e.size for e in existing if not e.is_dir}
                        except Exception:
                            remote_size_cache[r_parent] = {}
                    if remote_size_cache[r_parent].get(r_name) == fsize:
                        skipped_count += 1
                        bytes_transferred += fsize
                        if progress_cb:
                            elapsed = max(0.05, time.time() - start_ts)
                            progress_cb(r_name, idx, total_files, bytes_transferred, total_bytes, bytes_transferred / elapsed)
                        continue

                self._upload_single_file(
                    local_file=local_file,
                    remote_parent=r_parent,
                    remote_name=r_name,
                    file_idx=idx,
                    total_files=total_files,
                    base_bytes_done=bytes_transferred,
                    total_bytes=total_bytes,
                    start_ts=start_ts,
                    progress_cb=progress_cb,
                    cancel_check=cancel_check,
                )
                bytes_transferred += fsize
                uploaded_count += 1
                if log_cb:
                    log_cb(f"Hochgeladen [{idx}/{total_files}]: {remote_file}", "ok")

        return uploaded_count, skipped_count, bytes_transferred

    def _upload_single_file(
        self,
        local_file: str,
        remote_parent: str,
        remote_name: str,
        file_idx: int,
        total_files: int,
        base_bytes_done: int,
        total_bytes: int,
        start_ts: float,
        progress_cb: Optional[Callable[[str, int, int, int, int, float], None]],
        cancel_check: Optional[Callable[[], bool]],
    ) -> None:
        max_attempts = 2
        for attempt in range(1, max_attempts + 1):
            try:
                self.ensure_remote_dir(remote_parent)
                sent_in_file = 0

                if self.is_sftp:
                    assert self._sftp is not None
                    remote_full = posixpath.join(remote_parent, remote_name)

                    def _sftp_cb(transferred: int, _total: int):
                        if cancel_check and cancel_check():
                            raise TransferCancelledError("Upload abgebrochen.")
                        if progress_cb:
                            now_done = base_bytes_done + transferred
                            elapsed = max(0.05, time.time() - start_ts)
                            progress_cb(remote_name, file_idx, total_files, now_done, total_bytes, now_done / elapsed)

                    self._sftp.put(local_file, remote_full, callback=_sftp_cb)
                else:
                    assert self._ftp is not None
                    self._ftp.cwd(remote_parent)
                    with open(local_file, "rb") as fh:
                        def _ftp_cb(chunk: bytes):
                            nonlocal sent_in_file
                            if cancel_check and cancel_check():
                                raise TransferCancelledError("Upload abgebrochen.")
                            sent_in_file += len(chunk)
                            if progress_cb:
                                now_done = base_bytes_done + sent_in_file
                                elapsed = max(0.05, time.time() - start_ts)
                                progress_cb(
                                    remote_name,
                                    file_idx,
                                    total_files,
                                    now_done,
                                    total_bytes,
                                    now_done / elapsed,
                                )

                        self._ftp.storbinary(f"STOR {remote_name}", fh, blocksize=32768, callback=_ftp_cb)

                if progress_cb:
                    now_done = base_bytes_done + os.path.getsize(local_file)
                    elapsed = max(0.05, time.time() - start_ts)
                    progress_cb(remote_name, file_idx, total_files, now_done, total_bytes, now_done / elapsed)
                return
            except TransferCancelledError:
                # Nach Abbruch Verbindung sauber neu aufbauen, damit der Kanal frei ist
                self.close()
                raise
            except (ssl.SSLError, ConnectionError, OSError, EOFError, error_temp):
                if attempt >= max_attempts:
                    raise
                self.connect(max_retries=2)

    # ---------------- Download (mit Path-Traversal-Schutz) ----------------

    def download_items(
        self,
        remote_parent: str,
        entries: List[RemoteEntry],
        local_dest_dir: str,
        progress_cb: Optional[Callable[[str, int, int, int, int, float], None]] = None,
        log_cb: Optional[Callable[[str, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Tuple[int, int]:
        """Lädt ausgewählte Dateien & Ordner rekursiv vom Server nach local_dest_dir herunter."""
        abs_dest_root = os.path.abspath(local_dest_dir)
        os.makedirs(abs_dest_root, exist_ok=True)

        with self._lock:
            self._ensure_alive()
            dl_queue: List[Tuple[str, str, int]] = []  # (remote_full, local_full, size)

            def _collect(r_base: str, items: List[RemoteEntry], l_base: str):
                for entry in items:
                    if cancel_check and cancel_check():
                        raise TransferCancelledError("Download abgebrochen.")
                    safe_name = os.path.basename(entry.name.strip("/\\"))
                    if not safe_name or safe_name in (".", ".."):
                        continue
                    target_local = os.path.abspath(os.path.join(l_base, safe_name))
                    # Path-Traversal-Schutz: Zielpfad MUSS innerhalb von abs_dest_root liegen!
                    if os.path.commonpath([abs_dest_root, target_local]) != abs_dest_root:
                        raise PermissionError(f"Unsicherer Dateipfad blockiert: {entry.name}")

                    r_full = posixpath.join(r_base.replace("\\", "/"), entry.name)
                    if entry.is_dir:
                        os.makedirs(target_local, exist_ok=True)
                        _, sub_entries = self.list_dir(r_full)
                        _collect(r_full, sub_entries, target_local)
                    else:
                        dl_queue.append((r_full, target_local, entry.size))

            _collect(remote_parent, entries, abs_dest_root)

            total_files = len(dl_queue)
            total_bytes = max(1, sum(x[2] for x in dl_queue))
            bytes_done = 0
            start_ts = time.time()

            for idx, (r_file, l_file, fsize) in enumerate(dl_queue, 1):
                if cancel_check and cancel_check():
                    raise TransferCancelledError("Download abgebrochen.")

                os.makedirs(os.path.dirname(l_file), exist_ok=True)
                r_name = posixpath.basename(r_file)

                if self.is_sftp:
                    assert self._sftp is not None

                    def _sftp_dl_cb(transferred: int, _tot: int):
                        if cancel_check and cancel_check():
                            raise TransferCancelledError("Download abgebrochen.")
                        if progress_cb:
                            now = bytes_done + transferred
                            elapsed = max(0.05, time.time() - start_ts)
                            progress_cb(r_name, idx, total_files, now, total_bytes, now / elapsed)

                    self._sftp.get(r_file, l_file, callback=_sftp_dl_cb)
                else:
                    assert self._ftp is not None
                    rec_in_file = 0
                    with open(l_file, "wb") as fh:
                        def _ftp_dl_cb(chunk: bytes):
                            nonlocal rec_in_file
                            if cancel_check and cancel_check():
                                raise TransferCancelledError("Download abgebrochen.")
                            fh.write(chunk)
                            rec_in_file += len(chunk)
                            if progress_cb:
                                now = bytes_done + rec_in_file
                                elapsed = max(0.05, time.time() - start_ts)
                                progress_cb(r_name, idx, total_files, now, total_bytes, now / elapsed)

                        self._ftp.retrbinary(f"RETR {r_file}", _ftp_dl_cb, blocksize=32768)

                bytes_done += max(fsize, os.path.getsize(l_file) if os.path.exists(l_file) else 0)
                if log_cb:
                    log_cb(f"Heruntergeladen [{idx}/{total_files}]: {r_name}", "ok")

            # Nach Download wieder ins ursprüngliche Verzeichnis wechseln
            try:
                if not self.is_sftp and self._ftp:
                    self._ftp.cwd(remote_parent.replace("\\", "/"))
            except Exception:
                pass

            return total_files, bytes_done
