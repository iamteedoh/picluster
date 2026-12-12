# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configuration management for piCluster."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


DEFAULT_DATA_DIR = Path.home() / ".picluster"
CLUSTERS_FILE = "clusters.json"

# Default SSH keys (empty - user must provide during cluster creation)
DEFAULT_SSH_KEYS: list[str] = []

# Default user for ignition config (empty - user must provide during cluster creation)
DEFAULT_USER = ""

# UEFI Firmware URL (for Fedora CoreOS)
UEFI_FIRMWARE_URL = "https://github.com/pftf/RPi4/releases/download/v1.50/RPi4_UEFI_Firmware_v1.50.zip"
UEFI_FIRMWARE_VERSION = "v1.50"

# Ubuntu Server image URL (24.04 LTS for Raspberry Pi)
UBUNTU_IMAGE_URL = "https://cdimage.ubuntu.com/releases/24.04/release/ubuntu-24.04.3-preinstalled-server-arm64+raspi.img.xz"
UBUNTU_VERSION = "24.04 LTS"


class OSType(str, Enum):
    """Operating system types supported for provisioning."""

    COREOS = "coreos"
    UBUNTU = "ubuntu"

    def display_name(self) -> str:
        """Get display name for the OS type."""
        if self == OSType.COREOS:
            return "Fedora CoreOS"
        elif self == OSType.UBUNTU:
            return f"Ubuntu Server {UBUNTU_VERSION}"
        return self.value


@dataclass
class ClusterConfig:
    """Configuration for a single cluster."""

    name: str
    hostname_prefix: str
    nodes: dict[str, str] = field(default_factory=dict)  # hostname -> os_type
    dns_domain: str = ""  # Set via CLI during cluster creation
    unifi_group: str = ""
    username: str = ""  # Set via CLI during cluster creation
    ssh_keys: list[str] = field(default_factory=list)  # Set via CLI during cluster creation

    def get_next_hostname(self) -> str:
        """Generate the next available hostname for this cluster."""
        if not self.nodes:
            next_num = 0
        else:
            # Extract numbers from existing hostnames and find max
            numbers = []
            for node in self.nodes.keys():
                # Extract the number suffix (e.g., pi-node-01 -> 1)
                parts = node.rsplit("-", 1)
                if len(parts) == 2 and parts[1].isdigit():
                    numbers.append(int(parts[1]))
            next_num = max(numbers, default=-1) + 1

        return f"{self.hostname_prefix}-{next_num:02d}"

    def get_node_hostnames(self) -> list[str]:
        """Get list of node hostnames (for backward compatibility)."""
        return list(self.nodes.keys())

    def get_node_os(self, hostname: str) -> OSType:
        """Get the OS type for a node."""
        os_str = self.nodes.get(hostname, OSType.COREOS.value)
        return OSType(os_str)

    def add_node(self, hostname: str, os_type: OSType = OSType.COREOS) -> None:
        """Add a node to the cluster."""
        self.nodes[hostname] = os_type.value

    def update_node_os(self, hostname: str, os_type: OSType) -> None:
        """Update the OS type for an existing node."""
        if hostname in self.nodes:
            self.nodes[hostname] = os_type.value

    def remove_node(self, hostname: str) -> None:
        """Remove a node from the cluster."""
        if hostname in self.nodes:
            del self.nodes[hostname]

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "name": self.name,
            "hostname_prefix": self.hostname_prefix,
            "nodes": self.nodes,
            "dns_domain": self.dns_domain,
            "unifi_group": self.unifi_group,
            "username": self.username,
            "ssh_keys": self.ssh_keys,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ClusterConfig:
        """Create from dictionary with backward compatibility."""
        nodes_data = data.get("nodes", {})

        # Backward compatibility: convert list format to dict format
        if isinstance(nodes_data, list):
            # Old format: ["hostname1", "hostname2"]
            # New format: {"hostname1": "coreos", "hostname2": "coreos"}
            nodes_data = {hostname: OSType.COREOS.value for hostname in nodes_data}

        return cls(
            name=data["name"],
            hostname_prefix=data["hostname_prefix"],
            nodes=nodes_data,
            dns_domain=data.get("dns_domain", ""),
            unifi_group=data.get("unifi_group", ""),
            username=data.get("username", ""),
            ssh_keys=data.get("ssh_keys", []),
        )


@dataclass
class AppConfig:
    """Application-wide configuration."""

    data_dir: Path = field(default_factory=lambda: DEFAULT_DATA_DIR)
    clusters: dict[str, ClusterConfig] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Ensure data directory exists."""
        self.data_dir.mkdir(parents=True, exist_ok=True)

    @property
    def clusters_file(self) -> Path:
        """Path to the clusters JSON file."""
        return self.data_dir / CLUSTERS_FILE

    @property
    def images_dir(self) -> Path:
        """Path to the images cache directory."""
        images = self.data_dir / "images"
        images.mkdir(parents=True, exist_ok=True)
        return images

    def load(self) -> None:
        """Load configuration from disk."""
        if self.clusters_file.exists():
            with open(self.clusters_file) as f:
                data = json.load(f)
                self.clusters = {
                    name: ClusterConfig.from_dict(cluster_data)
                    for name, cluster_data in data.get("clusters", {}).items()
                }

    def save(self) -> None:
        """Save configuration to disk."""
        data = {"clusters": {name: cluster.to_dict() for name, cluster in self.clusters.items()}}
        with open(self.clusters_file, "w") as f:
            json.dump(data, f, indent=2)

    def add_cluster(self, cluster: ClusterConfig) -> None:
        """Add a new cluster."""
        self.clusters[cluster.name] = cluster
        self.save()

    def get_cluster(self, name: str) -> ClusterConfig | None:
        """Get a cluster by name."""
        return self.clusters.get(name)

    def list_clusters(self) -> list[ClusterConfig]:
        """List all clusters."""
        return list(self.clusters.values())


# Global config instance
_config: AppConfig | None = None


def get_config() -> AppConfig:
    """Get the global configuration instance."""
    global _config
    if _config is None:
        _config = AppConfig()
        _config.load()
    return _config
