# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ubuntu Server installation automation for Raspberry Pi."""

from __future__ import annotations

import lzma
import plistlib
import re
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from picluster.cloudinit import generate_cloud_init_config, generate_meta_data
from picluster.config import UBUNTU_IMAGE_URL, get_config


def is_macos() -> bool:
    """Check if running on macOS."""
    return sys.platform == "darwin"


def is_linux() -> bool:
    """Check if running on Linux."""
    return sys.platform.startswith("linux")

if TYPE_CHECKING:
    from rich.console import Console

# Base URL for Ubuntu releases
UBUNTU_RELEASES_BASE = "https://cdimage.ubuntu.com/releases"
# Pattern to match Ubuntu image filenames
UBUNTU_IMAGE_PATTERN = re.compile(
    r"ubuntu-(\d+\.\d+(?:\.\d+)?)-preinstalled-server-arm64\+raspi\.img\.xz"
)


@dataclass
class UbuntuVersion:
    """Information about an Ubuntu version."""

    version: str  # e.g., "24.04.3"
    filename: str
    url: str | None = None  # None for local-only versions
    is_local: bool = False
    file_size: int | None = None  # Size in bytes for local files

    @property
    def display_name(self) -> str:
        """Get display name for this version."""
        location = "local" if self.is_local else "online"
        size_str = ""
        if self.file_size:
            size_gb = self.file_size / (1024 * 1024 * 1024)
            size_str = f" ({size_gb:.1f} GB)"
        return f"Ubuntu Server {self.version}{size_str} [{location}]"

    @property
    def sort_key(self) -> tuple:
        """Get sort key for version comparison (newer first)."""
        parts = self.version.split(".")
        return tuple(int(p) for p in parts)


@dataclass
class UbuntuInstallResult:
    """Result of an Ubuntu installation operation."""

    success: bool
    message: str
    device: str
    hostname: str


def get_cached_image_path(filename: str | None = None) -> Path:
    """Get the path to a cached Ubuntu image.

    Args:
        filename: Specific filename, or None for default from config

    Returns:
        Path to the cached image file
    """
    config = get_config()
    if filename is None:
        # Extract filename from default URL
        url_path = urlparse(UBUNTU_IMAGE_URL).path
        filename = url_path.split("/")[-1]
    return config.images_dir / filename


def is_image_cached() -> bool:
    """Check if the default Ubuntu image is already cached.

    Returns:
        True if cached, False otherwise
    """
    return get_cached_image_path().exists()


def get_local_ubuntu_versions() -> list[UbuntuVersion]:
    """Get list of locally cached Ubuntu images.

    Returns:
        List of UbuntuVersion objects for local images
    """
    config = get_config()
    images_dir = config.images_dir
    versions = []

    if not images_dir.exists():
        return versions

    for file in images_dir.glob("ubuntu-*-preinstalled-server-arm64+raspi.img.xz"):
        match = UBUNTU_IMAGE_PATTERN.match(file.name)
        if match:
            version = match.group(1)
            versions.append(UbuntuVersion(
                version=version,
                filename=file.name,
                url=None,
                is_local=True,
                file_size=file.stat().st_size,
            ))

    # Sort by version (newest first)
    versions.sort(key=lambda v: v.sort_key, reverse=True)
    return versions


def get_online_ubuntu_versions(
    lts_version: str = "24.04",
    progress_callback: callable = None,
) -> list[UbuntuVersion]:
    """Check for available Ubuntu versions online.

    Args:
        lts_version: The LTS version to check (e.g., "24.04")
        progress_callback: Optional callback for status updates

    Returns:
        List of UbuntuVersion objects available online
    """
    if progress_callback:
        progress_callback("Checking for available Ubuntu versions...")

    versions = []
    release_url = f"{UBUNTU_RELEASES_BASE}/{lts_version}/release/"

    # Use curl to fetch the directory listing
    proc = subprocess.run(
        ["curl", "-sL", release_url],
        capture_output=True,
        text=True,
        timeout=30,
    )

    if proc.returncode != 0:
        return versions

    # Parse the HTML for image links
    # Look for links to arm64+raspi images
    pattern = r'href="(ubuntu-[\d.]+-preinstalled-server-arm64\+raspi\.img\.xz)"'
    matches = re.findall(pattern, proc.stdout)

    # Deduplicate (page may have multiple links to same file)
    seen_filenames: set[str] = set()
    for filename in matches:
        if filename in seen_filenames:
            continue
        seen_filenames.add(filename)

        match = UBUNTU_IMAGE_PATTERN.match(filename)
        if match:
            version = match.group(1)
            versions.append(UbuntuVersion(
                version=version,
                filename=filename,
                url=f"{release_url}{filename}",
                is_local=False,
            ))

    # Sort by version (newest first)
    versions.sort(key=lambda v: v.sort_key, reverse=True)
    return versions


