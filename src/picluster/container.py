# SPDX-License-Identifier: AGPL-3.0-or-later
"""Container runtime detection and management."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from enum import Enum


class ContainerRuntime(Enum):
    """Supported container runtimes."""

    DOCKER = "docker"
    PODMAN = "podman"


@dataclass
class RuntimeStatus:
    """Status of a container runtime."""

    runtime: ContainerRuntime
    installed: bool
    running: bool
    version: str | None = None
    error: str | None = None


def check_runtime_status(runtime: ContainerRuntime) -> RuntimeStatus:
    """Check if a container runtime is installed and running.

    Args:
        runtime: The container runtime to check

    Returns:
        RuntimeStatus with installation and running status
    """
    cmd = runtime.value

    # Check if installed
    if not shutil.which(cmd):
        return RuntimeStatus(
            runtime=runtime,
            installed=False,
            running=False,
            error=f"{cmd} not found in PATH",
        )

    # Get version
    version = None
    try:
        result = subprocess.run(
            [cmd, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            version = result.stdout.strip().split("\n")[0]
    except (subprocess.TimeoutExpired, OSError):
        pass

    # Check if daemon is running (docker) or if podman can run
    running = False
    error = None

    if runtime == ContainerRuntime.DOCKER:
        # Docker needs the daemon running
        try:
            result = subprocess.run(
                ["docker", "info"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            running = result.returncode == 0
            if not running:
                error = "Docker daemon is not running. Start with: sudo systemctl start docker"
        except subprocess.TimeoutExpired:
            error = "Docker daemon not responding"
        except OSError as e:
            error = str(e)
    else:
        # Podman is daemonless, just check it can run
        try:
            result = subprocess.run(
                ["podman", "info"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            running = result.returncode == 0
            if not running:
                error = f"Podman error: {result.stderr.strip()}"
        except subprocess.TimeoutExpired:
            error = "Podman not responding"
        except OSError as e:
            error = str(e)

    return RuntimeStatus(
        runtime=runtime,
        installed=True,
        running=running,
        version=version,
        error=error,
    )


def get_available_runtimes() -> list[RuntimeStatus]:
    """Get status of all supported container runtimes.

    Returns:
        List of RuntimeStatus for each supported runtime
    """
    return [
        check_runtime_status(ContainerRuntime.DOCKER),
        check_runtime_status(ContainerRuntime.PODMAN),
    ]


def get_install_instructions(runtime: ContainerRuntime) -> str:
    """Get installation instructions for a container runtime.

    Args:
        runtime: The container runtime

    Returns:
        Installation instructions as a string
    """
    if runtime == ContainerRuntime.DOCKER:
        return """To install Docker:
  Ubuntu/Debian: sudo apt install docker.io && sudo systemctl enable --now docker
  Fedora:        sudo dnf install docker && sudo systemctl enable --now docker
  Add yourself to docker group: sudo usermod -aG docker $USER (then logout/login)"""
    else:
        return """To install Podman:
  Ubuntu/Debian: sudo apt install podman
  Fedora:        sudo dnf install podman
  Podman runs rootless by default - no daemon needed."""
