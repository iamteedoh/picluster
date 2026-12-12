# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cloud-init configuration generation for Ubuntu Server."""

from __future__ import annotations

import yaml
from pathlib import Path

from picluster.oled import (
    get_oled_cloud_init_bootcmd,
    get_oled_cloud_init_files,
    get_oled_cloud_init_packages,
    get_oled_cloud_init_runcmd,
)


def generate_cloud_init_config(
    hostname: str,
    username: str = "",
    ssh_keys: list[str] | None = None,
    include_oled: bool = True,
) -> str:
    """Generate a cloud-init user-data config for a node.

    Args:
        hostname: The hostname for the node
        username: The user to create (required)
        ssh_keys: List of SSH public keys to authorize
        include_oled: Whether to include OLED display setup

    Returns:
        Cloud-init config as YAML string

    Raises:
        ValueError: If username is empty
    """
    # Validate username
    if not username:
        raise ValueError("Username is required for cloud-init configuration")

    # Use empty list if no keys provided
    if ssh_keys is None:
        ssh_keys = []

    config: dict = {
        "hostname": hostname,
        "manage_etc_hosts": True,
        # Disable SSH password authentication - keys only
        "ssh_pwauth": False,
        # User configuration
        "users": [
            {
                "name": username,
                "groups": ["sudo", "adm", "dialout", "i2c"],
                "shell": "/bin/bash",
                "sudo": "ALL=(ALL) NOPASSWD:ALL",
                "lock_passwd": False,  # Don't lock the account
                "ssh_authorized_keys": ssh_keys,
            }
        ],
        # Disable password expiry for the user
        "chpasswd": {
            "expire": False,
        },
        "package_update": True,
        "package_upgrade": True,
    }

    # Add OLED support if requested
    if include_oled:
        config["packages"] = get_oled_cloud_init_packages()
        config["bootcmd"] = get_oled_cloud_init_bootcmd()
        config["write_files"] = get_oled_cloud_init_files()
        config["runcmd"] = get_oled_cloud_init_runcmd()

    # Convert to YAML with #cloud-config header
    yaml_content = yaml.dump(config, default_flow_style=False, sort_keys=False)
    return f"#cloud-config\n{yaml_content}"


def write_cloud_init_config(config: str, output_path: Path) -> None:
    """Write a cloud-init config to a file.

    Args:
        config: The cloud-init config YAML string
        output_path: Path to write the config to
    """
    with open(output_path, "w") as f:
        f.write(config)


def generate_and_save_cloud_init(
    hostname: str,
    output_dir: Path,
    username: str = "",
    ssh_keys: list[str] | None = None,
    include_oled: bool = True,
) -> Path:
    """Generate and save a cloud-init config for a node.

    Args:
        hostname: The hostname for the node
        output_dir: Directory to save the config in
        username: The user to create
        ssh_keys: List of SSH public keys to authorize
        include_oled: Whether to include OLED display setup

    Returns:
        Path to the saved config file
    """
    config = generate_cloud_init_config(hostname, username, ssh_keys, include_oled)
    output_path = output_dir / f"user-data-{hostname}"
    write_cloud_init_config(config, output_path)
    return output_path


def generate_meta_data(hostname: str) -> str:
    """Generate cloud-init meta-data.

    Args:
        hostname: The hostname for the node

    Returns:
        Meta-data content
    """
    return f"instance-id: {hostname}\nlocal-hostname: {hostname}\n"