def get_all_ubuntu_versions(
    progress_callback: callable = None,
) -> tuple[list[UbuntuVersion], list[UbuntuVersion], UbuntuVersion | None]:
    """Get all available Ubuntu versions (local and online).

    Returns:
        Tuple of (local_versions, online_versions, newest_online)
    """
    local_versions = get_local_ubuntu_versions()
    online_versions = get_online_ubuntu_versions(progress_callback=progress_callback)

    newest_online = online_versions[0] if online_versions else None

    return local_versions, online_versions, newest_online


def check_for_newer_version(
    progress_callback: callable = None,
) -> tuple[bool, UbuntuVersion | None, list[UbuntuVersion]]:
    """Check if a newer version is available online.

    Returns:
        Tuple of (newer_available, newest_version, local_versions)
    """
    local_versions = get_local_ubuntu_versions()
    online_versions = get_online_ubuntu_versions(progress_callback=progress_callback)

    if not online_versions:
        return False, None, local_versions

    newest_online = online_versions[0]

    # Check if we have this version locally
    local_version_set = {v.version for v in local_versions}

    if newest_online.version not in local_version_set:
        return True, newest_online, local_versions

    return False, newest_online, local_versions


def download_ubuntu_image(
    sudo_password: str,
    progress_callback: callable = None,
    version: UbuntuVersion | None = None,
) -> tuple[bool, str, Path]:
    """Download the Ubuntu image to the cache directory.

    Args:
        sudo_password: Password for sudo (not needed for download)
        progress_callback: Optional callback for progress updates
        version: Specific version to download, or None for default

    Returns:
        Tuple of (success, message, image_path)
    """
    config = get_config()

    if version is not None:
        # Use specified version
        if version.is_local:
            # Already have it locally
            image_path = config.images_dir / version.filename
            return True, f"Using cached image: {version.filename}", image_path
        else:
            # Need to download
            image_path = config.images_dir / version.filename
            download_url = version.url
    else:
        # Use default URL
        url_path = urlparse(UBUNTU_IMAGE_URL).path
        filename = url_path.split("/")[-1]
        image_path = config.images_dir / filename
        download_url = UBUNTU_IMAGE_URL

    if image_path.exists():
        return True, f"Using cached image: {image_path.name}", image_path

    if progress_callback:
        progress_callback(f"Downloading Ubuntu Server image (this may take a while)...")

    # Use curl with progress
    proc = subprocess.run(
        [
            "curl",
            "-L",
            "--progress-bar",
            "-o",
            str(image_path),
            download_url,
        ],
        capture_output=False,  # Show progress in terminal
    )

    if proc.returncode != 0:
        # Clean up partial download
        if image_path.exists():
            image_path.unlink()
        return False, "Failed to download Ubuntu image", image_path

    # Verify the downloaded file is actually an xz archive, not an HTML error page
    verify_proc = subprocess.run(
        ["file", str(image_path)],
        capture_output=True,
        text=True,
    )
    if "XZ compressed" not in verify_proc.stdout:
        # Downloaded file is not valid (probably an error page)
        if image_path.exists():
            image_path.unlink()
        return False, "Downloaded file is not a valid XZ image. URL may be incorrect.", image_path

    return True, f"Downloaded: {image_path.name}", image_path


