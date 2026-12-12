# SPDX-License-Identifier: AGPL-3.0-or-later
"""Power management utilities for cluster nodes."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass


@dataclass
class ShutdownResult:
    """Result of a shutdown operation."""

    hostname: str
    success: bool
    message: str


def shutdown_node(
    hostname: str,
    dns_domain: str,
    username: str = "",
    reboot: bool = False,
) -> ShutdownResult:
    """Shutdown or reboot a node via SSH.

    Args:
        hostname: Node hostname
        dns_domain: DNS domain for the cluster
        username: SSH username
        reboot: If True, reboot instead of shutdown

    Returns:
        ShutdownResult with status and message
    """
    fqdn = f"{hostname}.{dns_domain}"
    command = "sudo reboot" if reboot else "sudo poweroff"
    action = "reboot" if reboot else "shutdown"

    # Try FQDN first, then short hostname
    for target in [fqdn, hostname]:
        try:
            # Use SSH with options to avoid hanging:
            # - BatchMode=yes: Don't prompt for password
            # - ConnectTimeout=10: Timeout for connection
            # - StrictHostKeyChecking=no: Don't prompt for host key (useful for reprovisioned nodes)
            result = subprocess.run(
                [
                    "ssh",
                    "-o", "BatchMode=yes",
                    "-o", "ConnectTimeout=10",
                    "-o", "StrictHostKeyChecking=accept-new",
                    f"{username}@{target}",
                    command,
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )

            # SSH to shutdown/reboot will often return non-zero because connection closes
            # Consider it successful if we connected (no "Connection refused" etc.)
            if "Connection refused" in result.stderr:
                continue
            if "No route to host" in result.stderr:
                continue
            if "Could not resolve hostname" in result.stderr:
                continue
            if "Permission denied" in result.stderr:
                return ShutdownResult(
                    hostname=hostname,
                    success=False,
                    message=f"SSH auth failed for {hostname}. Add your public key to the node's authorized_keys.",
                )

            return ShutdownResult(
                hostname=hostname,
                success=True,
                message=f"Node {hostname} is shutting down..." if not reboot else f"Node {hostname} is rebooting...",
            )

        except subprocess.TimeoutExpired:
            # Timeout during shutdown is often expected as the node goes down
            return ShutdownResult(
                hostname=hostname,
                success=True,
                message=f"Node {hostname} is shutting down..." if not reboot else f"Node {hostname} is rebooting...",
            )
        except Exception as e:
            continue

    return ShutdownResult(
        hostname=hostname,
        success=False,
        message=f"Failed to connect to {hostname}. Node may be offline or unreachable.",
    )


def shutdown_multiple_nodes(
    hostnames: list[str],
    dns_domain: str,
    username: str = "",
    reboot: bool = False,
) -> list[ShutdownResult]:
    """Shutdown or reboot multiple nodes in parallel.

    Args:
        hostnames: List of node hostnames
        dns_domain: DNS domain for the cluster
        username: SSH username
        reboot: If True, reboot instead of shutdown

    Returns:
        List of ShutdownResult for each node (in same order as hostnames)
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Use a thread pool to send all commands in parallel
    # This ensures all nodes get the command even if some are slow to respond
    results_map: dict[str, ShutdownResult] = {}

    with ThreadPoolExecutor(max_workers=len(hostnames)) as executor:
        # Submit all shutdown tasks
        future_to_hostname = {
            executor.submit(shutdown_node, hostname, dns_domain, username, reboot): hostname
            for hostname in hostnames
        }

        # Collect results as they complete
        for future in as_completed(future_to_hostname):
            hostname = future_to_hostname[future]
            try:
                result = future.result()
                results_map[hostname] = result
            except Exception as e:
                results_map[hostname] = ShutdownResult(
                    hostname=hostname,
                    success=False,
                    message=f"Error shutting down {hostname}: {e}",
                )

    # Return results in the same order as input hostnames
    return [results_map[hostname] for hostname in hostnames]
