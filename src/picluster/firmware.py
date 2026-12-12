# SPDX-License-Identifier: AGPL-3.0-or-later
"""UEFI firmware setup for Raspberry Pi 4."""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from picluster.config import UEFI_FIRMWARE_URL, UEFI_FIRMWARE_VERSION, OSType


def requires_firmware_install(os_type: OSType) -> bool:
    """Check if firmware installation is required for the given OS type.

    Fedora CoreOS requires separate UEFI firmware installation.
    Ubuntu Server for Raspberry Pi includes firmware in the image.

    Args:
        os_type: The operating system type

    Returns:
        True if firmware installation is needed, False otherwise
    """
    return os_type == OSType.COREOS


@dataclass
class FirmwareResult:
    """Result of a firmware installation operation."""

    success: bool
    message: str
    device: str


def get_efi_partition(device: str) -> str | None:
    """Get the EFI partition for a device.

    For CoreOS installations, this is typically partition 2.

    Args:
        device: Device path (e.g., /dev/sda)

    Returns:
        EFI partition path (e.g., /dev/sda2) or None if not found
    """
    # CoreOS EFI partition is typically partition 2
    efi_partition = f"{device}2"

    # Verify it exists
    result = subprocess.run(["lsblk", efi_partition], capture_output=True, text=True)

    if result.returncode == 0:
        return efi_partition

    return None


def install_uefi_firmware(
    device: str,
    sudo_password: str,
    mount_point: Path | None = None,
) -> FirmwareResult:
    """Install UEFI firmware to the EFI partition.

    Args:
        device: Device path (e.g., /dev/sda)
        sudo_password: Password for sudo
        mount_point: Optional mount point to use (creates temp if not provided)

    Returns:
        FirmwareResult with success status and message
    """
    efi_partition = get_efi_partition(device)
    if not efi_partition:
        return FirmwareResult(
            success=False,
            message=f"Could not find EFI partition for {device}",
            device=device,
        )

    # Use provided mount point or create temporary one
    if mount_point is None:
        mount_point = Path(tempfile.mkdtemp(prefix="picluster-efi-"))
        cleanup_mount = True
    else:
        mount_point.mkdir(parents=True, exist_ok=True)
        cleanup_mount = False

    try:
        # Mount the EFI partition
        proc = subprocess.run(
            ["sudo", "-S", "mount", efi_partition, str(mount_point)],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )

        if proc.returncode != 0:
            return FirmwareResult(
                success=False,
                message=f"Failed to mount EFI partition: {proc.stderr}",
                device=device,
            )

        # Download the firmware
        firmware_zip = mount_point / f"RPi4_UEFI_Firmware_{UEFI_FIRMWARE_VERSION}.zip"

        proc = subprocess.run(
            ["sudo", "-S", "curl", "-L", "-o", str(firmware_zip), UEFI_FIRMWARE_URL],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )

        if proc.returncode != 0:
            _unmount(mount_point, sudo_password)
            return FirmwareResult(
                success=False,
                message=f"Failed to download firmware: {proc.stderr}",
                device=device,
            )

        # Unzip the firmware
        proc = subprocess.run(
            ["sudo", "-S", "unzip", "-o", str(firmware_zip), "-d", str(mount_point)],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )

        if proc.returncode != 0:
            _unmount(mount_point, sudo_password)
            return FirmwareResult(
                success=False,
                message=f"Failed to extract firmware: {proc.stderr}",
                device=device,
            )

        # Remove the zip file
        subprocess.run(
            ["sudo", "-S", "rm", str(firmware_zip)],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )

        # Unmount
        if not _unmount(mount_point, sudo_password):
            return FirmwareResult(
                success=False,
                message="Failed to unmount EFI partition",
                device=device,
            )

        return FirmwareResult(
            success=True,
            message=f"UEFI firmware {UEFI_FIRMWARE_VERSION} installed successfully",
            device=device,
        )

    finally:
        # Cleanup temporary mount point if we created it
        if cleanup_mount and mount_point.exists():
            try:
                mount_point.rmdir()
            except OSError:
                pass


def _unmount(mount_point: Path, sudo_password: str) -> bool:
    """Unmount a filesystem.

    Args:
        mount_point: Path to unmount
        sudo_password: Password for sudo

    Returns:
        True if successful, False otherwise
    """
    proc = subprocess.run(
        ["sudo", "-S", "umount", str(mount_point)],
        input=f"{sudo_password}\n",
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0
