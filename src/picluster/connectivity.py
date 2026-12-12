# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cluster connectivity testing utilities."""

from __future__ import annotations

import socket
import subprocess
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor, as_completed


@dataclass
class NodeStatus:
    """Connectivity status for a single node."""

    hostname: str
    fqdn: str
    dns_resolved: bool
    ip_address: str | None
    ping_ok: bool
    ping_latency_ms: float | None
    ssh_port_open: bool
    error: str | None = None


def resolve_hostname(fqdn: str) -> tuple[bool, str | None]:
    """Resolve a hostname to an IP address.

    Args:
        fqdn: Fully qualified domain name

    Returns:
        Tuple of (success, ip_address or None)
    """
    try:
        ip = socket.gethostbyname(fqdn)
        return True, ip
    except socket.gaierror:
        return False, None


def ping_host(host: str, timeout: int = 3) -> tuple[bool, float | None]:
    """Ping a host and return status and latency.

    Args:
        host: Hostname or IP to ping
        timeout: Timeout in seconds

    Returns:
        Tuple of (success, latency_ms or None)
    """
    import platform

    try:
        # Build ping command based on platform
        # macOS: -W is in milliseconds, use -t for timeout in seconds
        # Linux: -W is in seconds
        system = platform.system().lower()
        if system == "darwin":
            # macOS: -t timeout (seconds), -W waittime (ms) - we use -t for overall timeout
            cmd = ["ping", "-c", "1", "-t", str(timeout), host]
        else:
            # Linux: -W timeout in seconds
            cmd = ["ping", "-c", "1", "-W", str(timeout), host]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout + 2,
        )

        if result.returncode == 0:
            # Parse latency from ping output
            # Format: "time=X.XX ms" or "time=X ms"
            output = result.stdout
            if "time=" in output:
                try:
                    time_part = output.split("time=")[1].split()[0]
                    latency = float(time_part.replace("ms", ""))
                    return True, latency
                except (IndexError, ValueError):
                    return True, None

            return True, None

        return False, None

    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return False, None


def check_ssh_port(host: str, port: int = 22, timeout: int = 3) -> bool:
    """Check if SSH port is open on a host.

    Args:
        host: Hostname or IP
        port: SSH port (default 22)
        timeout: Connection timeout in seconds

    Returns:
        True if port is open, False otherwise
    """
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        result = sock.connect_ex((host, port))
        sock.close()
        return result == 0
    except (socket.error, OSError):
        return False


def check_node_connectivity(hostname: str, dns_domain: str) -> NodeStatus:
    """Check full connectivity status for a node.

    Args:
        hostname: Node hostname (without domain)
        dns_domain: DNS domain to append

    Returns:
        NodeStatus with all connectivity information
    """
    fqdn = f"{hostname}.{dns_domain}"

    # Try to resolve DNS
    dns_ok, ip_address = resolve_hostname(fqdn)

    # If DNS fails, try hostname alone
    if not dns_ok:
        dns_ok, ip_address = resolve_hostname(hostname)
        if dns_ok:
            fqdn = hostname  # Use short hostname if that's what resolves

    # If still no DNS, we can't test further
    if not dns_ok:
        return NodeStatus(
            hostname=hostname,
            fqdn=f"{hostname}.{dns_domain}",
            dns_resolved=False,
            ip_address=None,
            ping_ok=False,
            ping_latency_ms=None,
            ssh_port_open=False,
            error="DNS resolution failed",
        )

    # Ping the host
    ping_ok, latency = ping_host(ip_address or fqdn)

    # Check SSH port
    ssh_ok = check_ssh_port(ip_address or fqdn)

    return NodeStatus(
        hostname=hostname,
        fqdn=fqdn,
        dns_resolved=True,
        ip_address=ip_address,
        ping_ok=ping_ok,
        ping_latency_ms=latency,
        ssh_port_open=ssh_ok,
    )


def check_cluster_connectivity(
    nodes: list[str],
    dns_domain: str,
    max_workers: int = 5,
) -> list[NodeStatus]:
    """Check connectivity for all nodes in a cluster.

    Runs checks in parallel for faster results.

    Args:
        nodes: List of node hostnames
        dns_domain: DNS domain for the cluster
        max_workers: Maximum parallel checks

    Returns:
        List of NodeStatus for each node
    """
    results: list[NodeStatus] = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_node = {
            executor.submit(check_node_connectivity, node, dns_domain): node
            for node in nodes
        }

        for future in as_completed(future_to_node):
            try:
                status = future.result()
                results.append(status)
            except Exception as e:
                node = future_to_node[future]
                results.append(NodeStatus(
                    hostname=node,
                    fqdn=f"{node}.{dns_domain}",
                    dns_resolved=False,
                    ip_address=None,
                    ping_ok=False,
                    ping_latency_ms=None,
                    ssh_port_open=False,
                    error=str(e),
                ))

    # Sort by hostname for consistent display
    return sorted(results, key=lambda x: x.hostname)
