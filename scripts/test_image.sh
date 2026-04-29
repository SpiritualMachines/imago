#!/usr/bin/env bash
# test_image.sh — create or remove test disk images for Imago development.
#
# Usage:
#   sudo scripts/test_image.sh setup [TYPE]    — create and prepare a test image
#   sudo scripts/test_image.sh teardown [TYPE] — remove the test image and loop device
#   scripts/test_image.sh list                 — show all active test images
#
# TYPE choices (default: fat32):
#   fat32  — FAT32 filesystem. Use for: dc3dd disk imaging, photorec, foremost.
#            Attached as a loop device so it appears as a block device in Imago.
#
#   ext4   — ext4 filesystem. Use for: extundelete.
#            Files are written then deleted so extundelete has inodes to recover.
#            Used as an image file — select it in Image File mode, not Block Device mode.
#
#   ntfs   — NTFS filesystem. Use for: ntfsundelete.
#            Files are written then deleted so ntfsundelete has MFT entries to recover.
#            Used as an image file — select it in Image File mode, not Block Device mode.
#
# Requirements:
#   fat32  dosfstools (mkfs.vfat)
#   ext4   e2fsprogs (mkfs.ext4)   — usually pre-installed on Linux
#   ntfs   ntfsprogs (mkfs.ntfs) + ntfs-3g or kernel NTFS3 driver (mount)
#
#   Fedora:  sudo dnf install dosfstools e2fsprogs ntfsprogs
#   Ubuntu:  sudo apt install dosfstools e2fsprogs ntfs-3g

set -euo pipefail

SIZE_MB=32
cmd="${1:-}"
img_type="${2:-fat32}"

IMAGE_PATH="/tmp/imago_test_${img_type}.img"
LOOP_REF="/tmp/imago_test_${img_type}.loop"

# ── Helpers ───────────────────────────────────────────────────────────────────

require_root() {
    if [[ "$EUID" -ne 0 ]]; then
        echo "This command must be run as root: sudo scripts/test_image.sh $cmd $img_type"
        exit 1
    fi
}

require_tool() {
    local tool="$1" pkg_fedora="$2" pkg_ubuntu="$3"
    if ! command -v "$tool" &>/dev/null; then
        echo "$tool not found. Install it first:"
        echo "  Fedora: sudo dnf install $pkg_fedora"
        echo "  Ubuntu: sudo apt install $pkg_ubuntu"
        exit 1
    fi
}

check_already_exists() {
    if [[ -f "$LOOP_REF" ]]; then
        ref_val=$(cat "$LOOP_REF")
        if [[ "$ref_val" == /dev/loop* ]] && losetup "$ref_val" &>/dev/null; then
            echo "Test image already attached at $ref_val"
        elif [[ -f "$IMAGE_PATH" ]]; then
            echo "Test image already exists at $IMAGE_PATH"
        else
            rm -f "$LOOP_REF"
            return
        fi
        echo "Run: sudo scripts/test_image.sh teardown $img_type"
        exit 1
    fi
}

# Write a set of files that give file carvers and undelete tools something to find.
# A minimal JPEG header is included so photorec and foremost can detect it by signature.
write_test_files() {
    local mnt="$1"
    echo "Imago test image — ${img_type} — $(date)" > "$mnt/README.txt"
    mkdir -p "$mnt/evidence"
    echo "Sample document 1 — this file will survive" > "$mnt/evidence/doc1.txt"
    echo "Sample document 2 — this file will be deleted" > "$mnt/evidence/doc2.txt"
    echo "Sample document 3 — this file will be deleted" > "$mnt/evidence/doc3.txt"
    dd if=/dev/urandom of="$mnt/evidence/random.bin" bs=1K count=64 status=none
    # Minimal JPEG: SOI marker + JFIF APP0 header + random body + EOI marker.
    # File carvers detect JPEGs by the FF D8 FF signature at byte 0.
    {
        printf '\xFF\xD8\xFF\xE0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00'
        dd if=/dev/urandom bs=1K count=8 status=none
        printf '\xFF\xD9'
    } > "$mnt/evidence/photo.jpg"
}

# Delete a subset of test files so recovery tools have deleted entries to find.
# doc1.txt and README.txt are left intact.
delete_for_recovery() {
    local mnt="$1"
    rm -f "$mnt/evidence/doc2.txt" \
          "$mnt/evidence/doc3.txt" \
          "$mnt/evidence/photo.jpg"
    sync
}

# ── Setup functions ───────────────────────────────────────────────────────────

setup_fat32() {
    require_tool mkfs.vfat dosfstools dosfstools

    echo "Creating ${SIZE_MB}MB FAT32 test image at $IMAGE_PATH..."
    fallocate -l "${SIZE_MB}M" "$IMAGE_PATH"
    mkfs.vfat -F 32 -n IMAGOTEST "$IMAGE_PATH" > /dev/null

    local mnt
    mnt=$(mktemp -d)
    mount -o loop "$IMAGE_PATH" "$mnt"
    write_test_files "$mnt"
    umount "$mnt"
    rmdir "$mnt"

    echo "Attaching as loop device..."
    local loop_dev
    loop_dev=$(losetup -f --show "$IMAGE_PATH")
    echo "$loop_dev" > "$LOOP_REF"

    echo ""
    echo "FAT32 loop device ready: $loop_dev"
    echo "Image file:              $IMAGE_PATH"
    echo ""
    echo "Use for: dc3dd disk imaging, photorec, foremost"
    echo "Select $loop_dev as the source in Imago (Block Device mode)."
    echo "To remove: sudo scripts/test_image.sh teardown fat32"
}

