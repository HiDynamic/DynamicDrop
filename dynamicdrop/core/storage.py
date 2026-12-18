"""
Sichere Einstellungs- und Profilverwaltung für DynamicDrop.
- Konfigurationsdateien liegen außerhalb des Git-Repos im Benutzerprofil (%APPDATA%/DynamicDrop bzw. ~/.config/DynamicDrop).
- Passwörter werden verschlüsselt im Betriebssystem-Tresor (Windows Credential Manager / macOS Keychain / SecretService) via `keyring` gespeichert.
- Enthält vollständigen Importer für FileZilla (sitemanager.xml / Export-XML) sowie JSON-Profile.
"""

import base64
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Optional, Tuple

from dynamicdrop import APP_NAME
from dynamicdrop.core.models import AppSettings, ServerProfile

try:
    import keyring
    HAS_KEYRING = True
except Exception:
    keyring = None
    HAS_KEYRING = False

KEYRING_SERVICE = "HiDynamic.DynamicDrop"


def get_config_dir() -> Path:
    """Gibt den plattformspezifischen AppData-Ordner zurück (niemals im Git-Projektordner!)."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        cfg_dir = Path(base) / APP_NAME
    elif sys.platform == "darwin":
        cfg_dir = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        cfg_dir = Path(base) / APP_NAME

    cfg_dir.mkdir(parents=True, exist_ok=True)
    return cfg_dir


def get_default_filezilla_xml_path() -> Optional[Path]:
    """Sucht plattformübergreifend nach einer lokalen FileZilla sitemanager.xml Datei."""
    candidates: List[Path] = []
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "FileZilla" / "sitemanager.xml")
    candidates.extend(
        [
            Path.home() / ".config" / "filezilla" / "sitemanager.xml",
            Path.home() / ".filezilla" / "sitemanager.xml",
            Path.home() / "Library" / "Application Support" / "FileZilla" / "sitemanager.xml",
        ]
    )
    for c in candidates:
        if c.is_file():
            return c
    return None


def parse_filezilla_remote_dir(raw: str) -> str:
    """
    Dekodiert das interne FileZilla-CServerPath-Format (z. B. '1 0 12 hidynamic.de' -> '/hidynamic.de'
    oder '1 0 3 var 3 www' -> '/var/www'). Unterstützt auch Ordnernamen mit Leerzeichen.
    """
    s = (raw or "").strip()
    if not s:
        return "/"
    if s.startswith("/"):
        return s

    try:
        pos = 0
        n = len(s)

        sp1 = s.find(" ", pos)
        if sp1 == -1:
            return "/"
        int(s[pos:sp1])  # ServerType
        pos = sp1 + 1

        sp2 = s.find(" ", pos)
        if sp2 == -1:
            return "/"
        prefix_len = int(s[pos:sp2])
        pos = sp2 + 1 + prefix_len
        if prefix_len > 0 and pos < n and s[pos] == " ":
            pos += 1

        segments: List[str] = []
        while pos < n:
            while pos < n and s[pos] == " ":
                pos += 1
            if pos >= n:
                break
            sp = s.find(" ", pos)
            if sp == -1:
                break
            seg_len = int(s[pos:sp])
            seg_start = sp + 1
            seg = s[seg_start : seg_start + seg_len]
            segments.append(seg)
            pos = seg_start + seg_len

        return "/" + "/".join(segments) if segments else "/"
    except Exception:
        return "/"


def parse_filezilla_xml(xml_path: str) -> Tuple[List[ServerProfile], int]:
    """
    Liest Server-Profile aus einer FileZilla XML-Datei (sitemanager.xml oder FileZilla-Export).
    Rückgabe: (gefundene_profile, anzahl_masterpasswort_geschützter_einträge)
    """
    tree = ET.parse(xml_path)
    root = tree.getroot()

    profiles: List[ServerProfile] = []
    crypt_pw_count = 0

    def _walk_container(elem: ET.Element, folder_prefix: str = "") -> None:
        nonlocal crypt_pw_count
        for child in elem:
            tag = child.tag.strip()
            if tag == "Folder":
                folder_name = (child.text or "").strip()
                next_prefix = f"{folder_prefix}{folder_name} / " if folder_name else folder_prefix
                _walk_container(child, next_prefix)
            elif tag == "Server":
                host = (child.findtext("Host") or "").strip()
                if not host:
                    continue

                raw_name = (child.findtext("Name") or "").strip()
                if not raw_name:
                    # Ältere FileZilla-Versionen hatten den Namen teils als Text am Ende des <Server>-Tags
                    raw_name = host
                full_name = f"{folder_prefix}{raw_name}"

                fz_proto = (child.findtext("Protocol") or "0").strip()
                raw_port = (child.findtext("Port") or "").strip()

                # FileZilla ServerProtocol Mapping:
                # 1 = SFTP, 6 = Plain FTP (unverschlüsselt), 0/3/4 = FTPS (TLS)
                if fz_proto == "1":
                    protocol = "sftp"
                    default_port = 22
                elif fz_proto == "6":
                    protocol = "ftp"
                    default_port = 21
                else:
                    protocol = "ftps"
                    default_port = 990 if fz_proto == "3" else 21

                try:
                    port = int(raw_port) if raw_port else default_port
                except ValueError:
                    port = default_port

                # Falls jemand in FileZilla Port 22 mit Protokoll 0 eingetragen hat, Port beibehalten
                username = (child.findtext("User") or "").strip()

                password = ""
                pass_el = child.find("Pass")
                if pass_el is not None and pass_el.text:
                    enc = pass_el.attrib.get("encoding", "").strip().lower()
                    if enc == "base64":
                        try:
                            password = base64.b64decode(pass_el.text.strip()).decode("utf-8", errors="replace")
                        except Exception:
                            password = ""
                    elif enc == "crypt":
                        # Durch FileZilla Master-Passwort verschlüsselt
                        crypt_pw_count += 1
                        password = ""
                    else:
                        password = pass_el.text

                pasv_raw = (child.findtext("PasvMode") or "MODE_DEFAULT").strip().upper()
                passive_mode = pasv_raw != "MODE_ACTIVE"

                local_dir = (child.findtext("LocalDir") or "").strip()
                remote_dir = parse_filezilla_remote_dir(child.findtext("RemoteDir") or "")
                key_file = (child.findtext("Keyfile") or "").strip()

                profiles.append(
                    ServerProfile(
                        name=full_name,
                        protocol=protocol,
                        host=host,
                        port=port,
                        username=username,
                        password=password,
                        key_file=key_file,
                        local_default_dir=local_dir,
                        remote_default_dir=remote_dir,
                        passive_mode=passive_mode,
                        strict_tls=False,
                    )
                )

    servers_root = root.find("Servers")
    if servers_root is not None:
        _walk_container(servers_root)
    else:
        _walk_container(root)

    return profiles, crypt_pw_count


class ConfigStore:
    def __init__(self):
        self.config_dir = get_config_dir()
        self.settings_file = self.config_dir / "settings.json"
        self.profiles_file = self.config_dir / "profiles.json"

    # ---------------- Passwörter im OS-Tresor ----------------

    def _save_password(self, profile_id: str, password: str) -> None:
        if not HAS_KEYRING or not profile_id:
            return
        try:
            if password:
                keyring.set_password(KEYRING_SERVICE, profile_id, password)
            else:
                self._delete_password(profile_id)
        except Exception:
            pass

    def _load_password(self, profile_id: str) -> str:
        if not HAS_KEYRING or not profile_id:
            return ""
        try:
            pw = keyring.get_password(KEYRING_SERVICE, profile_id)
            return pw or ""
        except Exception:
            return ""

    def _delete_password(self, profile_id: str) -> None:
        if not HAS_KEYRING or not profile_id:
            return
        try:
            keyring.delete_password(KEYRING_SERVICE, profile_id)
        except Exception:
            pass

    # ---------------- Allgemeine Einstellungen ----------------

    def load_settings(self) -> AppSettings:
        if not self.settings_file.exists():
            return AppSettings(last_local_dir=str(Path.home()))
        try:
            data = json.loads(self.settings_file.read_text(encoding="utf-8"))
            settings = AppSettings.from_dict(data)
            if not settings.last_local_dir or not os.path.isdir(settings.last_local_dir):
                settings.last_local_dir = str(Path.home())
            return settings
        except Exception:
            return AppSettings(last_local_dir=str(Path.home()))

    def save_settings(self, settings: AppSettings) -> None:
        self.settings_file.write_text(
            json.dumps(settings.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # ---------------- Server-Profile ----------------

    def load_profiles(self) -> List[ServerProfile]:
        if not self.profiles_file.exists():
            return []
        try:
            raw_list = json.loads(self.profiles_file.read_text(encoding="utf-8"))
            profiles: List[ServerProfile] = []
            for item in raw_list:
                prof = ServerProfile.from_dict(item)
                prof.password = self._load_password(prof.id)
                prof.key_passphrase = self._load_password(f"{prof.id}:key_passphrase")
                profiles.append(prof)
            return profiles
        except Exception:
            return []

    def save_profiles(self, profiles: List[ServerProfile]) -> None:
        safe_list = []
        for prof in profiles:
            safe_list.append(prof.to_safe_dict())
            self._save_password(prof.id, prof.password)
            self._save_password(f"{prof.id}:key_passphrase", prof.key_passphrase)

        self.profiles_file.write_text(
            json.dumps(safe_list, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def delete_profile(self, profiles: List[ServerProfile], profile_id: str) -> List[ServerProfile]:
        self._delete_password(profile_id)
        self._delete_password(f"{profile_id}:key_passphrase")
        remaining = [p for p in profiles if p.id != profile_id]
        self.save_profiles(remaining)
        return remaining

    @staticmethod
    def profile_signature(p: ServerProfile) -> Tuple[str, int, str, str]:
        return (
            p.host.strip().lower(),
            int(p.port),
            p.username.strip(),
            (p.remote_default_dir or "/").strip().rstrip("/") or "/",
        )

    def merge_profiles(
        self,
        candidates: List[ServerProfile],
        existing_profiles: List[ServerProfile],
    ) -> Tuple[List[ServerProfile], int, int]:
        """Fügt neue Profile hinzu, überspringt exakte Duplikate und speichert Passwörter im Tresor."""
        existing_sigs = {self.profile_signature(p) for p in existing_profiles}
        updated_list = list(existing_profiles)
        added = 0
        skipped = 0

        for cand in candidates:
            sig = self.profile_signature(cand)
            if sig in existing_sigs:
                skipped += 1
                continue
            updated_list.append(cand)
            existing_sigs.add(sig)
            added += 1

        if added > 0:
            self.save_profiles(updated_list)

        return updated_list, added, skipped

    def parse_external_json(self, json_path: str) -> List[ServerProfile]:
        """Liest Server-Profile aus einer JSON-Datei (DynamicDrop-Liste oder projects.json-Dict)."""
        raw = json.loads(Path(json_path).read_text(encoding="utf-8"))
        items: List[ServerProfile] = []

        if isinstance(raw, dict):
            for key, val in raw.items():
                if isinstance(val, dict) and val.get("host"):
                    proto = str(val.get("protocol", "ftp")).lower()
                    if proto == "ftp" and val.get("use_tls", False):
                        proto = "ftps"
                    items.append(
                        ServerProfile(
                            name=str(val.get("name") or key),
                            protocol=proto if proto in ("ftp", "ftps", "sftp") else "ftps",
                            host=str(val.get("host", "")).strip(),
                            port=int(val.get("port", 22 if proto == "sftp" else 21)),
                            username=str(val.get("username", "")).strip(),
                            password=str(val.get("password", "")),
                            key_file=str(val.get("key_file", "")).strip(),
                            local_default_dir=str(val.get("local_path", "")).replace("/", os.sep),
                            remote_default_dir=str(val.get("remote_path", "/")) or "/",
                        )
                    )
        elif isinstance(raw, list):
            items = [ServerProfile.from_dict(x) for x in raw if isinstance(x, dict) and x.get("host")]

        return items
