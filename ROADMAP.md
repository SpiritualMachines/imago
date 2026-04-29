# Imago — Roadmap

This roadmap outlines the planned development trajectory for Imago. Items are grouped by milestone. Priorities may shift based on user feedback and real-world deployment needs.

---

## v0.1.0 — Foundation (Complete)

Core disk imaging and directory acquisition with a working TUI.

- [x] Project scaffold: directory structure, venv, requirements.txt
- [x] Textual TUI skeleton with navigation shell
- [x] Block device detection and listing via lsblk
- [x] Forensic disk imaging via `dc3dd` with real-time progress display
- [x] Directory acquisition via `mksquashfs` with per-file hash manifest
- [x] MD5 and SHA-256 hash verification (pre and post acquisition)
- [x] SQLite-backed case and evidence logging
- [x] Plain-text acquisition report generation
- [x] Startup dependency check (dc3dd, mksquashfs)
- [x] Embedded filesystem directory browser (no manual path entry)

---

## v0.2.0 — Deleted File Recovery

Integrated recovery workflow for use alongside disk imaging during incident response.

- [x] Recovery mode: select a previously acquired disk image as input
- [x] File carving via `photorec` (testdisk) with output organisation
- [x] File carving via `foremost` as an alternative backend
- [x] ext3/ext4 undelete via `extundelete` (for Linux filesystems)
- [x] NTFS undelete via `ntfsundelete` (for Windows filesystems)
- [x] Recovered file browser in the TUI (list by type, size, name)
- [x] Hash verification of recovered files
- [x] Recovery results logged to the case evidence record
- [x] Startup dependency check (photorec, foremost, extundelete, ntfsundelete)

---

## v0.3.0 — Image Format Support

- [ ] Raw (dd/img) output — already available via dc3dd
- [ ] Expert Witness Format (E01/EWF) output via `ewfacquire`
- [ ] AFF4 output support
- [ ] Split image support with configurable segment size
- [ ] Image format conversion utility

---

## v0.4.0 — Verification and Reporting

- [ ] Standalone image verification mode (verify a previously acquired image)
- [ ] SHA-1 hash support alongside MD5 and SHA-256
- [ ] Structured HTML acquisition report
- [ ] PDF acquisition report generation
- [ ] Report templates configurable per agency/organisation

---

## v0.5.0 — Usability and Polish

- [ ] Write-blocker detection and advisory prompts
- [ ] Bad sector logging and skip-on-error mode
- [ ] Resume interrupted acquisitions
- [ ] Estimated completion time accuracy improvements
- [ ] Configurable output naming templates (e.g., `{case_number}_{date}_{device}.img`)
- [ ] Settings screen (default output directory, default hash algorithms, block size)
- [ ] Network isolation advisory prompt before acquisition begins

---

## v0.6.0 — Case Management

- [ ] Full case management screen (list, search, open, archive cases)
- [ ] Evidence item tracking per case
- [ ] Notes and annotation fields on evidence items
- [ ] Export case log as CSV or JSON
- [ ] Multi-investigator support (basic, no auth — single-workstation)

---

## v0.7.0 — Android Acquisition

- [ ] ADB device detection and listing
- [ ] Android logical acquisition (ADB backup / file pull)
- [ ] Android physical acquisition via ADB (rooted devices)
- [ ] Android device info screen (model, IMEI, Android version, build number)
- [ ] Hash verification for Android acquisitions

---

## v0.8.0 — iOS Acquisition

- [ ] iOS device detection via libimobiledevice
- [ ] iOS logical acquisition via `idevicebackup2`
- [ ] iTunes-compatible encrypted backup support
- [ ] iOS device info screen (model, UDID, iOS version)
- [ ] Hash verification for iOS acquisitions

---

## v1.0.0 — Stable Release

- [ ] All v0.x milestones complete and stable
- [ ] Comprehensive test suite coverage
- [ ] Full user documentation in /docs
- [ ] Packaged for Fedora (RPM) and Ubuntu (DEB / PPA)
- [ ] Published to PyPI

---

## Future Considerations (Post 1.0)

- Network acquisition support (remote imaging over SSH)
- Cloud storage destination support (S3-compatible)
- Memory acquisition integration (LiME / avml)
- LUKS/BitLocker detection and advisory
- Chain of custody digital signature (GPG signing of reports and hashes)
- Windows 11 support
