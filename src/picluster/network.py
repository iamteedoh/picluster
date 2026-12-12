# SPDX-License-Identifier: AGPL-3.0-or-later
"""Network detection utilities."""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path


def is_macos() -> bool:
    """Check if running on macOS."""
    return sys.platform == "darwin"


def is_linux() -> bool:
    """Check if running on Linux."""
    return sys.platform.startswith("linux")


def detect_network_domains() -> list[str]:
    """Detect domain names from the network configuration.

    Checks multiple sources:
    - /etc/resolv.conf (search and domain directives)
    - System hostname FQDN
    - dnsdomainname command

    Returns:
        List of unique detected domain names (may be empty)
    """
    domains: set[str] = set()

    # Method 1: Check /etc/resolv.conf
    resolv_conf = Path("/etc/resolv.conf")
    if resolv_conf.exists():
        try:
            content = resolv_conf.read_text()
            for line in content.splitlines():
                line = line.strip()
                # Handle 'search domain1 domain2 ...'
                if line.startswith("search "):
                    parts = line.split()[1:]
                    for domain in parts:
                        if _is_valid_domain(domain):
                            domains.add(domain)
                # Handle 'domain example.com'
                elif line.startswith("domain "):
                    parts = line.split()
                    if len(parts) >= 2 and _is_valid_domain(parts[1]):
                        domains.add(parts[1])
        except (OSError, PermissionError):
            pass

    # Method 2: Try to get FQDN and extract domain
    try:
        fqdn = socket.getfqdn()
        if "." in fqdn:
            # Extract domain from FQDN (hostname.domain.com -> domain.com)
            parts = fqdn.split(".", 1)
            if len(parts) == 2 and _is_valid_domain(parts[1]):
                domains.add(parts[1])
    except (socket.error, OSError):
        pass

    # Method 3: Try dnsdomainname command
    try:
        result = subprocess.run(
            ["dnsdomainname"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            domain = result.stdout.strip()
            if domain and _is_valid_domain(domain):
                domains.add(domain)
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass

    # Method 4: Try hostname -d (Linux only)
    if is_linux():
        try:
            result = subprocess.run(
                ["hostname", "-d"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                domain = result.stdout.strip()
                if domain and _is_valid_domain(domain):
                    domains.add(domain)
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            pass

    # Method 5: macOS-specific - use scutil --dns
    if is_macos():
        try:
            result = subprocess.run(
                ["scutil", "--dns"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                # Parse scutil output for search domains
                for line in result.stdout.splitlines():
                    line = line.strip()
                    if line.startswith("search domain["):
                        # Format: "search domain[0] : example.com"
                        parts = line.split(":", 1)
                        if len(parts) == 2:
                            domain = parts[1].strip()
                            if _is_valid_domain(domain):
                                domains.add(domain)
                    elif line.startswith("domain"):
                        # Format: "domain : example.com"
                        parts = line.split(":", 1)
                        if len(parts) == 2:
                            domain = parts[1].strip()
                            if _is_valid_domain(domain):
                                domains.add(domain)
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            pass

    # Filter out localhost and local domains
    filtered = [
        d for d in domains
        if d not in ("localhost", "localdomain", "local")
        and not d.endswith(".local")
    ]

    return sorted(filtered)


def _is_valid_domain(domain: str) -> bool:
    """Check if a string looks like a valid domain name.

    Args:
        domain: String to check

    Returns:
        True if it looks like a valid domain
    """
    if not domain or len(domain) > 253:
        return False

    # Must have at least one dot
    if "." not in domain:
        return False

    # Check each label
    labels = domain.split(".")
    for label in labels:
        if not label or len(label) > 63:
            return False
        # Labels must be alphanumeric (with hyphens allowed in middle)
        if not all(c.isalnum() or c == "-" for c in label):
            return False
        if label.startswith("-") or label.endswith("-"):
            return False

    return True
