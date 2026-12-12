# SPDX-License-Identifier: AGPL-3.0-or-later
"""SSH key synchronization utilities for cluster nodes."""

from __future__ import annotations

import base64
import subprocess
from dataclasses import dataclass, field


@dataclass
class SSHKey:
    """Represents a parsed SSH public key."""

    key_type: str
    key_data: str
    comment: str = ""

    @property
    def full_key(self) -> str:
        """Return the full key line."""
        if self.comment:
            return f"{self.key_type} {self.key_data} {self.comment}"
        return f"{self.key_type} {self.key_data}"

    @property
    def key_id(self) -> str:
        """Return unique identifier (type + data, ignoring comment)."""
        return f"{self.key_type} {self.key_data}"

    @classmethod
    def parse(cls, line: str) -> SSHKey | None:
        """Parse an SSH key line.

        Args:
            line: A line from authorized_keys file

        Returns:
            SSHKey object or None if invalid
        """
        line = line.strip()
        if not line or line.startswith("#"):
            return None

        parts = line.split(None, 2)
        if len(parts) < 2:
            return None

        key_type = parts[0]
        # Validate key type
        valid_types = (
            "ssh-rsa", "ssh-dss", "ssh-ed25519",
            "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
            "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
        )
        if not key_type.startswith(valid_types):
            return None

        key_data = parts[1]
        comment = parts[2] if len(parts) > 2 else ""

        return cls(key_type=key_type, key_data=key_data, comment=comment)


@dataclass
class NodeKeyResult:
    """Result of fetching keys from a node."""

    hostname: str
    success: bool
    keys: list[SSHKey] = field(default_factory=list)
    message: str = ""
    via_relay: str | None = None  # If reached via another node


@dataclass
class SyncResult:
    """Result of syncing keys to a node."""

    hostname: str
    success: bool
    message: str
    via_relay: str | None = None  # If synced via another node