def flash_ubuntu_image(
    device: str,
    sudo_password: str,
    progress_callback: callable = None,
    console: "Console | None" = None,
    image_path: Path | None = None,
) -> tuple[bool, str]:
    """Flash the Ubuntu image to a device.

    Args:
        device: Target device path (e.g., /dev/sda on Linux, /dev/disk2 on macOS)
        sudo_password: Password for sudo
        progress_callback: Optional callback for progress updates
        console: Optional Rich console for spinner display
        image_path: Path to image file, or None to use default

    Returns:
        Tuple of (success, message)
    """
    if image_path is None:
        image_path = get_cached_image_path()

    if not image_path.exists():
        return False, "Ubuntu image not found. Run download first."

    if progress_callback:
        progress_callback(f"Flashing Ubuntu to {device} (this may take several minutes)...")

    if is_macos():
        return _flash_ubuntu_image_macos(device, sudo_password, image_path, console)
    else:
        return _flash_ubuntu_image_linux(device, sudo_password, image_path, console)


def _flash_ubuntu_image_linux(
    device: str,
    sudo_password: str,
    image_path: Path,
    console: "Console | None" = None,
) -> tuple[bool, str]:
    """Flash Ubuntu image on Linux using Python lzma decompression piped to dd."""
    import time

    # First, authenticate sudo and cache credentials with a simple command
    # This avoids mixing password with data on the same stdin
    auth_result = subprocess.run(
        ["sudo", "-S", "-v"],  # -v validates/extends sudo timeout
        input=f"{sudo_password}\n".encode(),
        capture_output=True,
    )
    if auth_result.returncode != 0:
        return False, "Failed to authenticate with sudo"

    # Now run dd without -S flag, relying on cached sudo credentials
    dd_proc = subprocess.Popen(
        ["sudo", "dd", f"of={device}", "bs=4M", "status=progress", "conv=fsync"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    # Variables to store results from threads
    decompress_result: dict = {"done": False, "error": None}
    stderr_result: dict = {"data": b""}

    def run_decompress() -> None:
        """Decompress xz file and write to dd stdin."""
        try:
            # Stream decompressed data directly to dd (no password mixing)
            with lzma.open(image_path, "rb") as xz_file:
                while True:
                    chunk = xz_file.read(4 * 1024 * 1024)  # 4MB chunks
                    if not chunk:
                        break
                    if dd_proc.stdin:
                        dd_proc.stdin.write(chunk)

            # Close stdin to signal EOF to dd
            if dd_proc.stdin:
                dd_proc.stdin.close()
        except Exception as e:
            decompress_result["error"] = str(e)
            # Try to close stdin on error
            if dd_proc.stdin:
                try:
                    dd_proc.stdin.close()
                except Exception:
                    pass
        finally:
            decompress_result["done"] = True

    def read_stderr() -> None:
        """Read stderr from dd process."""
        if dd_proc.stderr:
            stderr_result["data"] = dd_proc.stderr.read()

    # Start threads
    decompress_thread = threading.Thread(target=run_decompress)
    stderr_thread = threading.Thread(target=read_stderr)
    decompress_thread.start()
    stderr_thread.start()

    # Show spinner while waiting for decompression to complete
    if console:
        with console.status(
            "[bold cyan]Flashing image to disk...[/bold cyan]",
            spinner="dots",
            spinner_style="cyan",
        ):
            while not decompress_result["done"]:
                time.sleep(0.1)

    # Wait for threads to finish
    decompress_thread.join()

    # Wait for dd to finish
    dd_proc.wait()
    stderr_thread.join()

    # Check decompression error first
    if decompress_result["error"]:
        return False, f"Failed to decompress image: {decompress_result['error']}"

    # Check dd return code
    if dd_proc.returncode != 0:
        stderr_text = stderr_result["data"].decode() if stderr_result["data"] else "Unknown error"
        return False, f"Failed to flash image: {stderr_text}"

    # Sync to ensure all data is written
    subprocess.run(["sync"], capture_output=True)

    # Re-read partition table so kernel sees new partitions
    # Try multiple methods for compatibility across distributions

    # Method 1: partprobe (most common)
    subprocess.run(["sudo", "partprobe", device], capture_output=True)

    # Method 2: blockdev --rereadpt (works on most Linux systems)
    subprocess.run(["sudo", "blockdev", "--rereadpt", device], capture_output=True)

    # Method 3: hdparm -z (alternative method)
    subprocess.run(["sudo", "hdparm", "-z", device], capture_output=True)

    # Give kernel/udev time to process partition table and create device nodes
    time.sleep(3)

    # Trigger udev to process new partitions
    subprocess.run(["sudo", "udevadm", "settle"], capture_output=True)

    return True, "Ubuntu image flashed successfully"


def _flash_ubuntu_image_macos(
    device: str,
    sudo_password: str,
    image_path: Path,
    console: "Console | None" = None,
) -> tuple[bool, str]:
    """Flash Ubuntu image on macOS using Python lzma decompression piped to dd."""
    import time

    disk_name = device.replace("/dev/", "")

    # Unmount the disk first (required on macOS)
    subprocess.run(["diskutil", "unmountDisk", disk_name], capture_output=True)

    # Use raw device for faster writes (/dev/rdiskN instead of /dev/diskN)
    raw_device = device.replace("/dev/disk", "/dev/rdisk")

    # First, authenticate sudo and cache credentials with a simple command
    # This avoids mixing password with data on the same stdin
    auth_result = subprocess.run(
        ["sudo", "-S", "-v"],  # -v validates/extends sudo timeout
        input=f"{sudo_password}\n".encode(),
        capture_output=True,
    )
    if auth_result.returncode != 0:
        return False, "Failed to authenticate with sudo"

    # Now run dd without -S flag, relying on cached sudo credentials
    # macOS dd doesn't have status=progress or conv=fsync
    dd_proc = subprocess.Popen(
        ["sudo", "dd", f"of={raw_device}", "bs=4m"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    # Variables to store results from threads
    decompress_result: dict = {"done": False, "error": None}
    stderr_result: dict = {"data": b""}

    def run_decompress() -> None:
        """Decompress xz file and write to dd stdin."""
        try:
            # Stream decompressed data directly to dd (no password mixing)
            with lzma.open(image_path, "rb") as xz_file:
                while True:
                    chunk = xz_file.read(4 * 1024 * 1024)  # 4MB chunks
                    if not chunk:
                        break
                    if dd_proc.stdin:
                        dd_proc.stdin.write(chunk)

            # Close stdin to signal EOF to dd
            if dd_proc.stdin:
                dd_proc.stdin.close()
        except Exception as e:
            decompress_result["error"] = str(e)
            # Try to close stdin on error
            if dd_proc.stdin:
                try:
                    dd_proc.stdin.close()
                except Exception:
                    pass
        finally:
            decompress_result["done"] = True

    def read_stderr() -> None:
        """Read stderr from dd process."""
        if dd_proc.stderr:
            stderr_result["data"] = dd_proc.stderr.read()

    # Start threads
    decompress_thread = threading.Thread(target=run_decompress)
    stderr_thread = threading.Thread(target=read_stderr)
    decompress_thread.start()
    stderr_thread.start()

    # Show spinner while waiting for decompression to complete
    if console:
        with console.status(
            "[bold cyan]Flashing image to disk...[/bold cyan]",
            spinner="dots",
            spinner_style="cyan",
        ):
            while not decompress_result["done"]:
                time.sleep(0.1)

    # Wait for threads to finish
    decompress_thread.join()

    # Wait for dd to finish
    dd_proc.wait()
    stderr_thread.join()

    # Check decompression error first
    if decompress_result["error"]:
        return False, f"Failed to decompress image: {decompress_result['error']}"

    # Check dd return code
    if dd_proc.returncode != 0:
        stderr_text = stderr_result["data"].decode() if stderr_result["data"] else "Unknown error"
        return False, f"Failed to flash image: {stderr_text}"

    # Sync to ensure all data is written
    subprocess.run(["sync"], capture_output=True)

    # Wait for macOS to recognize the new partitions
    time.sleep(3)

    return True, "Ubuntu image flashed successfully"


def get_ubuntu_boot_partition(device: str) -> str | None:
    """Get the boot partition path for an Ubuntu installation.

    Ubuntu for Raspberry Pi uses partition 1 as system-boot.

    Args:
        device: Device path (e.g., /dev/sda on Linux, /dev/disk2 on macOS)

    Returns:
        Boot partition path (e.g., /dev/sda1 on Linux, /dev/disk2s1 on macOS) or None if not found
    """
    if is_macos():
        return _get_ubuntu_boot_partition_macos(device)
    else:
        return _get_ubuntu_boot_partition_linux(device)


def _get_ubuntu_boot_partition_linux(device: str) -> str | None:
    """Get the boot partition path (Linux)."""
    import os
    import time

    # Ubuntu boot partition is partition 1
    boot_partition = f"{device}1"

    # Wait for partition to appear (udev may take a moment after flashing)
    # Try for up to 15 seconds with multiple checks
    for attempt in range(30):
        # Check if device node exists
        if os.path.exists(boot_partition):
            # Verify with lsblk
            result = subprocess.run(["lsblk", boot_partition], capture_output=True, text=True)
            if result.returncode == 0:
                return boot_partition

        # Every 5 attempts, try to re-trigger partition scan
        if attempt > 0 and attempt % 5 == 0:
            subprocess.run(["sudo", "partprobe", device], capture_output=True)
            subprocess.run(["sudo", "udevadm", "settle"], capture_output=True)

        time.sleep(0.5)

    return None


def _get_ubuntu_boot_partition_macos(device: str) -> str | None:
    """Get the boot partition path (macOS)."""
    # macOS uses /dev/diskNsM format for partitions
    # Ubuntu boot partition is partition 1, so /dev/disk2 -> /dev/disk2s1
    disk_name = device.replace("/dev/", "")
    boot_partition = f"/dev/{disk_name}s1"

    # Wait for partition to appear
    import time
    for _ in range(10):
        result = subprocess.run(
            ["diskutil", "info", f"{disk_name}s1"],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return boot_partition
        time.sleep(0.5)

    return None


def configure_cloud_init(
    device: str,
    hostname: str,
    sudo_password: str,
    progress_callback: callable = None,
    username: str = "",
    ssh_keys: list[str] | None = None,
) -> tuple[bool, str]:
    """Configure cloud-init on the Ubuntu boot partition.

    Args:
        device: Device path (e.g., /dev/sda)
        hostname: Hostname for the node
        sudo_password: Password for sudo
        progress_callback: Optional callback for progress updates
        username: Username for the node
        ssh_keys: SSH public keys for the node

    Returns:
        Tuple of (success, message)
    """
    if progress_callback:
        progress_callback("Configuring cloud-init...")

    boot_partition = get_ubuntu_boot_partition(device)
    if not boot_partition:
        return False, f"Could not find boot partition for {device}"

    # Create temporary mount point (Linux) or use diskutil's mount point (macOS)
    if is_macos():
        # On macOS, diskutil mounts to /Volumes automatically
        partition_name = boot_partition.replace("/dev/", "")
        proc = subprocess.run(
            ["diskutil", "mount", partition_name],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            return False, f"Failed to mount boot partition: {proc.stderr}"

        # Get the mount point from diskutil info
        info_proc = subprocess.run(
            ["diskutil", "info", "-plist", partition_name],
            capture_output=True,
        )
        if info_proc.returncode != 0:
            return False, "Failed to get mount point info"

        info = plistlib.loads(info_proc.stdout)
        mount_point = Path(info.get("MountPoint", "/Volumes/system-boot"))
    else:
        mount_point = Path(tempfile.mkdtemp(prefix="picluster-ubuntu-"))

        # Mount the boot partition
        proc = subprocess.run(
            ["sudo", "-S", "mount", boot_partition, str(mount_point)],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )

        if proc.returncode != 0:
            return False, f"Failed to mount boot partition: {proc.stderr}"

    try:
        # Generate cloud-init config
        user_data = generate_cloud_init_config(hostname, username=username, ssh_keys=ssh_keys)
        meta_data = generate_meta_data(hostname)

        # Write user-data using temp file to avoid sudo password in content
        user_data_path = mount_point / "user-data"
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as tmp:
            tmp.write(user_data)
            tmp_user_data = tmp.name

        proc = subprocess.run(
            ["sudo", "-S", "cp", tmp_user_data, str(user_data_path)],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )
        Path(tmp_user_data).unlink()  # Clean up temp file

        if proc.returncode != 0:
            _unmount(mount_point, sudo_password)
            return False, f"Failed to write user-data: {proc.stderr}"

        # Write meta-data using temp file
        meta_data_path = mount_point / "meta-data"
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as tmp:
            tmp.write(meta_data)
            tmp_meta_data = tmp.name

        proc = subprocess.run(
            ["sudo", "-S", "cp", tmp_meta_data, str(meta_data_path)],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )
        Path(tmp_meta_data).unlink()  # Clean up temp file

        if proc.returncode != 0:
            _unmount(mount_point, sudo_password)
            return False, f"Failed to write meta-data: {proc.stderr}"

        # Verify the files were written correctly
        verify_proc = subprocess.run(
            ["sudo", "-S", "head", "-1", str(user_data_path)],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )
        first_line = verify_proc.stdout.strip()
        if not first_line.startswith("#cloud-config"):
            _unmount(mount_point, sudo_password)
            return False, f"user-data verification failed: first line is '{first_line}', expected '#cloud-config'"

        if progress_callback:
            progress_callback(f"Verified user-data starts with: {first_line}")

        # Unmount
        if not _unmount(mount_point, sudo_password):
            return False, "Failed to unmount boot partition"

        # On macOS, eject the disk to prevent "not ejected properly" warning
        if is_macos():
            disk_name = device.replace("/dev/", "")
            subprocess.run(["diskutil", "eject", disk_name], capture_output=True)

        return True, "Cloud-init configured successfully"

    finally:
        # Cleanup mount point (only on Linux - macOS uses /Volumes managed by system)
        if not is_macos():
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
    subprocess.run(["sync"], capture_output=True)

    if is_macos():
        # On macOS, try multiple unmount methods
        # First try normal unmount
        proc = subprocess.run(
            ["diskutil", "unmount", str(mount_point)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return True

        # Try force unmount if normal fails
        proc = subprocess.run(
            ["diskutil", "unmount", "force", str(mount_point)],
            capture_output=True,
            text=True,
        )
        return proc.returncode == 0
    else:
        proc = subprocess.run(
            ["sudo", "-S", "umount", str(mount_point)],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )
    return proc.returncode == 0


def run_ubuntu_installer(
    device: str,
    hostname: str,
    sudo_password: str,
    progress_callback: callable = None,
    console: "Console | None" = None,
    version: UbuntuVersion | None = None,
    username: str = "",
    ssh_keys: list[str] | None = None,
) -> UbuntuInstallResult:
    """Run the complete Ubuntu installation process.

    Args:
        device: Target device path (e.g., /dev/sda)
        hostname: Hostname for the node
        sudo_password: Password for sudo
        progress_callback: Optional callback for progress updates
        console: Optional Rich console for spinner display during flash
        version: Specific Ubuntu version to use, or None for default/selected
        username: Username for the node
        ssh_keys: SSH public keys for the node

    Returns:
        UbuntuInstallResult with success status and message
    """
    # Step 1: Download image (if not cached)
    success, message, image_path = download_ubuntu_image(sudo_password, progress_callback, version)
    if not success:
        return UbuntuInstallResult(
            success=False,
            message=message,
            device=device,
            hostname=hostname,
        )

    if progress_callback:
        progress_callback(message)

    # Step 2: Flash image to device
    success, message = flash_ubuntu_image(device, sudo_password, progress_callback, console, image_path)
    if not success:
        return UbuntuInstallResult(
            success=False,
            message=message,
            device=device,
            hostname=hostname,
        )

    if progress_callback:
        progress_callback(message)

    # Step 3: Configure cloud-init
    success, message = configure_cloud_init(
        device, hostname, sudo_password, progress_callback, username=username, ssh_keys=ssh_keys
    )
    if not success:
        return UbuntuInstallResult(
            success=False,
            message=message,
            device=device,
            hostname=hostname,
        )

    return UbuntuInstallResult(
        success=True,
        message="Ubuntu Server installation completed successfully",
        device=device,
        hostname=hostname,
    )
