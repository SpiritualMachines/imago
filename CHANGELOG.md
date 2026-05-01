# Changelog

All notable changes to Imago are documented here. Minor tweaks and patch-level fixes are not listed.

---

## [0.3.0] — 2026-04-30

### Added

- **Expert Witness Format (E01) imaging** — disk acquisitions now offer a choice between raw image (dc3dd) and E01 format (ewfacquire). E01 embeds MD5 and SHA-256 hashes inside the container and is natively supported by EnCase, FTK, Autopsy, and Magnet AXIOM.
- **Advanced Forensic Format (AFF4) imaging** — disk acquisitions now support AFF4 format via aff4imager (c-aff4). AFF4 is an open forensic format with embedded metadata and hash verification.
- **Unified disk imaging screen** — disk imaging in both New Acquisition (case-linked) and Quick Tools now uses a single shared screen. Format selection (Raw / EWF / AFF4) is presented as radio buttons on the main configuration screen, eliminating the intermediate format selection step. Case mode adds an Evidence Label field and writes results to the database; Quick Tools mode shows results inline.
- **Split image support** — disk imaging (Raw and EWF formats) now supports configurable segment sizes. A checkbox on the imaging configuration screen enables splitting; the segment size is entered as a simple value such as 2G or 500M. dc3dd produces numbered segment files; ewfacquire produces .E01/.E02/... segments automatically. Not applicable to AFF4 (single container).
- **Format conversion** — a new Format Conversion tool in Quick Tools converts between Raw, EWF (.E01), and AFF4 image formats without requiring a case. Supported conversions: Raw to EWF (ewfacquire), Raw to AFF4 (aff4imager), EWF to Raw (ewfexport), AFF4 to Raw (aff4imager). Source format is auto-detected from the file extension.

---

## [0.2.0] — 2026-04-29

### Added

- **Recovered file browser** — a Browse Files button on the dashboard opens a file browser for any recovery run, listing every recovered file with its name, type, size, and MD5 hash (if verification has been run). Handles the different output layouts of all four recovery tools.
- **Hash verification of recovered files** — a Verify Files button on the dashboard hashes all recovered files (MD5) and stores the results in the database. Progress streams to a log viewer. Results appear in the file browser and the recovery detail panel.
- **Recovery results in acquisition log** — when a case-linked recovery run completes, a summary line is written to the evidence item's acquisition log so recovery outcomes appear in generated reports.
- **Browse Files in Quick Tools** — after a file recovery run in Quick Tools, a Browse Files button opens the recovered file browser directly without requiring a case or library.
- **Create Directory button** — all output directory pickers (destination screen and Quick Tools) now include a Create Directory button, allowing a new subdirectory to be created and selected in one step without leaving the app.

---

## [0.1.3] — 2026-04-27

### Added

- **Image mount/unmount** — Quick Tools now includes a Mount / Unmount Image screen. Supports raw disk images (.img, .dd, .raw, .bin), SquashFS, ISO 9660, Expert Witness Format (.e01) via ewfmount, Advanced Forensic Format (.aff) via affuse, and virtual disk formats (VMDK, VHD/VHDX, QCOW2) via qemu-nbd. Partitioned images expose each partition at its own mount point. Images can be mounted read-only or read-write. Active mounts are tracked for the session with a dedicated unmount action.
- **foremost recovery backend** — foremost is available as an alternative to photorec in both the case-linked recovery screen and Quick Tools file recovery. Output is organised into per-type directories (jpg/, pdf/, etc.).
- **ext3/ext4 undelete via extundelete** — recovers deleted files from ext3/ext4 filesystem images using inode records, preserving original filenames and directory structure where the journal allows.
- **NTFS undelete via ntfsundelete** — recovers deleted files from NTFS images using the Master File Table, preserving original filenames where the MFT entry is still intact.
- **Recovery tool selection** — the case-linked recovery screen now shows a tool selection step before starting, with a description of each tool, instead of auto-starting with photorec.
- **File ownership correction** — output files created while running under sudo are automatically returned to the invoking user after each tool completes, so images, archives, and recovered files can be managed without elevated privileges.

