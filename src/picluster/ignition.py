# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ignition configuration generation for Fedora CoreOS."""

from __future__ import annotations

import json
from pathlib import Path


def generate_ignition_config(
    hostname: str,
    username: str = "",
    ssh_keys: list[str] | None = None,
) -> dict:
    """Generate an Ignition config for a node.

    Args:
        hostname: The hostname for the node
        username: The user to create (required)
        ssh_keys: List of SSH public keys to authorize

    Returns:
        Ignition config as a dictionary

    Raises:
        ValueError: If username is empty
    """
    # Validate username
    if not username:
        raise ValueError("Username is required for Ignition configuration")

    # Use empty list if no keys provided
    if ssh_keys is None:
        ssh_keys = []

    return {
        "ignition": {"version": "3.4.0"},
        "passwd": {
            "users": [
                {
                    "groups": ["wheel", "sudo"],
                    "name": username,
                    "sshAuthorizedKeys": ssh_keys,
                }
            ]
        },
        "storage": {
            "files": [
                {
                    "path": "/etc/hostname",
                    "contents": {"source": f"data:,{hostname}"},
                    "mode": 420,
                }
            ]
        },
    }


def write_ignition_config(config: dict, output_path: Path) -> None:
    """Write an Ignition config to a file.

    Args:
        config: The Ignition config dictionary
        output_path: Path to write the config to
    """
    with open(output_path, "w") as f:
        json.dump(config, f, indent=2)


def generate_and_save_ignition(
    hostname: str,
    output_dir: Path,
    username: str = "",
    ssh_keys: list[str] | None = None,
) -> Path:
    """Generate and save an Ignition config for a node.

    Args:
        hostname: The hostname for the node
        output_dir: Directory to save the config in
        username: The user to create
        ssh_keys: List of SSH public keys to authorize

    Returns:
        Path to the saved config file
    """
    config = generate_ignition_config(hostname, username, ssh_keys)
    output_path = output_dir / f"config-{hostname}.ign"
    write_ignition_config(config, output_path)
    return output_path
