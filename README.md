# Imago v0.2.0 — Digital Forensic Imager

A simple, user-friendly terminal UI for forensically sound disk and directory imaging. Imago wraps industry-standard tools in an accessible interface suitable for investigators, analysts, and first responders who need verifiable, chain-of-custody-ready acquisitions without memorising command-line syntax.

---

![Dashboard](screenshots/dashboard.png)
![Quick Tools](screenshots/quick_tools.png)

---

## Features

- Forensic disk imaging of block devices (HDDs, SSDs, USB drives, SD cards) via `dc3dd`
- Directory acquisition as read-only SquashFS images via `mksquashfs` — contains potential malware without executing it
- Pre-image per-file hash manifest for directory acquisitions
- MD5 and SHA-256 hash verification post-acquisition
- File recovery via photorec, foremost, extundelete, and ntfsundelete
- SQLite-backed case and evidence logging with chain of custody reports
- Real-time progress display with speed and elapsed time
- Embedded directory browser — no path typing required
- Startup dependency check with clear install instructions for missing tools

---

## Requirements

### Platform Support

| Platform | Disk Imaging | Directory Acquisition | File Recovery |
|---|---|---|---|
| Fedora 43+ | Full support | Full support | Full support |
| Ubuntu 24.04 LTS | Full support | Full support | Full support |
| macOS 12+ | Not yet supported* | Full support | Not yet supported |
| Windows 11 | Not yet supported | WSL2 only | Not yet supported |

*macOS disk device detection uses different tooling to Linux (`diskutil` vs `lsblk`). Full macOS disk imaging support is planned. Directory acquisition works on macOS today.

### System Dependencies

**Linux (Fedora)**
```bash
sudo dnf install dc3dd squashfs-tools testdisk foremost extundelete ntfsprogs
```

**Linux (Ubuntu / Debian)**
```bash
sudo apt install dc3dd squashfs-tools testdisk foremost extundelete ntfs-3g
```

**macOS** (via [Homebrew](https://brew.sh))
```bash
brew install dc3dd squashfs
```

**Windows** — run Imago under WSL2 (Ubuntu) and follow the Ubuntu instructions above.

Imago checks for required tools at startup and reports any that are missing. Recovery tools are optional — only the tools you intend to use need to be installed.

### Python Requirements

- Python 3.12+
- See `requirements.txt` for Python package dependencies

---

## Installation

```bash
# Clone the repository
git clone https://github.com/SpiritualMachines/imago-dev.git
cd imago-dev

# Create and activate a virtual environment
python -m venv venv
source venv/bin/activate

# Install Python dependencies
pip install -r requirements.txt
```

---

## Running Imago

```bash
source venv/bin/activate
python imago.py
```

Most imaging and recovery operations require read access to raw block devices. On Linux this typically means running as root:

```bash
sudo venv/bin/python imago.py
```

Or add your user to the `disk` group (requires logout to take effect):

```bash
sudo usermod -aG disk $USER
```

---

## Usage

1. **New Case** — enter a case number, examiner name, and description. A case record is created in the local database.
2. **Select Acquisition Type** — choose Disk (block device via dc3dd) or Directory (SquashFS via mksquashfs).
3. **Select Source** — for disk: choose from the detected block device list. For directory: browse the filesystem tree and highlight the target directory.
4. **Configure Destination** — browse to the output directory and enter a filename. The full output path is previewed before you commit.
5. **Acquire** — the acquisition runs in the background. Live progress, speed, and elapsed time are shown alongside a scrolling log.
6. **Complete** — MD5 and SHA-256 hashes are displayed. Generate a plain-text acquisition report with one button press.

**Quick Tools** (no case required) — access disk imaging, directory acquisition, and file recovery directly from the dashboard without creating a case record.

---

## Roadmap

Android and iOS acquisition and additional image formats are planned. See [ROADMAP.md](ROADMAP.md) for the full development plan.

---

## Contributing

See [DEV.md](DEV.md) for environment setup, project structure, test image utilities, and the release process.

---

## License

AGPLv3. See `LICENSE` for full terms.