---

## [0.1.2] — 2026-04-27

### Added

- **File recovery** — photorec integration for carving deleted files from acquired disk images. A Recover Files button on the dashboard opens a recovery screen that runs photorec against the selected image, streams output to a log viewer, and records the result (tool, status, file count, output directory) in the database. Recovery runs appear nested under their evidence item in the case tree.
- **Quick Tools** — run disk imaging, directory acquisition, or file recovery without creating a library or case. Accessible via a dedicated button on the dashboard sidebar. Each tool has a combined source/destination selection and run screen. File recovery in quick mode supports both image files and block devices as source.
- **Accurate home directory under sudo** — directory trees and the Browse picker now open the real user's home directory instead of /root when Imago is run with sudo.
- **Acquisition Details expanded** — the detail panel on the dashboard now shows 9 fields for evidence items: label, type, status, date, duration, image size, source, destination, and MD5.
- **Quit button removed** from the dashboard sidebar.

---

## [0.1.1] — 2026-04-25

### Added

- **Library system** — each library is a directory with its own `imago.db`; multiple libraries can be maintained independently (similar to Lightroom catalogs). Select Library and Create Library buttons in the sidebar; last-used library is restored on launch.
- **Case/evidence tree** — the case list is now a two-level tree showing cases and their nested acquisitions with colour-coded status. A separate New Acquisition button is enabled when a case is highlighted.
- **Detail panel** — selecting any tree node populates a detail panel (bottom-right) with key facts: case number, examiner, acquisition count for cases; label, type, status, date, and image size for acquisitions.
- **Delete with confirmation** — a Delete button (and `d` shortcut) removes the highlighted case or evidence item, deletes all associated database records, and removes the image directory from disk after a confirmation prompt.
- **Acquisition log persistence** — all log lines are now written to the `AcquisitionLog` database table during acquisition so the generated report's log section is fully populated.
- **Acquisition complete screen** — rebuilt to load all evidence details from the database, showing label, case, source, destination, timing, data size, MD5, and SHA-256.
- **Loopback test image** — `scripts/test_image.sh setup/teardown` creates and removes a 32 MB FAT32 loop device for testing disk imaging without physical hardware. Set `IMAGO_INCLUDE_LOOP=1` at launch to show loop devices in the source list.

### Fixed

- dc3dd hash parsing rewritten to match the actual output format (`<hex> (md5)` / `<hex> (sha256)`) — hashes were never captured in v0.1.0.
- dc3dd progress regex corrected for spaces inside parentheses (`( 100% )`) — progress bar now animates correctly.
- dc3dd `\r`-separated progress updates are split and processed individually so every intermediate state reaches the progress bar.
- Acquisition log viewer no longer forces the view to the bottom when the user has scrolled up to review earlier output.
- Dashboard button on the complete screen now correctly returns to the dashboard instead of a blank screen.
- Output directory on the destination screen no longer duplicates the path in the filename preview; directory tree now defaults to the home directory.
- Long paths wrap to a new line in all screens that display them.

---

## [0.1.0] — 2026-03-11

Initial release.

### Added

- Textual TUI with full acquisition workflow: New Case → Acquisition Type → Source → Destination → Acquire → Complete
- Forensic disk imaging via `dc3dd` with real-time progress (bytes copied, speed, elapsed time)
- Directory acquisition via `mksquashfs` producing read-only SquashFS images
- Three-phase directory acquisition: pre-image per-file hash manifest, SquashFS creation, post-image hash verification
- MD5 and SHA-256 hash verification for all acquisition types
- SQLite-backed case and evidence logging via SQLModel
- Plain-text acquisition report generation
- Embedded directory browser (filesystem tree from `/`) — no manual path entry required
- Startup dependency checker with per-tool install instructions for Fedora and Ubuntu
- Cancel support for in-progress acquisitions (partial output preserved)
- GitHub-dark theme

---