def fetch_authorized_keys(
    hostname: str,
    dns_domain: str,
    username: str,
) -> NodeKeyResult:
    """Fetch authorized_keys from a node via direct SSH.

    Args:
        hostname: Node hostname
        dns_domain: DNS domain for the cluster
        username: SSH username

    Returns:
        NodeKeyResult with keys and status
    """
    fqdn = f"{hostname}.{dns_domain}"

    for target in [fqdn, hostname]:
        try:
            result = subprocess.run(
                [
                    "ssh",
                    "-o", "BatchMode=yes",
                    "-o", "ConnectTimeout=10",
                    "-o", "StrictHostKeyChecking=accept-new",
                    f"{username}@{target}",
                    "cat ~/.ssh/authorized_keys 2>/dev/null || echo ''",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                if "Connection refused" in result.stderr:
                    continue
                if "No route to host" in result.stderr:
                    continue
                if "Could not resolve hostname" in result.stderr:
                    continue
                if "Permission denied" in result.stderr:
                    return NodeKeyResult(
                        hostname=hostname,
                        success=False,
                        message="SSH authentication failed",
                    )
                continue

            # Parse the keys
            keys = []
            for line in result.stdout.splitlines():
                key = SSHKey.parse(line)
                if key:
                    keys.append(key)

            return NodeKeyResult(
                hostname=hostname,
                success=True,
                keys=keys,
                message=f"Found {len(keys)} key(s)",
            )

        except subprocess.TimeoutExpired:
            continue
        except Exception:
            continue

    return NodeKeyResult(
        hostname=hostname,
        success=False,
        message="Failed to connect - node may be offline",
    )


def fetch_authorized_keys_via_relay(
    hostname: str,
    dns_domain: str,
    username: str,
    relay_host: str,
) -> NodeKeyResult:
    """Fetch authorized_keys from a node by SSHing through a relay node.

    This SSHs to relay_host, then from there SSHs to hostname.
    The relay node must be able to SSH to the target node.

    Args:
        hostname: Target node hostname
        dns_domain: DNS domain for the cluster
        username: SSH username
        relay_host: Hostname of the relay node (must be directly accessible)

    Returns:
        NodeKeyResult with keys and status
    """
    target_fqdn = f"{hostname}.{dns_domain}"
    relay_fqdn = f"{relay_host}.{dns_domain}"

    # Try relay with FQDN first, then short hostname
    for relay in [relay_fqdn, relay_host]:
        for target in [target_fqdn, hostname]:
            try:
                # SSH to relay, then from relay SSH to target
                # The relay node uses its own SSH keys to reach the target
                remote_cmd = f"ssh -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new {username}@{target} 'cat ~/.ssh/authorized_keys 2>/dev/null || echo \"\"'"

                result = subprocess.run(
                    [
                        "ssh",
                        "-o", "BatchMode=yes",
                        "-o", "ConnectTimeout=15",
                        "-o", "StrictHostKeyChecking=accept-new",
                        f"{username}@{relay}",
                        remote_cmd,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=45,
                )

                if result.returncode != 0:
                    # Check if it's a relay connection issue
                    if "Permission denied" in result.stderr and relay in result.stderr:
                        return NodeKeyResult(
                            hostname=hostname,
                            success=False,
                            message=f"Cannot connect to relay {relay_host}",
                            via_relay=relay_host,
                        )
                    # Check if it's a target connection issue
                    if "Permission denied" in result.stderr:
                        continue  # Try next target format
                    if "Connection refused" in result.stderr:
                        continue
                    if "No route to host" in result.stderr:
                        continue
                    continue

                # Parse the keys
                keys = []
                for line in result.stdout.splitlines():
                    key = SSHKey.parse(line)
                    if key:
                        keys.append(key)

                return NodeKeyResult(
                    hostname=hostname,
                    success=True,
                    keys=keys,
                    message=f"Found {len(keys)} key(s)",
                    via_relay=relay_host,
                )

            except subprocess.TimeoutExpired:
                continue
            except Exception:
                continue

    return NodeKeyResult(
        hostname=hostname,
        success=False,
        message=f"Failed to connect via {relay_host}",
        via_relay=relay_host,
    )


def merge_keys(key_results: list[NodeKeyResult]) -> list[SSHKey]:
    """Merge keys from multiple nodes, deduplicating by key content.

    Args:
        key_results: List of NodeKeyResult from each node

    Returns:
        List of unique SSHKey objects
    """
    seen_keys: dict[str, SSHKey] = {}

    for result in key_results:
        if not result.success:
            continue
        for key in result.keys:
            key_id = key.key_id
            if key_id not in seen_keys:
                seen_keys[key_id] = key
            else:
                # Prefer keys with comments over those without
                existing = seen_keys[key_id]
                if not existing.comment and key.comment:
                    seen_keys[key_id] = key

    return list(seen_keys.values())


def push_authorized_keys(
    hostname: str,
    dns_domain: str,
    username: str,
    keys: list[SSHKey],
) -> SyncResult:
    """Push authorized_keys to a node via direct SSH.

    Args:
        hostname: Node hostname
        dns_domain: DNS domain for the cluster
        username: SSH username
        keys: List of SSHKey objects to write

    Returns:
        SyncResult with status
    """
    fqdn = f"{hostname}.{dns_domain}"

    # Build the authorized_keys content
    content = "\n".join(key.full_key for key in keys) + "\n"

    for target in [fqdn, hostname]:
        try:
            result = subprocess.run(
                [
                    "ssh",
                    "-o", "BatchMode=yes",
                    "-o", "ConnectTimeout=10",
                    "-o", "StrictHostKeyChecking=accept-new",
                    f"{username}@{target}",
                    "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat > ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys",
                ],
                input=content,
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                if "Connection refused" in result.stderr:
                    continue
                if "No route to host" in result.stderr:
                    continue
                if "Could not resolve hostname" in result.stderr:
                    continue
                if "Permission denied" in result.stderr:
                    return SyncResult(
                        hostname=hostname,
                        success=False,
                        message="SSH authentication failed",
                    )
                return SyncResult(
                    hostname=hostname,
                    success=False,
                    message=f"Failed to write keys: {result.stderr}",
                )

            return SyncResult(
                hostname=hostname,
                success=True,
                message=f"Synced {len(keys)} key(s)",
            )

        except subprocess.TimeoutExpired:
            continue
        except Exception:
            continue

    return SyncResult(
        hostname=hostname,
        success=False,
        message="Failed to connect - node may be offline",
    )


def push_authorized_keys_via_relay(
    hostname: str,
    dns_domain: str,
    username: str,
    keys: list[SSHKey],
    relay_host: str,
) -> SyncResult:
    """Push authorized_keys to a node by SSHing through a relay node.

    This SSHs to relay_host, then from there SSHs to hostname to write the keys.
    The relay node must be able to SSH to the target node.

    Args:
        hostname: Target node hostname
        dns_domain: DNS domain for the cluster
        username: SSH username
        keys: List of SSHKey objects to write
        relay_host: Hostname of the relay node (must be directly accessible)

    Returns:
        SyncResult with status
    """
    target_fqdn = f"{hostname}.{dns_domain}"
    relay_fqdn = f"{relay_host}.{dns_domain}"

    # Build the authorized_keys content and base64 encode it for safe transfer
    content = "\n".join(key.full_key for key in keys) + "\n"
    content_b64 = base64.b64encode(content.encode()).decode()

    # Try relay with FQDN first, then short hostname
    for relay in [relay_fqdn, relay_host]:
        for target in [target_fqdn, hostname]:
            try:
                # SSH to relay, then from relay SSH to target
                # Use base64 to safely pass the key content through the nested SSH
                remote_cmd = (
                    f"echo '{content_b64}' | base64 -d | "
                    f"ssh -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new "
                    f"{username}@{target} 'mkdir -p ~/.ssh && chmod 700 ~/.ssh && "
                    f"cat > ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys'"
                )

                result = subprocess.run(
                    [
                        "ssh",
                        "-o", "BatchMode=yes",
                        "-o", "ConnectTimeout=15",
                        "-o", "StrictHostKeyChecking=accept-new",
                        f"{username}@{relay}",
                        remote_cmd,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=45,
                )

                if result.returncode != 0:
                    # Check if it's a relay connection issue
                    if "Permission denied" in result.stderr and relay in result.stderr:
                        return SyncResult(
                            hostname=hostname,
                            success=False,
                            message=f"Cannot connect to relay {relay_host}",
                            via_relay=relay_host,
                        )
                    # Check if it's a target connection issue
                    if "Permission denied" in result.stderr:
                        continue  # Try next target format
                    if "Connection refused" in result.stderr:
                        continue
                    if "No route to host" in result.stderr:
                        continue
                    continue

                return SyncResult(
                    hostname=hostname,
                    success=True,
                    message=f"Synced {len(keys)} key(s)",
                    via_relay=relay_host,
                )

            except subprocess.TimeoutExpired:
                continue
            except Exception:
                continue

    return SyncResult(
        hostname=hostname,
        success=False,
        message=f"Failed to connect via {relay_host}",
        via_relay=relay_host,
    )
