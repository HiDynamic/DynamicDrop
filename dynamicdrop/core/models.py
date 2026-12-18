"""Datenmodelle für Server-Profile, App-Einstellungen und Dateieinträge."""

from dataclasses import asdict, dataclass, field
from typing import List
import uuid


DEFAULT_IGNORE_PATTERNS = [
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".idea",
    ".vscode",
    ".DS_Store",
    "Thumbs.db",
    "*.pyc",
]


@dataclass
class ServerProfile:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str = "Neuer Server"
    protocol: str = "ftps"  # "ftps", "ftp", "sftp"
    host: str = ""
    port: int = 21
    username: str = ""
    password: str = ""  # Wird NICHT in JSON gespeichert (OS-Tresor via keyring)
    key_file: str = ""  # Optionaler Pfad zu SSH Private Key (z. B. id_ed25519, id_rsa, .pem)
    key_passphrase: str = ""  # Wird NICHT in JSON gespeichert (OS-Tresor via keyring)
    use_ssh_agent: bool = False  # Optional SSH-Agent / ~/.ssh Standard-Keys nutzen
    local_default_dir: str = ""
    remote_default_dir: str = "/"
    passive_mode: bool = True
    strict_tls: bool = False

    def to_safe_dict(self) -> dict:
        """Serialisiert das Profil OHNE Passwort und OHNE Key-Passphrase für die lokale JSON-Datei."""
        data = asdict(self)
        data.pop("password", None)
        data.pop("key_passphrase", None)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "ServerProfile":
        valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**filtered)


@dataclass
class AppSettings:
    language: str = "en"  # "en" (default) oder "de"
    theme: str = "dark"  # "dark" oder "light"
    use_ignore_filter: bool = True
    ignore_patterns: List[str] = field(default_factory=lambda: list(DEFAULT_IGNORE_PATTERNS))
    overwrite_mode: str = "always"  # "always", "smart"
    timeout_seconds: int = 30
    show_hidden_files: bool = True
    last_profile_id: str = ""
    last_local_dir: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AppSettings":
        valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        return cls(**filtered)


@dataclass
class RemoteEntry:
    name: str
    is_dir: bool
    size: int = 0
    modified: str = ""
    permissions: str = ""