setup_ext4() {
    require_tool mkfs.ext4 e2fsprogs e2fsprogs

    echo "Creating ${SIZE_MB}MB ext4 test image at $IMAGE_PATH..."
    fallocate -l "${SIZE_MB}M" "$IMAGE_PATH"
    mkfs.ext4 -L IMAGOTEST -q "$IMAGE_PATH"

    local mnt
    mnt=$(mktemp -d)
    mount -o loop "$IMAGE_PATH" "$mnt"
    write_test_files "$mnt"
    echo "Deleting doc2.txt, doc3.txt, photo.jpg so extundelete has entries to recover..."
    delete_for_recovery "$mnt"
    umount "$mnt"
    rmdir "$mnt"

    # extundelete takes the image file path directly — no loop device needed.
    echo "$IMAGE_PATH" > "$LOOP_REF"

    echo ""
    echo "ext4 image ready: $IMAGE_PATH"
    echo ""
    echo "Use for: extundelete"
    echo "In Imago, select Image File mode and navigate to $IMAGE_PATH"
    echo "To remove: sudo scripts/test_image.sh teardown ext4"
}

setup_ntfs() {
    require_tool mkfs.ntfs ntfsprogs ntfs-3g

    echo "Creating ${SIZE_MB}MB NTFS test image at $IMAGE_PATH..."
    fallocate -l "${SIZE_MB}M" "$IMAGE_PATH"
    mkfs.ntfs -L IMAGOTEST -q "$IMAGE_PATH"

    local mnt
    mnt=$(mktemp -d)
    # Kernel NTFS3 driver (5.15+) handles the mount; falls back to ntfs-3g via FUSE.
    mount -o loop "$IMAGE_PATH" "$mnt"
    write_test_files "$mnt"
    echo "Deleting doc2.txt, doc3.txt, photo.jpg so ntfsundelete has MFT entries to recover..."
    delete_for_recovery "$mnt"
    umount "$mnt"
    rmdir "$mnt"

    # ntfsundelete takes the image file path directly — no loop device needed.
    echo "$IMAGE_PATH" > "$LOOP_REF"

    echo ""
    echo "NTFS image ready: $IMAGE_PATH"
    echo ""
    echo "Use for: ntfsundelete"
    echo "In Imago, select Image File mode and navigate to $IMAGE_PATH"
    echo "To remove: sudo scripts/test_image.sh teardown ntfs"
}

setup() {
    case "$img_type" in
        fat32|ext4|ntfs) ;;
        *)
            echo "Unknown image type: $img_type"
            echo "Valid types: fat32, ext4, ntfs"
            exit 1
            ;;
    esac

    require_root
    check_already_exists

    case "$img_type" in
        fat32) setup_fat32 ;;
        ext4)  setup_ext4 ;;
        ntfs)  setup_ntfs ;;
    esac
}

# ── Teardown ──────────────────────────────────────────────────────────────────

teardown() {
    require_root

    if [[ -f "$LOOP_REF" ]]; then
        ref_val=$(cat "$LOOP_REF")
        if [[ "$ref_val" == /dev/loop* ]]; then
            if losetup "$ref_val" &>/dev/null; then
                echo "Detaching $ref_val..."
                losetup -d "$ref_val"
            else
                echo "$ref_val was already detached."
            fi
        fi
        rm -f "$LOOP_REF"
    else
        echo "No reference found at $LOOP_REF — nothing to detach."
    fi

    if [[ -f "$IMAGE_PATH" ]]; then
        echo "Removing $IMAGE_PATH..."
        rm -f "$IMAGE_PATH"
    fi

    echo "Done."
}

# ── List ──────────────────────────────────────────────────────────────────────

list_images() {
    echo "Active Imago test images:"
    local found=0
    for t in fat32 ext4 ntfs; do
        local ref="/tmp/imago_test_${t}.loop"
        local img="/tmp/imago_test_${t}.img"
        if [[ -f "$ref" ]]; then
            local ref_val
            ref_val=$(cat "$ref")
            if [[ "$ref_val" == /dev/loop* ]]; then
                echo "  $t    loop device: $ref_val    image: $img"
            else
                echo "  $t    image file: $img (no loop device)"
            fi
            found=1
        fi
    done
    [[ $found -eq 0 ]] && echo "  (none)"
}

# ── Dispatch ──────────────────────────────────────────────────────────────────

case "$cmd" in
    setup)    setup ;;
    teardown) teardown ;;
    list)     list_images ;;
    *)
        echo "Usage: sudo scripts/test_image.sh [setup|teardown|list] [fat32|ext4|ntfs]"
        echo ""
        echo "Types:"
        echo "  fat32   FAT32 block device — dc3dd disk imaging, photorec, foremost (default)"
        echo "  ext4    ext4 image file    — extundelete (files written then deleted)"
        echo "  ntfs    NTFS image file    — ntfsundelete (files written then deleted)"
        echo ""
        echo "Examples:"
        echo "  sudo scripts/test_image.sh setup           # FAT32, default"
        echo "  sudo scripts/test_image.sh setup ext4"
        echo "  sudo scripts/test_image.sh teardown ext4"
        echo "  scripts/test_image.sh list"
        exit 1
        ;;
esac
