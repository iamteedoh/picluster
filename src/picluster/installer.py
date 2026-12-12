# SPDX-License-Identifier: AGPL-3.0-or-later
"""CoreOS installation automation."""

from __future__ import annotations

import plistlib
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


def is_macos() -> bool:
    """Check if running on macOS."""
    return sys.platform == "darwin"


def is_linux() -> bool:
    """Check if running on Linux."""
    return sys.platform.startswith("linux")


@dataclass
class InstallResult:
    """Result of an installation operation."""

    success: bool
    message: str
    device: str
    hostname: str


def get_block_devices() -> list[dict]:
    """Get list of block devices.

    Uses lsblk on Linux, diskutil on macOS.

    Returns:
        List of device dictionaries with name, size, type, mountpoint, and safety info
    """
    if is_macos():
        return _get_block_devices_macos()
    else:
        return _get_block_devices_linux()


def _get_block_devices_linux() -> list[dict]:
    """Get list of block devices using lsblk (Linux)."""
    result = subprocess.run(
        ["lsblk", "-J", "-o", "NAME,SIZE,TYPE,MOUNTPOINT,MODEL,RM,TRAN"],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        return []

    import json

    data = json.loads(result.stdout)
    devices = []

    for device in data.get("blockdevices", []):
        if device.get("type") == "disk":
            # Skip loop devices, optical drives, and zram
            name = device.get("name", "")
            if name.startswith("loop") or name.startswith("sr") or name.startswith("zram"):
                continue

            # Check if this is a system disk (has root, boot, or home mounted)
            # Must check recursively for encrypted/LVM setups
            is_system_disk = False
            system_mounts = []
            children = device.get("children", [])

            def check_mounts(partitions: list) -> None:
                nonlocal is_system_disk
                for part in partitions:
                    mountpoint = part.get("mountpoint")
                    if mountpoint in ["/", "/boot", "/boot/efi", "/home", "/var"]:
                        is_system_disk = True
                        system_mounts.append(mountpoint)
                    # Recursively check nested children (LVM, LUKS, etc.)
                    nested = part.get("children", [])
                    if nested:
                        check_mounts(nested)

            check_mounts(children)

            # Check transport type (usb, sata, nvme, etc.)
            transport = device.get("tran") or "unknown"

            # Check if removable (1 = removable, 0 = not)
            is_removable = device.get("rm") == "1" or device.get("rm") is True

            devices.append(
                {
                    "name": f"/dev/{name}",
                    "size": device.get("size", "Unknown"),
                    "model": device.get("model") or "Unknown",
                    "mountpoint": device.get("mountpoint"),
                    "children": children,
                    "is_system_disk": is_system_disk,
                    "system_mounts": system_mounts,
                    "transport": transport,
                    "is_removable": is_removable,
                }
            )

    return devices


def _get_block_devices_macos() -> list[dict]:
    """Get list of block devices using diskutil (macOS)."""
    result = subprocess.run(
        ["diskutil", "list", "-plist"],
        capture_output=True,
    )

    if result.returncode != 0:
        return []

    try:
        data = plistlib.loads(result.stdout)
    except Exception:
        return []

    devices = []
    all_disks = data.get("AllDisks", [])
    whole_disks = data.get("WholeDisks", [])

    for disk_name in whole_disks:
        # Get detailed info for this disk
        info_result = subprocess.run(
            ["diskutil", "info", "-plist", disk_name],
            capture_output=True,
        )

        if info_result.returncode != 0:
            continue

        try:
            disk_info = plistlib.loads(info_result.stdout)
        except Exception:
            continue

        # Skip internal disks (system disk protection)
        is_internal = disk_info.get("Internal", False)
        is_removable = disk_info.get("Removable", False) or disk_info.get("RemovableMedia", False)

        # Get size in human-readable format
        size_bytes = disk_info.get("TotalSize", 0)
        if size_bytes >= 1e12:
            size = f"{size_bytes / 1e12:.1f}T"
        elif size_bytes >= 1e9:
            size = f"{size_bytes / 1e9:.1f}G"
        elif size_bytes >= 1e6:
            size = f"{size_bytes / 1e6:.1f}M"
        else:
            size = f"{size_bytes}B"

        # Check if system disk (boot volume mounted)
        is_system_disk = False
        system_mounts = []

        # Get partitions for this disk
        partitions = [d for d in all_disks if d.startswith(disk_name) and d != disk_name]
        children = []

        for part_name in partitions:
            part_info_result = subprocess.run(
                ["diskutil", "info", "-plist", part_name],
                capture_output=True,
            )
            if part_info_result.returncode == 0:
                try:
                    part_info = plistlib.loads(part_info_result.stdout)
                    mount_point = part_info.get("MountPoint", "")
                    if mount_point in ["/", "/System/Volumes/Data", "/System/Volumes/Preboot"]:
                        is_system_disk = True
                        system_mounts.append(mount_point)
                    children.append({
                        "name": part_name,
                        "mountpoint": mount_point or None,
                        "size": part_info.get("TotalSize", 0),
                    })
                except Exception:
                    pass

        # Determine transport type
        transport = "unknown"
        bus_protocol = disk_info.get("BusProtocol", "").lower()
        if "usb" in bus_protocol:
            transport = "usb"
        elif "sata" in bus_protocol:
            transport = "sata"
        elif "nvme" in bus_protocol or "pci" in bus_protocol:
            transport = "nvme"
        elif "thunderbolt" in bus_protocol:
            transport = "thunderbolt"

        devices.append(
            {
                "name": f"/dev/{disk_name}",
                "size": size,
                "model": disk_info.get("MediaName") or disk_info.get("IORegistryEntryName") or "Unknown",
                "mountpoint": None,
                "children": children,
                "is_system_disk": is_system_disk,
                "system_mounts": system_mounts,
                "transport": transport,
                "is_removable": is_removable,
                "is_internal": is_internal,
            }
        )

    return devices


def is_device_mounted(device: str) -> bool:
    """Check if a device or any of its partitions are mounted.

    Args:
        device: Device path (e.g., /dev/sda on Linux, /dev/disk2 on macOS)

    Returns:
        True if mounted, False otherwise
    """
    if is_macos():
        return _is_device_mounted_macos(device)
    else:
        return _is_device_mounted_linux(device)


def _is_device_mounted_linux(device: str) -> bool:
    """Check if a device is mounted (Linux)."""
    result = subprocess.run(
        ["findmnt", "-n", "-o", "SOURCE"],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        return False

    mounted_devices = result.stdout.strip().split("\n")
    device_base = device.replace("/dev/", "")

    for mounted in mounted_devices:
        if device_base in mounted:
            return True

    return False


def _is_device_mounted_macos(device: str) -> bool:
    """Check if a device is mounted (macOS)."""
    disk_name = device.replace("/dev/", "")

    result = subprocess.run(
        ["diskutil", "info", "-plist", disk_name],
        capture_output=True,
    )

    if result.returncode != 0:
        return False

    try:
        info = plistlib.loads(result.stdout)
        # Check if the disk itself or any partition is mounted
        mount_point = info.get("MountPoint", "")
        if mount_point:
            return True

        # Check all partitions
        list_result = subprocess.run(
            ["diskutil", "list", "-plist", disk_name],
            capture_output=True,
        )
        if list_result.returncode == 0:
            list_info = plistlib.loads(list_result.stdout)
            for partition in list_info.get("AllDisksAndPartitions", [{}])[0].get("Partitions", []):
                if partition.get("MountPoint"):
                    return True
    except Exception:
        pass

    return False


def unmount_device(device: str, sudo_password: str) -> bool:
    """Unmount all partitions of a device.

    Args:
        device: Device path (e.g., /dev/sda on Linux, /dev/disk2 on macOS)
        sudo_password: Password for sudo

    Returns:
        True if successful, False otherwise
    """
    if is_macos():
        return _unmount_device_macos(device, sudo_password)
    else:
        return _unmount_device_linux(device, sudo_password)


def _unmount_device_linux(device: str, sudo_password: str) -> bool:
    """Unmount all partitions of a device (Linux)."""
    # Get all mountpoints for this device
    result = subprocess.run(
        ["lsblk", "-n", "-o", "MOUNTPOINT", device],
        capture_output=True,
        text=True,
    )

    mountpoints = [mp.strip() for mp in result.stdout.strip().split("\n") if mp.strip()]

    for mountpoint in mountpoints:
        proc = subprocess.run(
            ["sudo", "-S", "umount", mountpoint],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            return False

    return True


def _unmount_device_macos(device: str, sudo_password: str) -> bool:
    """Unmount all partitions of a device (macOS)."""
    disk_name = device.replace("/dev/", "")

    # diskutil unmountDisk unmounts all partitions
    proc = subprocess.run(
        ["diskutil", "unmountDisk", disk_name],
        capture_output=True,
        text=True,
    )

    # If it fails, try with force
    if proc.returncode != 0:
        proc = subprocess.run(
            ["diskutil", "unmountDisk", "force", disk_name],
            capture_output=True,
            text=True,
        )

    return proc.returncode == 0


@dataclass
class EjectResult:
    """Result of an eject operation."""

    success: bool
    message: str
    device: str


def safely_eject_device(device: str, sudo_password: str) -> EjectResult:
    """Safely eject a USB device.

    This function:
    1. Syncs filesystem buffers
    2. Unmounts all partitions
    3. Powers off the device using udisksctl (if available) or eject

    Args:
        device: Device path (e.g., /dev/sdk on Linux, /dev/disk2 on macOS)
        sudo_password: Password for sudo

    Returns:
        EjectResult with success status and message
    """
    if is_macos():
        return _safely_eject_device_macos(device, sudo_password)
    else:
        return _safely_eject_device_linux(device, sudo_password)


def _safely_eject_device_linux(device: str, sudo_password: str) -> EjectResult:
    """Safely eject a USB device (Linux)."""
    # Step 1: Sync filesystem buffers
    subprocess.run(["sync"], capture_output=True)

    # Step 2: Unmount all partitions
    if not unmount_device(device, sudo_password):
        # Try to continue anyway - partitions might not be mounted
        pass

    # Step 3: Try udisksctl first (preferred for USB devices)
    # Extract device name without /dev/ prefix
    device_name = device.replace("/dev/", "")

    # Try udisksctl power-off (works without sudo for USB devices)
    proc = subprocess.run(
        ["udisksctl", "power-off", "-b", device],
        capture_output=True,
        text=True,
    )

    if proc.returncode == 0:
        return EjectResult(
            success=True,
            message=f"Device {device} safely ejected. You can now remove it.",
            device=device,
        )

    # Fallback: try eject command
    proc = subprocess.run(
        ["sudo", "-S", "eject", device],
        input=f"{sudo_password}\n",
        capture_output=True,
        text=True,
    )

    if proc.returncode == 0:
        return EjectResult(
            success=True,
            message=f"Device {device} safely ejected. You can now remove it.",
            device=device,
        )

    # Last resort: just ensure it's unmounted and synced
    subprocess.run(["sync"], capture_output=True)

    return EjectResult(
        success=False,
        message=f"Could not power off {device}, but data is synced. Safe to remove if activity light is off.",
        device=device,
    )


def _safely_eject_device_macos(device: str, sudo_password: str) -> EjectResult:
    """Safely eject a USB device (macOS)."""
    disk_name = device.replace("/dev/", "")

    # Step 1: Sync filesystem buffers
    subprocess.run(["sync"], capture_output=True)

    # Step 2: Unmount and eject using diskutil
    proc = subprocess.run(
        ["diskutil", "eject", disk_name],
        capture_output=True,
        text=True,
    )

    if proc.returncode == 0:
        return EjectResult(
            success=True,
            message=f"Device {device} safely ejected. You can now remove it.",
            device=device,
        )

    # Try force unmount then eject
    subprocess.run(["diskutil", "unmountDisk", "force", disk_name], capture_output=True)
    proc = subprocess.run(
        ["diskutil", "eject", disk_name],
        capture_output=True,
        text=True,
    )

    if proc.returncode == 0:
        return EjectResult(
            success=True,
            message=f"Device {device} safely ejected. You can now remove it.",
            device=device,
        )

    return EjectResult(
        success=False,
        message=f"Could not eject {device}. Please eject manually from Finder.",
        device=device,
    )


def run_coreos_installer(
    device: str,
    ignition_config_path: Path,
    sudo_password: str,
    working_dir: Path,
    container_runtime: str = "docker",
) -> InstallResult:
    """Run the CoreOS installer via Docker or Podman.

    Args:
        device: Target device path (e.g., /dev/sda)
        ignition_config_path: Path to the Ignition config file
        sudo_password: Password for sudo
        working_dir: Working directory containing the ignition config
        container_runtime: Container runtime to use ("docker" or "podman")

    Returns:
        InstallResult with success status and message
    """
    hostname = ignition_config_path.stem.replace("config-", "")

    # Build container command (works for both docker and podman)
    container_cmd = [
        "sudo",
        "-S",
        container_runtime,
        "run",
        "--pull=always",
        "--privileged",
        "--rm",
        "-v",
        "/dev:/dev",
        "-v",
        "/run/udev:/run/udev",
        "-v",
        f"{working_dir}:/data",
        "-w",
        "/data",
        "quay.io/coreos/coreos-installer:release",
        "install",
        "-a",
        "aarch64",
        "-s",
        "stable",
        "-i",
        ignition_config_path.name,
        device,
    ]

    proc = subprocess.run(
        container_cmd,
        input=f"{sudo_password}\n",
        capture_output=True,
        text=True,
        cwd=working_dir,
    )

    if proc.returncode == 0:
        return InstallResult(
            success=True,
            message="CoreOS installation completed successfully",
            device=device,
            hostname=hostname,
        )

    return InstallResult(
        success=False,
        message=f"Installation failed: {proc.stderr}",
        device=device,
        hostname=hostname,
    )
