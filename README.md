<p align="center">
  <img src="assets/logo_banner.png" alt="DynamicDrop – Modern FTP / FTPS / SFTP Client by HiDynamic" width="230" />
</p>

<h1 align="center">⚡ DynamicDrop</h1>

<p align="center">
  <strong>A modern, lightweight, privacy-first FTP / FTPS / SFTP desktop client built with Python &amp; PySide6 (Qt 6).</strong><br>
  <em>Clean FileZilla alternative with encrypted OS keyring passwords, 1-click FileZilla import, and automatic dev-folder protection.</em>
</p>

<p align="center">
  <a href="https://github.com/HiDynamic/DynamicDrop/releases/latest"><img src="https://img.shields.io/badge/%E2%AC%87_Download-Portable_Windows_.exe-2563EB?style=for-the-badge" alt="Download Portable Windows .exe"></a>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/UI-PySide6%20(Qt%206)-41CD52?logo=qt&logoColor=white" alt="PySide6 Qt 6">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey" alt="Platforms">
  <img src="https://img.shields.io/badge/100%25%20Free-No%20Ads%20%E2%80%A2%20No%20Telemetry-10B981" alt="Free and Open Source">
</p>

---

## 📸 Screenshots

<p align="center">
  <img src="assets/screenshot_transfer.png" alt="DynamicDrop Dual-Pane File Transfer (FTPS / SFTP)" width="92%" />
</p>

<details>
<summary><strong>⚙️ View Server Profile &amp; OS Keyring Settings Screen</strong></summary>
<br>
<p align="center">
  <img src="assets/screenshot_settings.png" alt="DynamicDrop Server Credentials & General Settings" width="92%" />
</p>
</details>

---

## ✨ Why DynamicDrop? (vs. Legacy FTP Clients)

Traditional FTP clients often feel cluttered, look outdated, and store server passwords in plaintext/Base64 on disk. **DynamicDrop** focuses strictly on what web developers, agencies, and server admins need every day:

- **🔒 Zero Plaintext Passwords (`keyring`):** All FTP passwords and SSH key passphrases are stored encrypted in your operating system's native vault (**Windows Credential Manager**, **macOS Keychain**, or **Linux SecretService**) — never in plain JSON or XML files.
- **⚡ 1-Click FileZilla Import:** Automatically detects your local FileZilla `sitemanager.xml` (or imports any exported `.xml` / `.json` file), converts remote paths, and migrates your passwords straight into your encrypted OS vault.
- **🛡️ Developer Upload Guard:** Automatically skips heavy or sensitive folders like `node_modules`, `.git`, `venv`, `__pycache__`, and `.DS_Store` when dragging entire project directories onto a server.
- **🚀 True Drag & Drop:** Drag files and folders between local and remote panes — or drop them **directly from Windows Explorer / Desktop** into your server window.
- **🔑 Full Protocol Support:** **FTPS** (explicit TLS with session reuse), **FTP**, and **SFTP** (password, OpenSSH/PEM private key, passphrase, and SSH agent).
- **🔧 Visual CHMOD Manager:** Change file & folder permissions (`755`, `644`, `775`) via checkbox matrix or octal input — including **recursive** application for folders only, files only, or all items.
- **🎨 Modern Dark & Light Mode:** Crisp Qt 6 interface with live progress bar, transfer speed (`MB/s`), smart overwrite mode, and clean status log.

---

## 🚀 Quick Start (Run from Source)

```bash
# 1. Clone the repository
git clone https://github.com/HiDynamic/DynamicDrop.git
cd DynamicDrop

# 2. Create & activate a virtual environment
python -m venv venv

# Windows:
venv\Scripts\activate
# macOS / Linux:
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Launch DynamicDrop
python main.py
```

On **Windows**, you can also double-click **`start_dynamicdrop.bat`** to launch DynamicDrop without a console window.

---

## 🔐 Security & Privacy

- **100% Free & Open Source:** No Pro tier, no subscriptions, no ads, no analytics, and no telemetry.
- **Clean Separation:** User profiles (`profiles.json` without passwords) and app settings (`settings.json`) are stored locally in `%APPDATA%\DynamicDrop` (Windows), `~/Library/Application Support/DynamicDrop` (macOS), or `~/.config/DynamicDrop` (Linux).
- **Path-Traversal Protection:** Remote downloads validate destination paths to prevent malicious filenames from writing outside your target directory.

---

## 📦 Build Standalone Executable (Optional)

```bash
pip install pyinstaller
python build_exe.py
```

---

## 📄 License

Released under the [MIT License](LICENSE) — Copyright © 2026 **HiDynamic UG (haftungsbeschränkt)** ([hidynamic.de](https://hidynamic.de)).
