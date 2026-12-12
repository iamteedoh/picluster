# SPDX-License-Identifier: AGPL-3.0-or-later
"""Main CLI interface for piCluster."""

from __future__ import annotations

import getpass
import sys
from datetime import datetime
from pathlib import Path

import typer
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text

from picluster import __version__
from picluster.config import ClusterConfig, OSType, get_config
from picluster.connectivity import check_cluster_connectivity
from picluster.container import ContainerRuntime, get_available_runtimes, get_install_instructions
from picluster.firmware import install_uefi_firmware, requires_firmware_install
from picluster.ignition import generate_and_save_ignition
from picluster.installer import get_block_devices, is_device_mounted, run_coreos_installer, safely_eject_device, unmount_device
from picluster.network import detect_network_domains
from picluster.power import shutdown_multiple_nodes, shutdown_node
from picluster.report import ProvisioningReport, display_report, save_report
from picluster.ssh_sync import (
    NodeKeyResult,
    SSHKey,
    SyncResult,
    fetch_authorized_keys,
    fetch_authorized_keys_via_relay,
    merge_keys,
    push_authorized_keys,
    push_authorized_keys_via_relay,
)
from picluster.ubuntu import (
    UbuntuVersion,
    check_for_newer_version,
    get_local_ubuntu_versions,
    get_online_ubuntu_versions,
    run_ubuntu_installer,
)

app = typer.Typer(
    name="picluster",
    help="Automate Raspberry Pi 4 cluster node provisioning with Fedora CoreOS or Ubuntu Server",
    add_completion=False,
)

console = Console()


def discover_ssh_keys() -> list[tuple[str, str]]:
    """Discover SSH public keys on the system.

    Returns:
        List of tuples (key_path, key_content)
    """
    ssh_dir = Path.home() / ".ssh"
    keys: list[tuple[str, str]] = []

    if not ssh_dir.exists():
        return keys

    # Look for common public key patterns
    for pattern in ["*.pub", "authorized_keys"]:
        for key_file in ssh_dir.glob(pattern):
            try:
                content = key_file.read_text().strip()
                # Skip empty files
                if not content:
                    continue
                # authorized_keys can have multiple keys
                if key_file.name == "authorized_keys":
                    for line in content.splitlines():
                        line = line.strip()
                        if line and not line.startswith("#"):
                            keys.append((str(key_file), line))
                else:
                    # Single key file - validate it looks like a key
                    if content.startswith(("ssh-", "ecdsa-", "sk-")):
                        keys.append((str(key_file), content))
            except (OSError, PermissionError):
                continue

    return keys


def select_ssh_keys() -> list[str]:
    """Prompt user to select SSH public keys for node access.

    Returns:
        List of SSH public key strings
    """
    console.print()
    console.print("[bold]SSH Public Keys[/bold]")
    console.print("[dim]Select which SSH keys should have access to the cluster nodes.[/dim]")
    console.print()

    discovered_keys = discover_ssh_keys()
    selected_keys: list[str] = []

    if discovered_keys:
        console.print("[green]Found SSH keys on your system:[/green]")
        console.print()

        table = Table(show_header=True, header_style="bold", border_style="cyan")
        table.add_column("#", style="yellow", width=4)
        table.add_column("File", style="cyan")
        table.add_column("Type", style="white")
        table.add_column("Comment", style="dim")

        # Deduplicate keys by content
        seen_keys: set[str] = set()
        unique_keys: list[tuple[str, str]] = []

        for path, key in discovered_keys:
            if key not in seen_keys:
                seen_keys.add(key)
                unique_keys.append((path, key))

        for i, (path, key) in enumerate(unique_keys, 1):
            # Parse key parts: type base64 [comment]
            parts = key.split(None, 2)
            key_type = parts[0] if parts else "unknown"
            comment = parts[2] if len(parts) > 2 else "-"
            # Truncate comment if too long
            if len(comment) > 30:
                comment = comment[:27] + "..."

            table.add_row(str(i), Path(path).name, key_type, comment)

        console.print(table)
        console.print()

        console.print("Options:")
        console.print("  [bold yellow]1-N[/bold yellow] - Select individual keys (comma-separated, e.g., 1,2)")
        console.print("  [bold yellow]a[/bold yellow]   - Select all keys")
        console.print("  [bold yellow]f[/bold yellow]   - Specify a file path")
        console.print("  [bold yellow]p[/bold yellow]   - Paste a key")
        console.print()

        choice = Prompt.ask("Select keys", default="a")

        if choice.lower() == "a":
            # Select all
            selected_keys = [key for _, key in unique_keys]
            console.print(f"[green]Selected all {len(selected_keys)} keys.[/green]")
        elif choice.lower() == "f":
            # File path
            file_path = Prompt.ask("[bold]Enter path to public key file[/bold]")
            try:
                key_content = Path(file_path).expanduser().read_text().strip()
                if key_content.startswith(("ssh-", "ecdsa-", "sk-")):
                    selected_keys.append(key_content)
                    console.print("[green]Key added successfully.[/green]")
                else:
                    console.print("[red]File doesn't appear to contain a valid SSH public key.[/red]")
            except (OSError, FileNotFoundError) as e:
                console.print(f"[red]Error reading file: {e}[/red]")
        elif choice.lower() == "p":
            # Paste key
            console.print("[dim]Paste your SSH public key (starts with ssh-rsa, ssh-ed25519, etc.):[/dim]")
            pasted_key = Prompt.ask("Key")
            if pasted_key.startswith(("ssh-", "ecdsa-", "sk-")):
                selected_keys.append(pasted_key.strip())
                console.print("[green]Key added successfully.[/green]")
            else:
                console.print("[red]Doesn't appear to be a valid SSH public key.[/red]")
        else:
            # Parse comma-separated indices
            try:
                indices = [int(x.strip()) for x in choice.split(",")]
                for idx in indices:
                    if 1 <= idx <= len(unique_keys):
                        selected_keys.append(unique_keys[idx - 1][1])
                console.print(f"[green]Selected {len(selected_keys)} key(s).[/green]")
            except ValueError:
                console.print("[yellow]Invalid selection. Please try again.[/yellow]")
    else:
        console.print("[yellow]No SSH keys found in ~/.ssh/[/yellow]")
        console.print()
        console.print("Options:")
        console.print("  [bold yellow]f[/bold yellow] - Specify a file path")
        console.print("  [bold yellow]p[/bold yellow] - Paste a key")
        console.print()

        choice = Prompt.ask("Select option", choices=["f", "p"])

        if choice == "f":
            file_path = Prompt.ask("[bold]Enter path to public key file[/bold]")
            try:
                key_content = Path(file_path).expanduser().read_text().strip()
                if key_content.startswith(("ssh-", "ecdsa-", "sk-")):
                    selected_keys.append(key_content)
                    console.print("[green]Key added successfully.[/green]")
                else:
                    console.print("[red]File doesn't appear to contain a valid SSH public key.[/red]")
            except (OSError, FileNotFoundError) as e:
                console.print(f"[red]Error reading file: {e}[/red]")
        else:
            console.print("[dim]Paste your SSH public key (starts with ssh-rsa, ssh-ed25519, etc.):[/dim]")
            pasted_key = Prompt.ask("Key")
            if pasted_key.startswith(("ssh-", "ecdsa-", "sk-")):
                selected_keys.append(pasted_key.strip())
                console.print("[green]Key added successfully.[/green]")
            else:
                console.print("[red]Doesn't appear to be a valid SSH public key.[/red]")

    # Allow adding more keys
    while selected_keys:
        console.print()
        if not Confirm.ask("Add another key?", default=False):
            break

        console.print("Options:")
        console.print("  [bold yellow]f[/bold yellow] - Specify a file path")
        console.print("  [bold yellow]p[/bold yellow] - Paste a key")

        add_choice = Prompt.ask("Select option", choices=["f", "p"])

        if add_choice == "f":
            file_path = Prompt.ask("[bold]Enter path to public key file[/bold]")
            try:
                key_content = Path(file_path).expanduser().read_text().strip()
                if key_content.startswith(("ssh-", "ecdsa-", "sk-")):
                    selected_keys.append(key_content)
                    console.print("[green]Key added successfully.[/green]")
                else:
                    console.print("[red]File doesn't appear to contain a valid SSH public key.[/red]")
            except (OSError, FileNotFoundError) as e:
                console.print(f"[red]Error reading file: {e}[/red]")
        else:
            console.print("[dim]Paste your SSH public key:[/dim]")
            pasted_key = Prompt.ask("Key")
            if pasted_key.startswith(("ssh-", "ecdsa-", "sk-")):
                selected_keys.append(pasted_key.strip())
                console.print("[green]Key added successfully.[/green]")
            else:
                console.print("[red]Doesn't appear to be a valid SSH public key.[/red]")

    if not selected_keys:
        console.print("[bold red]Warning:[/bold red] No SSH keys selected. You won't be able to SSH into the nodes!")
        if Confirm.ask("Continue anyway?", default=False):
            return []
        else:
            # Recursively try again
            return select_ssh_keys()

    return selected_keys


def select_username() -> str:
    """Prompt user to enter a username for the cluster nodes.

    Returns:
        Username string
    """
    console.print()
    console.print("[bold]Node Username[/bold]")
    console.print("[dim]This user will be created on all nodes with sudo access.[/dim]")
    console.print()

    # Suggest current user as default
    import os
    current_user = os.getenv("USER", "")

    username = Prompt.ask("[bold]Username[/bold]", default=current_user)

    # Basic validation
    if not username:
        console.print("[red]Username cannot be empty.[/red]")
        return select_username()

    if not username[0].isalpha():
        console.print("[red]Username must start with a letter.[/red]")
        return select_username()

    if not all(c.isalnum() or c in "-_" for c in username):
        console.print("[red]Username can only contain letters, numbers, hyphens, and underscores.[/red]")
        return select_username()

    return username


def show_banner() -> None:
    """Display the application banner."""
    # Box width: 76 total (74 inside + 2 border chars)
    banner = Text()
    banner.append("╔══════════════════════════════════════════════════════════════════════════╗\n", style="cyan")
    banner.append("║                                                                          ║\n", style="cyan")
    banner.append("║   ", style="cyan")
    banner.append("██████╗ ██╗ ██████╗██╗     ██╗   ██╗███████╗████████╗███████╗██████╗ ", style="bold magenta")
    banner.append("  ║\n", style="cyan")
    banner.append("║   ", style="cyan")
    banner.append("██╔══██╗██║██╔════╝██║     ██║   ██║██╔════╝╚══██╔══╝██╔════╝██╔══██╗", style="bold magenta")
    banner.append("  ║\n", style="cyan")
    banner.append("║   ", style="cyan")
    banner.append("██████╔╝██║██║     ██║     ██║   ██║███████╗   ██║   █████╗  ██████╔╝", style="bold magenta")
    banner.append("  ║\n", style="cyan")
    banner.append("║   ", style="cyan")
    banner.append("██╔═══╝ ██║██║     ██║     ██║   ██║╚════██║   ██║   ██╔══╝  ██╔══██╗", style="bold magenta")
    banner.append("  ║\n", style="cyan")
    banner.append("║   ", style="cyan")
    banner.append("██║     ██║╚██████╗███████╗╚██████╔╝███████║   ██║   ███████╗██║  ██║", style="bold magenta")
    banner.append("  ║\n", style="cyan")
    banner.append("║   ", style="cyan")
    banner.append("╚═╝     ╚═╝ ╚═════╝╚══════╝ ╚═════╝ ╚══════╝   ╚═╝   ╚══════╝╚═╝  ╚═╝", style="bold magenta")
    banner.append("  ║\n", style="cyan")
    banner.append("║                                                                          ║\n", style="cyan")
    banner.append("║                 ", style="cyan")
    banner.append("Raspberry Pi 4 Cluster Provisioning Tool", style="bold white")
    banner.append("                 ║\n", style="cyan")
    version_str = f"Version {__version__}"
    version_padding = 74 - 17 - len(version_str)  # 17 = left padding spaces
    banner.append("║                 ", style="cyan")
    banner.append(version_str, style="dim")
    banner.append(" " * version_padding, style="cyan")
    banner.append("║\n", style="cyan")
    banner.append("╚══════════════════════════════════════════════════════════════════════════╝", style="cyan")

    console.print(banner)
    console.print()


def show_main_menu() -> str:
    """Display the main menu and get user selection.

    Returns:
        Selected menu option
    """
    menu_options = [
        ("1", "Provision New Node", "Set up a new Raspberry Pi node with CoreOS or Ubuntu"),
        ("2", "Rebuild Node", "Reinstall OS on existing node (switch CoreOS/Ubuntu)"),
        ("3", "Manage Clusters", "View, create, or modify cluster configurations"),
        ("4", "List Nodes", "Show all provisioned nodes across clusters"),
        ("5", "Test Connectivity", "Check if cluster nodes are reachable on the network"),
        ("6", "Power Management", "Shutdown or reboot nodes for maintenance"),
        ("7", "Exit", "Exit the application"),
    ]

    table = Table(
        title="[bold cyan]Main Menu[/bold cyan]",
        show_header=True,
        header_style="bold",
        border_style="cyan",
        padding=(0, 2),
    )
    table.add_column("Option", style="bold yellow", width=6)
    table.add_column("Action", style="bold white", width=24)
    table.add_column("Description", style="dim")

    for option, action, description in menu_options:
        table.add_row(option, action, description)

    console.print(table)
    console.print()

    choice = Prompt.ask(
        "[bold cyan]Select an option[/bold cyan]",
        choices=["1", "2", "3", "4", "5", "6", "7"],
        default="1",
    )

    return choice


def select_or_create_cluster() -> ClusterConfig | None:
    """Prompt user to select an existing cluster or create a new one.

    Returns:
        Selected or created ClusterConfig, or None if cancelled
    """
    config = get_config()
    clusters = config.list_clusters()

    console.print()
    console.print("[bold cyan]Cluster Selection[/bold cyan]")
    console.print()

    if clusters:
        # Show existing clusters
        table = Table(
            show_header=True,
            header_style="bold",
            border_style="cyan",
        )
        table.add_column("#", style="yellow", width=4)
        table.add_column("Cluster Name", style="bold white")
        table.add_column("Prefix", style="cyan")
        table.add_column("Nodes", style="green")
        table.add_column("Domain", style="dim")

        for i, cluster in enumerate(clusters, 1):
            table.add_row(
                str(i),
                cluster.name,
                cluster.hostname_prefix,
                str(len(cluster.nodes)),
                cluster.dns_domain,
            )

        table.add_row(
            str(len(clusters) + 1),
            "[bold green]Create New Cluster[/bold green]",
            "",
            "",
            "",
        )
        table.add_row("c", "[dim]Cancel[/dim]", "", "", "")

        console.print(table)
        console.print()

        choices = ["c"] + [str(i) for i in range(1, len(clusters) + 2)]
        choice = Prompt.ask(
            "[bold cyan]Select a cluster[/bold cyan]",
            choices=choices,
            default="1",
        )

        if choice.lower() == "c":
            return None

        choice_num = int(choice)
        if choice_num <= len(clusters):
            return clusters[choice_num - 1]
    else:
        console.print("[dim]No existing clusters found.[/dim]")
        console.print()
        if not Confirm.ask("Create a new cluster?", default=True):
            return None

    # Create new cluster
    return create_new_cluster()


def select_domain() -> str:
    """Prompt user to select or enter a DNS domain.

    Detects domains from network configuration and offers them as options.

    Returns:
        Selected or entered domain name
    """
    console.print()
    console.print("[bold]DNS Domain[/bold]")
    console.print("[dim]Detecting domains from network...[/dim]")

    detected_domains = detect_network_domains()

    if detected_domains:
        console.print()
        console.print("[green]Detected domains from your network:[/green]")

        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("#", style="yellow", width=4)
        table.add_column("Domain", style="cyan")

        for i, domain in enumerate(detected_domains, 1):
            table.add_row(str(i), domain)

        table.add_row("c", "[dim]Enter custom domain[/dim]")

        console.print(table)
        console.print()

        choices = [str(i) for i in range(1, len(detected_domains) + 1)] + ["c"]
        choice = Prompt.ask(
            "Select domain",
            choices=choices,
            default="1",
        )

        if choice == "c":
            return Prompt.ask("[bold]Enter custom domain[/bold]")
        else:
            return detected_domains[int(choice) - 1]
    else:
        console.print("[yellow]No domains detected from network.[/yellow]")
        return Prompt.ask("[bold]Enter DNS domain[/bold]", default="local")


def select_os() -> OSType:
    """Prompt user to select an operating system.

    Returns:
        Selected OSType
    """
    console.print()
    console.print("[bold]Select Operating System:[/bold]")
    console.print()

    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("#", style="yellow", width=4)
    table.add_column("OS", style="bold white")
    table.add_column("Description", style="dim")

    table.add_row("1", "Fedora CoreOS", "Container-optimized, immutable OS")
    table.add_row("2", "Ubuntu Server 24.04 LTS", "General purpose, I2C/OLED support")

    console.print(table)
    console.print()

    choice = Prompt.ask("Select OS", choices=["1", "2"], default="2")

    if choice == "1":
        return OSType.COREOS
    else:
        return OSType.UBUNTU


def select_ubuntu_version() -> UbuntuVersion | None:
    """Check for Ubuntu versions and let user select one.

    Checks online for newer versions and shows local cached versions.

    Returns:
        Selected UbuntuVersion, or None to cancel
    """
    console.print()
    console.print("[bold cyan]Ubuntu Version Selection[/bold cyan]")
    console.print()

    # Check for versions with a spinner
    with console.status("[dim]Checking for available Ubuntu versions...[/dim]", spinner="dots"):
        newer_available, newest_online, local_versions = check_for_newer_version()
        online_versions = get_online_ubuntu_versions()

    # Build list of all available options
    options: list[tuple[str, UbuntuVersion, str]] = []

    # If there's a newer version online, highlight it
    if newer_available and newest_online:
        console.print(f"[bold green]New version available:[/bold green] Ubuntu Server {newest_online.version}")
        console.print()

    # Show online versions first (newest)
    if online_versions:
        console.print("[bold]Available online:[/bold]")
        table = Table(show_header=True, header_style="bold", border_style="cyan")
        table.add_column("#", style="yellow", width=4)
        table.add_column("Version", style="bold white")
        table.add_column("Status", style="dim")

        for i, ver in enumerate(online_versions[:3], 1):  # Show top 3 online versions
            # Check if we have it locally
            is_cached = any(lv.version == ver.version for lv in local_versions)
            status = "[green]cached[/green]" if is_cached else "[cyan]download required[/cyan]"

            if newer_available and ver.version == newest_online.version:
                table.add_row(str(i), f"[bold green]{ver.version}[/bold green] [yellow](NEW)[/yellow]", status)
            else:
                table.add_row(str(i), ver.version, status)

            options.append((str(i), ver, "online"))

        console.print(table)
        console.print()

    # Show local cached versions
    if local_versions:
        console.print("[bold]Locally cached:[/bold]")
        local_table = Table(show_header=True, header_style="bold", border_style="dim")
        local_table.add_column("#", style="yellow", width=4)
        local_table.add_column("Version", style="white")
        local_table.add_column("Size", style="dim")

        start_idx = len(options) + 1
        local_only_count = 0
        for i, ver in enumerate(local_versions, start_idx):
            # Skip if already shown in online list
            if any(opt[1].version == ver.version for opt in options):
                continue

            size_gb = ver.file_size / (1024 * 1024 * 1024) if ver.file_size else 0
            local_table.add_row(str(i), ver.version, f"{size_gb:.1f} GB")
            options.append((str(i), ver, "local"))
            local_only_count += 1

        # Only show local table if there are local-only versions
        if local_only_count > 0:
            console.print(local_table)
            console.print()

    if not options:
        console.print("[yellow]No Ubuntu versions available online or locally.[/yellow]")
        console.print("[dim]Check your network connection and try again.[/dim]")
        return None

    # Add cancel option
    console.print("  [bold yellow]c[/bold yellow] - Cancel")
    console.print()

    valid_choices = [opt[0] for opt in options] + ["c"]
    choice = Prompt.ask("Select version", choices=valid_choices, default="1")

    if choice == "c":
        return None

    # Find selected version
    for opt_num, version, source in options:
        if opt_num == choice:
            # If it's online and we have it cached, use the local version
            if source == "online":
                for local_ver in local_versions:
                    if local_ver.version == version.version:
                        console.print(f"[green]Using cached version {version.version}[/green]")
                        return local_ver
                console.print(f"[cyan]Will download version {version.version}[/cyan]")
            return version

    return None


def create_new_cluster() -> ClusterConfig | None:
    """Prompt user to create a new cluster.

    Returns:
        New ClusterConfig, or None if cancelled
    """
    console.print()
    console.print("[bold cyan]Create New Cluster[/bold cyan]")
    console.print()

    name = Prompt.ask("[bold]Cluster name[/bold]", default="pi-cluster")
    if not name:
        return None

    prefix = Prompt.ask(
        "[bold]Hostname prefix[/bold]",
        default=f"{name.replace(' ', '-').lower()}-node",
    )

    domain = select_domain()

    # Prompt for username
    username = select_username()

    # Prompt for SSH keys
    ssh_keys = select_ssh_keys()

    unifi_group = Prompt.ask(
        "[bold]Unifi group[/bold] (optional)",
        default="",
    )

    cluster = ClusterConfig(
        name=name,
        hostname_prefix=prefix,
        dns_domain=domain,
        unifi_group=unifi_group,
        username=username,
        ssh_keys=ssh_keys,
    )

    config = get_config()
    config.add_cluster(cluster)

    console.print()
    console.print(f"[bold green]Cluster '{name}' created successfully![/bold green]")

    return cluster


def select_device(sudo_password: str) -> str | None:
    """Prompt user to select a target device.

    Args:
        sudo_password: Password for sudo operations

    Returns:
        Selected device path, or None if cancelled
    """
    console.print()
    console.print("[bold cyan]Device Selection[/bold cyan]")
    console.print()

    with console.status("[dim]Scanning for block devices...[/dim]", spinner="dots"):
        devices = get_block_devices()

    if not devices:
        console.print("[bold red]No block devices found![/bold red]")
        return None

    # Filter out system disks from selectable options, but show them for awareness
    selectable_devices = []
    system_devices = []

    for device in devices:
        if device["is_system_disk"]:
            system_devices.append(device)
        else:
            selectable_devices.append(device)

    # Show system disks (non-selectable) for awareness
    if system_devices:
        console.print()
        sys_table = Table(
            title="[bold red]⛔ System Disks (Protected)[/bold red]",
            show_header=True,
            header_style="bold red",
            border_style="red",
            padding=(0, 1),
        )
        sys_table.add_column("Device", style="dim")
        sys_table.add_column("Size", style="dim", justify="right")
        sys_table.add_column("Model", style="dim")
        sys_table.add_column("System Mounts", style="red")

        for device in system_devices:
            sys_table.add_row(
                device["name"],
                device["size"],
                device["model"],
                ", ".join(device["system_mounts"]),
            )
        console.print(sys_table)

    if not selectable_devices:
        console.print()
        console.print("[bold red]No selectable devices found![/bold red]")
        console.print("[dim]All detected disks contain system partitions.[/dim]")
        return None

    # Display available devices in a beautiful table
    console.print()
    dev_table = Table(
        title="[bold green]✓ Available Devices[/bold green]",
        show_header=True,
        header_style="bold cyan",
        border_style="cyan",
        padding=(0, 1),
    )
    dev_table.add_column("#", style="bold yellow", width=3, justify="right")
    dev_table.add_column("Device", style="bold white", width=12)
    dev_table.add_column("Size", style="cyan", width=10, justify="right")
    dev_table.add_column("Model", style="white", min_width=20)
    dev_table.add_column("Type", width=8, justify="center")
    dev_table.add_column("Status", width=10, justify="center")

    for i, device in enumerate(selectable_devices, 1):
        mounted = is_device_mounted(device["name"])
        transport = device["transport"].upper()

        # Color the transport type
        if transport == "USB":
            transport_styled = "[bold green]USB[/bold green]"
        elif transport == "SATA":
            transport_styled = "[bold blue]SATA[/bold blue]"
        elif transport == "NVME":
            transport_styled = "[bold magenta]NVMe[/bold magenta]"
        else:
            transport_styled = f"[dim]{transport}[/dim]"

        # Color the status
        if mounted:
            status_styled = "[yellow]Mounted[/yellow]"
        else:
            status_styled = "[green]Ready[/green]"

        dev_table.add_row(
            str(i),
            device["name"],
            device["size"],
            device["model"],
            transport_styled,
            status_styled,
        )

    # Add cancel option as last row
    dev_table.add_row("c", "[dim]Cancel[/dim]", "", "", "", "")

    console.print(dev_table)

    console.print()
    console.print(Panel(
        "[bold red]⚠ WARNING[/bold red]: All data on the selected device will be [bold]permanently erased[/bold]!",
        border_style="red",
        padding=(0, 2),
    ))
    console.print()

    # Build valid choices
    valid_choices = ["c"] + [str(i) for i in range(1, len(selectable_devices) + 1)]

    choice = Prompt.ask(
        "[bold cyan]Select device[/bold cyan]",
        choices=valid_choices,
        default="1" if selectable_devices else "c",
    )

    if choice.lower() == "c":
        return None

    selected_device = selectable_devices[int(choice) - 1]

    # Check if mounted and offer to unmount
    if is_device_mounted(selected_device["name"]):
        if Confirm.ask(
            f"[yellow]{selected_device['name']} is mounted. Unmount it?[/yellow]",
            default=True,
        ):
            console.print("[dim]Unmounting device...[/dim]")
            if not unmount_device(selected_device["name"], sudo_password):
                console.print("[bold red]Failed to unmount device![/bold red]")
                return None
            console.print("[green]Device unmounted successfully.[/green]")
        else:
            return None

    # Final confirmation with device details
    console.print()
    confirm_table = Table(show_header=False, box=None, padding=(0, 2))
    confirm_table.add_column("Field", style="cyan")
    confirm_table.add_column("Value", style="bold white")
    confirm_table.add_row("Device", selected_device["name"])
    confirm_table.add_row("Size", selected_device["size"])
    confirm_table.add_row("Model", selected_device["model"])

    console.print(Panel(
        confirm_table,
        title="[bold red]⚠ Confirm Destructive Operation[/bold red]",
        border_style="red",
    ))
    console.print()

    if not Confirm.ask(
        "[bold red]ALL DATA WILL BE PERMANENTLY LOST. Proceed?[/bold red]",
        default=False,
    ):
        return None

    return selected_device["name"]


def select_container_runtime() -> str | None:
    """Check for available container runtimes and let user select one.

    Returns:
        Selected runtime name ("docker" or "podman"), or None if none available
    """
    console.print("[bold cyan]Container Runtime Check[/bold cyan]")
    console.print()

    runtimes = get_available_runtimes()

    # Build status table
    table = Table(
        show_header=True,
        header_style="bold",
        border_style="cyan",
    )
    table.add_column("Runtime", style="bold white")
    table.add_column("Installed")
    table.add_column("Running")
    table.add_column("Version", style="dim")

    available_runtimes = []

    for status in runtimes:
        installed = "[green]Yes[/green]" if status.installed else "[red]No[/red]"
        running = "[green]Yes[/green]" if status.running else "[red]No[/red]"
        version = status.version or "-"

        table.add_row(
            status.runtime.value.capitalize(),
            installed,
            running,
            version,
        )

        if status.running:
            available_runtimes.append(status)

    console.print(table)
    console.print()

    if not available_runtimes:
        console.print("[bold red]No container runtime available![/bold red]")
        console.print()

        # Show installation instructions
        for status in runtimes:
            if not status.installed:
                console.print(f"[yellow]{status.runtime.value.capitalize()} is not installed.[/yellow]")
                console.print(get_install_instructions(status.runtime))
                console.print()
            elif not status.running:
                console.print(f"[yellow]{status.runtime.value.capitalize()} is installed but not running.[/yellow]")
                if status.error:
                    console.print(f"[dim]{status.error}[/dim]")
                console.print()

        return None

    # If only one runtime is available, use it
    if len(available_runtimes) == 1:
        selected = available_runtimes[0].runtime.value
        console.print(f"[green]Using {selected}.[/green]")
        return selected

    # Let user choose
    console.print("Multiple runtimes available. Select one:")
    choices = [str(i) for i in range(1, len(available_runtimes) + 1)]

    for i, status in enumerate(available_runtimes, 1):
        console.print(f"  [bold yellow]{i}[/bold yellow] - {status.runtime.value.capitalize()}")

    console.print()
    choice = Prompt.ask(
        "[bold cyan]Select runtime[/bold cyan]",
        choices=choices,
        default="1",
    )

    selected = available_runtimes[int(choice) - 1].runtime.value
    console.print(f"[green]Using {selected}.[/green]")
    return selected


def provision_node() -> None:
    """Run the interactive node provisioning workflow."""
    console.print()
    console.print(Panel(
        "[bold]Node Provisioning Wizard[/bold]\n\n"
        "This wizard will guide you through provisioning a new Raspberry Pi 4 node.\n"
        "You can choose between Fedora CoreOS or Ubuntu Server. Make sure you have:\n\n"
        "  • The SSD/SD card connected via USB\n"
        "  • Docker or Podman installed (for CoreOS)\n"
        "  • Network connectivity for downloads",
        title="[cyan]Welcome[/cyan]",
        border_style="cyan",
    ))
    console.print()

    # Step 1: Get sudo password
    console.print("[bold cyan]Step 1: Authentication[/bold cyan]")
    sudo_password = getpass.getpass("Enter sudo password: ")

    # Verify sudo password
    import subprocess
    proc = subprocess.run(
        ["sudo", "-S", "-v"],
        input=f"{sudo_password}\n",
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        console.print("[bold red]Invalid sudo password![/bold red]")
        return

    console.print("[green]Authentication successful.[/green]")
    console.print()

    # Step 2: Select or create cluster
    console.print("[bold cyan]Step 2: Cluster Selection[/bold cyan]")
    cluster = select_or_create_cluster()
    if cluster is None:
        console.print("[yellow]Provisioning cancelled.[/yellow]")
        return

    # Validate cluster has required settings (dns_domain, username, ssh_keys)
    config = get_config()
    if not cluster.dns_domain:
        console.print()
        console.print("[yellow]This cluster doesn't have a DNS domain configured.[/yellow]")
        cluster.dns_domain = select_domain()
        config.save()

    if not cluster.username:
        console.print()
        console.print("[yellow]This cluster doesn't have a username configured.[/yellow]")
        cluster.username = select_username()
        config.save()
    else:
        # Show current username and offer to change it
        console.print()
        console.print(f"Username: [cyan]{cluster.username}[/cyan]")
        if Confirm.ask("Change username for this session?", default=False):
            cluster.username = select_username()
            if Confirm.ask("Save as default for this cluster?", default=False):
                config.save()

    if not cluster.ssh_keys:
        console.print()
        console.print("[yellow]This cluster doesn't have SSH keys configured.[/yellow]")
        cluster.ssh_keys = select_ssh_keys()
        config.save()
    else:
        # Show current SSH keys and offer to change them
        console.print()
        console.print(f"SSH Keys: [cyan]{len(cluster.ssh_keys)} key(s) configured[/cyan]")
        # Show key details
        for key in cluster.ssh_keys:
            parts = key.split(None, 2)
            key_type = parts[0] if parts else "unknown"
            comment = parts[2] if len(parts) > 2 else "[no comment]"
            if len(comment) > 40:
                comment = comment[:37] + "..."
            console.print(f"  [dim]• {key_type}: {comment}[/dim]")
        if Confirm.ask("Add SSH keys for this session?", default=False):
            new_keys = select_ssh_keys()
            # Merge new keys with existing, deduplicating by key content
            existing_set = set(cluster.ssh_keys)
            added_count = 0
            for key in new_keys:
                if key not in existing_set:
                    cluster.ssh_keys.append(key)
                    existing_set.add(key)
                    added_count += 1
            if added_count > 0:
                console.print(f"[green]Added {added_count} new key(s). Total: {len(cluster.ssh_keys)} key(s)[/green]")
                if Confirm.ask("Save as default for this cluster?", default=False):
                    config.save()
            else:
                console.print("[dim]No new keys added (all already present).[/dim]")

    # Step 3: Confirm hostname
    console.print()
    console.print("[bold cyan]Step 3: Hostname Assignment[/bold cyan]")
    next_hostname = cluster.get_next_hostname()
    is_reprovision = False
    node_hostnames = cluster.get_node_hostnames()

    if node_hostnames:
        console.print()
        console.print("Options:")
        console.print(f"  [bold yellow]n[/bold yellow] - New node (next: [green]{next_hostname}[/green])")
        console.print("  [bold yellow]r[/bold yellow] - Re-provision existing node")
        console.print()

        provision_type = Prompt.ask("Select option", choices=["n", "r"], default="n")

        if provision_type == "r":
            # Re-provision existing node
            is_reprovision = True
            console.print()
            console.print("[bold]Select node to re-provision:[/bold]")

            nodes_table = Table(show_header=True, header_style="bold", border_style="cyan")
            nodes_table.add_column("#", style="yellow", width=4)
            nodes_table.add_column("Hostname", style="cyan")
            nodes_table.add_column("OS", style="magenta")
            nodes_table.add_column("FQDN", style="dim")

            # Build a mapping of node number -> hostname
            sorted_nodes = sorted(node_hostnames)
            node_number_map: dict[str, str] = {}

            for node in sorted_nodes:
                os_type = cluster.get_node_os(node)
                # Extract the number suffix (e.g., "pi-node-00" -> "0")
                parts = node.rsplit("-", 1)
                if len(parts) == 2 and parts[1].isdigit():
                    node_num = str(int(parts[1]))
                    node_number_map[node_num] = node
                    nodes_table.add_row(node_num, node, os_type.display_name(), f"{node}.{cluster.dns_domain}")
                else:
                    idx = str(sorted_nodes.index(node))
                    node_number_map[idx] = node
                    nodes_table.add_row(idx, node, os_type.display_name(), f"{node}.{cluster.dns_domain}")

            nodes_table.add_row("c", "[dim]Cancel[/dim]", "", "")
            console.print(nodes_table)
            console.print()

            node_choices = ["c"] + list(node_number_map.keys())
            node_choice = Prompt.ask("Select node", choices=node_choices)

            if node_choice == "c":
                console.print("[yellow]Provisioning cancelled.[/yellow]")
                return

            hostname = node_number_map[node_choice]
            console.print()
            console.print(f"[yellow]Re-provisioning:[/yellow] [bold]{hostname}[/bold]")
            console.print("[dim]This will overwrite the existing node's disk.[/dim]")
        else:
            # New node
            console.print()
            console.print("[dim]Existing nodes:[/dim]")
            for node in sorted(node_hostnames):
                os_type = cluster.get_node_os(node)
                console.print(f"  [dim]• {node} ({os_type.display_name()})[/dim]")
            console.print()

            hostname = Prompt.ask(
                "Hostname for this node",
                default=next_hostname,
            )
    else:
        console.print(f"Next available hostname: [bold green]{next_hostname}[/bold green]")
        console.print()
        hostname = Prompt.ask(
            "Hostname for this node",
            default=next_hostname,
        )

    # Step 4: Select operating system
    console.print()
    console.print("[bold cyan]Step 4: Operating System[/bold cyan]")
    selected_os = select_os()
    console.print(f"[green]Selected: {selected_os.display_name()}[/green]")

    # Step 5: Select version (for Ubuntu) or container runtime (for CoreOS)
    container_runtime = None
    ubuntu_version: UbuntuVersion | None = None
    step_num = 5

    if selected_os == OSType.COREOS:
        console.print()
        console.print(f"[bold cyan]Step {step_num}: Container Runtime[/bold cyan]")
        container_runtime = select_container_runtime()
        if container_runtime is None:
            console.print("[yellow]Provisioning cancelled - no container runtime available.[/yellow]")
            return
        step_num += 1
    else:
        # Ubuntu - select version
        console.print()
        console.print(f"[bold cyan]Step {step_num}: Ubuntu Version[/bold cyan]")
        ubuntu_version = select_ubuntu_version()
        if ubuntu_version is None:
            console.print("[yellow]Provisioning cancelled.[/yellow]")
            return
        step_num += 1

    # Next step: Select target device
    console.print()
    console.print(f"[bold cyan]Step {step_num}: Device Selection[/bold cyan]")
    device = select_device(sudo_password)
    if device is None:
        console.print("[yellow]Provisioning cancelled.[/yellow]")
        return

    # Step 7: Confirmation
    console.print()
    step_num += 1
    console.print(f"[bold cyan]Step {step_num}: Confirmation[/bold cyan]")

    summary_table = Table(show_header=False, box=None, padding=(0, 2))
    summary_table.add_column("Field", style="cyan")
    summary_table.add_column("Value", style="bold white")

    operation = "[yellow]Re-provision[/yellow]" if is_reprovision else "[green]New Node[/green]"
    summary_table.add_row("Operation", operation)
    summary_table.add_row("Cluster", cluster.name)
    summary_table.add_row("Hostname", hostname)
    summary_table.add_row("FQDN", f"{hostname}.{cluster.dns_domain}")
    summary_table.add_row("Username", cluster.username)
    summary_table.add_row("SSH Keys", f"{len(cluster.ssh_keys)} key(s)")
    summary_table.add_row("Operating System", selected_os.display_name())
    if ubuntu_version:
        summary_table.add_row("Ubuntu Version", ubuntu_version.version)
    summary_table.add_row("Target Device", device)
    if container_runtime:
        summary_table.add_row("Container Runtime", container_runtime.capitalize())

    console.print(Panel(summary_table, title="[bold]Provisioning Summary[/bold]", border_style="cyan"))
    console.print()

    if not Confirm.ask("[bold]Proceed with provisioning?[/bold]", default=True):
        console.print("[yellow]Provisioning cancelled.[/yellow]")
        return

    # Step 8: Execute provisioning
    console.print()
    step_num += 1
    console.print(f"[bold cyan]Step {step_num}: Provisioning[/bold cyan]")
    console.print()

    config = get_config()
    config_path = None
    install_success = False
    install_message = ""
    firmware_success = True  # Default to True for Ubuntu (no firmware needed)
    firmware_message = "Firmware included in image"

    if selected_os == OSType.COREOS:
        # CoreOS installation
        ignition_dir = config.data_dir / "ignition"
        ignition_dir.mkdir(parents=True, exist_ok=True)

        console.print("[dim]Generating Ignition configuration...[/dim]")
        config_path = generate_and_save_ignition(
            hostname, ignition_dir, username=cluster.username, ssh_keys=cluster.ssh_keys
        )
        console.print(f"[green]Ignition config saved to: {config_path}[/green]")

        # Run CoreOS installer
        console.print()
        console.print(f"[dim]Installing Fedora CoreOS via {container_runtime} (this may take a few minutes)...[/dim]")
        install_result = run_coreos_installer(device, config_path, sudo_password, ignition_dir, container_runtime)
        install_success = install_result.success
        install_message = install_result.message

        if install_success:
            console.print(f"[green]{install_message}[/green]")
        else:
            console.print(f"[red]{install_message}[/red]")

        # Install UEFI firmware (only for CoreOS)
        if requires_firmware_install(selected_os):
            console.print()
            console.print("[dim]Installing UEFI firmware...[/dim]")
            firmware_result = install_uefi_firmware(device, sudo_password)
            firmware_success = firmware_result.success
            firmware_message = firmware_result.message

            if firmware_success:
                console.print(f"[green]{firmware_message}[/green]")
            else:
                console.print(f"[red]{firmware_message}[/red]")

    else:
        # Ubuntu installation
        def progress_callback(msg: str) -> None:
            console.print(f"[dim]{msg}[/dim]")

        version_str = f" {ubuntu_version.version}" if ubuntu_version else ""
        console.print(f"[dim]Installing Ubuntu Server{version_str} (this may take several minutes)...[/dim]")
        install_result = run_ubuntu_installer(
            device, hostname, sudo_password, progress_callback, console, ubuntu_version,
            username=cluster.username, ssh_keys=cluster.ssh_keys
        )
        install_success = install_result.success
        install_message = install_result.message
        config_path = config.data_dir / "cloudinit" / f"user-data-{hostname}"

        if install_success:
            console.print(f"[green]{install_message}[/green]")
        else:
            console.print(f"[red]{install_message}[/red]")

    # Update cluster with new node (only if successful and not a re-provision)
    overall_success = install_success and firmware_success
    if overall_success and not is_reprovision:
        cluster.add_node(hostname, selected_os)
        config.save()
    elif overall_success and is_reprovision:
        # Update OS type for re-provisioned node
        cluster.update_node_os(hostname, selected_os)
        config.save()

    # Generate and display report
    report = ProvisioningReport(
        hostname=hostname,
        cluster_name=cluster.name,
        device=device,
        ignition_path=config_path,
        coreos_installed=install_success,
        coreos_message=install_message,
        firmware_installed=firmware_success,
        firmware_message=firmware_message,
        dns_domain=cluster.dns_domain,
        timestamp=datetime.now(),
        username=cluster.username,
    )

    # Save report
    reports_dir = config.data_dir / "reports"
    report_path = save_report(report, reports_dir)

    # Display report
    display_report(report, console)
    console.print()
    console.print(f"[dim]Report saved to: {report_path}[/dim]")

    # Offer to safely eject the device
    if report.success:
        console.print()
        if Confirm.ask(
            f"[bold cyan]Safely eject {device}?[/bold cyan]",
            default=True,
        ):
            console.print("[dim]Ejecting device...[/dim]")
            eject_result = safely_eject_device(device, sudo_password)
            if eject_result.success:
                console.print(f"[bold green]{eject_result.message}[/bold green]")
            else:
                console.print(f"[yellow]{eject_result.message}[/yellow]")


def view_cluster_details(cluster: ClusterConfig) -> None:
    """Display detailed information about a cluster."""
    console.print()
    console.print(Panel(
        f"[bold]{cluster.name}[/bold]",
        title="[cyan]Cluster Details[/cyan]",
        border_style="cyan",
    ))

    # Settings table
    settings_table = Table(show_header=False, box=None, padding=(0, 2))
    settings_table.add_column("Setting", style="cyan")
    settings_table.add_column("Value", style="white")

    settings_table.add_row("Hostname Prefix", cluster.hostname_prefix)
    settings_table.add_row("DNS Domain", cluster.dns_domain)
    settings_table.add_row("Username", cluster.username or "[dim]Not set[/dim]")
    settings_table.add_row("SSH Keys", f"{len(cluster.ssh_keys)} key(s)" if cluster.ssh_keys else "[dim]None[/dim]")
    settings_table.add_row("Unifi Group", cluster.unifi_group or "[dim]Not set[/dim]")
    settings_table.add_row("Next Hostname", f"[green]{cluster.get_next_hostname()}[/green]")

    console.print(settings_table)

    # Nodes table
    console.print()
    node_hostnames = cluster.get_node_hostnames()
    if node_hostnames:
        console.print(f"[bold]Nodes ({len(node_hostnames)}):[/bold]")
        nodes_table = Table(show_header=True, header_style="bold", border_style="dim")
        nodes_table.add_column("#", style="yellow", width=4)
        nodes_table.add_column("Hostname", style="cyan")
        nodes_table.add_column("OS", style="magenta")
        nodes_table.add_column("FQDN", style="dim")

        for i, node in enumerate(sorted(node_hostnames), 1):
            os_type = cluster.get_node_os(node)
            nodes_table.add_row(str(i), node, os_type.display_name(), f"{node}.{cluster.dns_domain}")

        console.print(nodes_table)
    else:
        console.print("[dim]No nodes provisioned yet.[/dim]")


def edit_cluster(cluster: ClusterConfig) -> None:
    """Edit cluster settings."""
    config = get_config()

    console.print()
    console.print(f"[bold cyan]Edit Cluster: {cluster.name}[/bold cyan]")
    console.print()

    # Edit DNS domain
    console.print(f"Current DNS domain: [cyan]{cluster.dns_domain}[/cyan]")
    if Confirm.ask("Change DNS domain?", default=False):
        cluster.dns_domain = select_domain()
    console.print()

    # Edit username
    console.print(f"Current username: [cyan]{cluster.username or 'Not set'}[/cyan]")
    if Confirm.ask("Change username?", default=False):
        cluster.username = select_username()
    console.print()

    # Edit SSH keys
    key_count = len(cluster.ssh_keys) if cluster.ssh_keys else 0
    console.print(f"Current SSH keys: [cyan]{key_count} key(s)[/cyan]")
    if key_count > 0:
        console.print("Options:")
        console.print("  [bold yellow]a[/bold yellow] - Add more keys (keep existing)")
        console.print("  [bold yellow]r[/bold yellow] - Replace all keys")
        console.print("  [bold yellow]s[/bold yellow] - Skip")
        key_choice = Prompt.ask("Select option", choices=["a", "r", "s"], default="s")
        if key_choice == "a":
            new_keys = select_ssh_keys()
            existing_set = set(cluster.ssh_keys)
            added_count = 0
            for key in new_keys:
                if key not in existing_set:
                    cluster.ssh_keys.append(key)
                    existing_set.add(key)
                    added_count += 1
            if added_count > 0:
                console.print(f"[green]Added {added_count} new key(s). Total: {len(cluster.ssh_keys)} key(s)[/green]")
            else:
                console.print("[dim]No new keys added (all already present).[/dim]")
        elif key_choice == "r":
            cluster.ssh_keys = select_ssh_keys()
    elif Confirm.ask("Add SSH keys?", default=False):
        cluster.ssh_keys = select_ssh_keys()
    console.print()

    # Edit Unifi group
    new_group = Prompt.ask(
        "Unifi Group",
        default=cluster.unifi_group or "",
    )
    cluster.unifi_group = new_group

    config.save()
    console.print()
    console.print("[green]Cluster settings updated.[/green]")


def remove_node_from_cluster(cluster: ClusterConfig) -> None:
    """Remove a node from cluster tracking (doesn't affect the actual node)."""
    node_hostnames = cluster.get_node_hostnames()
    if not node_hostnames:
        console.print("[yellow]No nodes to remove.[/yellow]")
        return

    config = get_config()

    console.print()
    console.print(f"[bold cyan]Remove Node from {cluster.name}[/bold cyan]")
    console.print("[dim]This only removes the node from tracking, not the actual system.[/dim]")
    console.print()

    # Show nodes
    table = Table(show_header=True, header_style="bold", border_style="cyan")
    table.add_column("#", style="yellow", width=4)
    table.add_column("Hostname", style="cyan")
    table.add_column("OS", style="magenta")

    for i, node in enumerate(sorted(node_hostnames), 1):
        os_type = cluster.get_node_os(node)
        table.add_row(str(i), node, os_type.display_name())

    table.add_row("c", "[dim]Cancel[/dim]", "")
    console.print(table)
    console.print()

    choices = ["c"] + [str(i) for i in range(1, len(node_hostnames) + 1)]
    choice = Prompt.ask("Select node to remove", choices=choices)

    if choice.lower() == "c":
        return

    node_to_remove = sorted(node_hostnames)[int(choice) - 1]

    if Confirm.ask(f"Remove [bold]{node_to_remove}[/bold] from tracking?", default=False):
        cluster.remove_node(node_to_remove)
        config.save()
        console.print(f"[green]Removed {node_to_remove} from tracking.[/green]")


def delete_cluster(cluster: ClusterConfig) -> bool:
    """Delete a cluster. Returns True if deleted."""
    config = get_config()

    console.print()
    console.print(f"[bold red]Delete Cluster: {cluster.name}[/bold red]")

    if cluster.nodes:
        console.print(f"[yellow]Warning: This cluster has {len(cluster.get_node_hostnames())} tracked nodes.[/yellow]")

    console.print()
    if Confirm.ask(
        f"Are you sure you want to delete [bold]{cluster.name}[/bold]?",
        default=False,
    ):
        del config.clusters[cluster.name]
        config.save()
        console.print(f"[green]Cluster '{cluster.name}' deleted.[/green]")
        return True

    return False


def sync_cluster_ssh_keys(cluster: ClusterConfig) -> None:
    """Sync SSH authorized_keys across all nodes in a cluster."""
    node_hostnames = cluster.get_node_hostnames()
    if not node_hostnames:
        console.print("[yellow]No nodes in this cluster to sync.[/yellow]")
        return

    if not cluster.username:
        console.print("[yellow]No username configured for this cluster.[/yellow]")
        console.print("[dim]Edit the cluster settings to add a username first.[/dim]")
        return

    console.print()
    console.print(Panel(
        "[bold]SSH Key Synchronization[/bold]\n\n"
        "This will:\n"
        "  1. Fetch authorized_keys from all reachable nodes\n"
        "  2. Merge all keys (removing duplicates)\n"
        "  3. Optionally include keys from cluster config\n"
        "  4. Push the merged keys to all nodes\n\n"
        "[cyan]Relay mode:[/cyan] If some nodes can't be reached directly,\n"
        "we'll SSH to a reachable node and have IT reach the others.\n"
        "(The relay node uses its own keys, not yours.)\n\n"
        "After sync, you can SSH from any node to any other node,\n"
        "and from any machine whose key was on any node.",
        title="[cyan]Sync SSH Keys[/cyan]",
        border_style="cyan",
    ))
    console.print()

    # Show current nodes
    nodes_table = Table(show_header=True, header_style="bold", border_style="cyan")
    nodes_table.add_column("Node", style="cyan")
    nodes_table.add_column("FQDN", style="dim")

    for node in sorted(node_hostnames):
        nodes_table.add_row(node, f"{node}.{cluster.dns_domain}")

    console.print(f"[bold]Nodes in cluster ({len(node_hostnames)}):[/bold]")
    console.print(nodes_table)
    console.print()

    # Ask which nodes to sync
    sorted_nodes = sorted(node_hostnames)
    console.print("Sync to:")
    console.print("  [bold yellow]a[/bold yellow] - All nodes (Recommended)")
    console.print("  [bold yellow]s[/bold yellow] - Select specific nodes")
    console.print()

    node_choice = Prompt.ask("Select option", choices=["a", "s"], default="a")

    if node_choice == "s":
        console.print()
        console.print("[dim]Enter node numbers (comma-separated, e.g., 1,3,4):[/dim]")
        for i, node in enumerate(sorted_nodes, 1):
            console.print(f"  [yellow]{i}[/yellow] - {node}")
        console.print()

        node_selection = Prompt.ask("Nodes to sync")
        try:
            indices = [int(x.strip()) for x in node_selection.split(",")]
            selected_nodes = []
            for idx in indices:
                if 1 <= idx <= len(sorted_nodes):
                    selected_nodes.append(sorted_nodes[idx - 1])
            if not selected_nodes:
                console.print("[yellow]No valid nodes selected. Cancelling.[/yellow]")
                return
            node_hostnames = set(selected_nodes)
            console.print(f"[green]Selected {len(node_hostnames)} node(s): {', '.join(sorted(node_hostnames))}[/green]")
        except ValueError:
            console.print("[yellow]Invalid selection. Cancelling.[/yellow]")
            return
    console.print()

    # Ask about including cluster config keys
    include_config_keys = False
    if cluster.ssh_keys:
        console.print(f"[dim]Cluster config has {len(cluster.ssh_keys)} SSH key(s) stored.[/dim]")
        include_config_keys = Confirm.ask(
            "Include keys from cluster config in the sync?",
            default=True,
        )
        console.print()

    if not Confirm.ask("[bold]Proceed with SSH key sync?[/bold]", default=True):
        console.print("[yellow]Sync cancelled.[/yellow]")
        return

    console.print()

    # Phase 1: Fetch keys from all nodes (direct connection first)
    console.print("[bold cyan]Phase 1: Fetching keys from nodes...[/bold cyan]")
    fetch_results: dict[str, NodeKeyResult] = {}
    reachable_nodes: list[str] = []  # Nodes we can reach directly (potential jump hosts)
    unreachable_nodes: list[str] = []

    # First pass: try direct connections
    for hostname in sorted(node_hostnames):
        with console.status(f"[dim]Connecting to {hostname}...[/dim]"):
            result = fetch_authorized_keys(hostname, cluster.dns_domain, cluster.username)
        fetch_results[hostname] = result

        if result.success:
            reachable_nodes.append(hostname)
            console.print(f"  [green]✓[/green] {hostname}: {result.message}")
        else:
            unreachable_nodes.append(hostname)
            console.print(f"  [red]✗[/red] {hostname}: {result.message}")

    # Second pass: try unreachable nodes via relay through a reachable node
    if unreachable_nodes and reachable_nodes:
        console.print()
        relay_node = reachable_nodes[0]
        console.print(f"[dim]Trying to reach {len(unreachable_nodes)} unreachable node(s) via {relay_node}...[/dim]")

        for hostname in unreachable_nodes:
            with console.status(f"[dim]Connecting to {hostname} via {relay_node}...[/dim]"):
                result = fetch_authorized_keys_via_relay(
                    hostname, cluster.dns_domain, cluster.username,
                    relay_host=relay_node
                )

            if result.success:
                fetch_results[hostname] = result
                console.print(f"  [green]✓[/green] {hostname}: {result.message} [cyan](via {relay_node})[/cyan]")
            else:
                console.print(f"  [red]✗[/red] {hostname}: {result.message} [dim](via {relay_node})[/dim]")

    # Check if we got any keys
    reachable_count = sum(1 for r in fetch_results.values() if r.success)
    if reachable_count == 0:
        console.print()
        console.print("[bold red]No nodes were reachable. Cannot sync keys.[/bold red]")
        console.print("[dim]Make sure nodes are online and SSH is configured correctly.[/dim]")
        return

    console.print()
    console.print(f"[dim]Reached {reachable_count}/{len(node_hostnames)} nodes.[/dim]")

    # Phase 2: Merge keys
    console.print()
    console.print("[bold cyan]Phase 2: Merging keys...[/bold cyan]")

    merged_keys = merge_keys(list(fetch_results.values()))

    # Add cluster config keys if requested
    if include_config_keys and cluster.ssh_keys:
        added_from_config = 0
        for key_str in cluster.ssh_keys:
            key = SSHKey.parse(key_str)
            if key:
                if not any(k.key_id == key.key_id for k in merged_keys):
                    merged_keys.append(key)
                    added_from_config += 1
        if added_from_config > 0:
            console.print(f"  [green]+[/green] Added {added_from_config} key(s) from cluster config")

    console.print(f"  [bold]Total unique keys: {len(merged_keys)}[/bold]")

    # Show the keys that will be synced
    if merged_keys:
        console.print()
        console.print("[bold]Keys to sync:[/bold]")
        keys_table = Table(show_header=True, header_style="bold", border_style="dim")
        keys_table.add_column("#", style="yellow", width=3)
        keys_table.add_column("Type", style="cyan", width=20)
        keys_table.add_column("Comment", style="white")

        for i, key in enumerate(merged_keys, 1):
            comment = key.comment if key.comment else "[dim]no comment[/dim]"
            # Truncate long comments
            if len(comment) > 40:
                comment = comment[:37] + "..."
            keys_table.add_row(str(i), key.key_type, comment)

        console.print(keys_table)
    else:
        console.print("[yellow]No keys found to sync.[/yellow]")
        return

    console.print()
    if not Confirm.ask(f"[bold]Push these {len(merged_keys)} keys to all nodes?[/bold]", default=True):
        console.print("[yellow]Sync cancelled.[/yellow]")
        return

    # Phase 3: Push keys to all nodes
    console.print()
    console.print("[bold cyan]Phase 3: Syncing keys to nodes...[/bold cyan]")

    # Determine which nodes we reached directly vs via relay
    directly_reachable = [h for h, r in fetch_results.items() if r.success and not r.via_relay]
    reached_via_relay = [h for h, r in fetch_results.items() if r.success and r.via_relay]
    still_unreachable = [h for h, r in fetch_results.items() if not r.success]

    push_results: list[SyncResult] = []

    # Push to directly reachable nodes first
    for hostname in sorted(directly_reachable):
        with console.status(f"[dim]Syncing to {hostname}...[/dim]"):
            result = push_authorized_keys(hostname, cluster.dns_domain, cluster.username, merged_keys)
        push_results.append(result)

        if result.success:
            console.print(f"  [green]✓[/green] {hostname}: {result.message}")
        else:
            console.print(f"  [red]✗[/red] {hostname}: {result.message}")

    # Push to nodes that needed relay
    if reached_via_relay and directly_reachable:
        relay_node = directly_reachable[0]

        for hostname in sorted(reached_via_relay):
            with console.status(f"[dim]Syncing to {hostname} via {relay_node}...[/dim]"):
                result = push_authorized_keys_via_relay(
                    hostname, cluster.dns_domain, cluster.username, merged_keys,
                    relay_host=relay_node
                )
            push_results.append(result)

            if result.success:
                console.print(f"  [green]✓[/green] {hostname}: {result.message} [cyan](via {relay_node})[/cyan]")
            else:
                console.print(f"  [red]✗[/red] {hostname}: {result.message} [dim](via {relay_node})[/dim]")

    # Try still-unreachable nodes via relay (they might be reachable from another node)
    if still_unreachable and directly_reachable:
        console.print()
        relay_node = directly_reachable[0]
        console.print(f"[dim]Trying to push to {len(still_unreachable)} previously unreachable node(s) via {relay_node}...[/dim]")

        for hostname in sorted(still_unreachable):
            with console.status(f"[dim]Syncing to {hostname} via {relay_node}...[/dim]"):
                result = push_authorized_keys_via_relay(
                    hostname, cluster.dns_domain, cluster.username, merged_keys,
                    relay_host=relay_node
                )
            push_results.append(result)

            if result.success:
                console.print(f"  [green]✓[/green] {hostname}: {result.message} [cyan](via {relay_node})[/cyan]")
            else:
                console.print(f"  [red]✗[/red] {hostname}: {result.message} [dim](via {relay_node})[/dim]")

    # Summary
    console.print()
    success_count = sum(1 for r in push_results if r.success)
    via_relay_count = sum(1 for r in push_results if r.success and r.via_relay)

    if success_count == len(node_hostnames):
        extra_info = ""
        if via_relay_count > 0:
            extra_info = f"\n({via_relay_count} node(s) were reached via relay)"

        console.print(Panel(
            f"[bold green]All {success_count} nodes synced successfully![/bold green]{extra_info}\n\n"
            f"All nodes now have {len(merged_keys)} authorized SSH key(s).\n"
            "You can now SSH between nodes and from any authorized machine.",
            border_style="green",
        ))
    elif success_count > 0:
        failed = len(node_hostnames) - success_count
        console.print(Panel(
            f"[bold yellow]Partial sync: {success_count}/{len(node_hostnames)} nodes updated.[/bold yellow]\n\n"
            f"{failed} node(s) could not be reached (even via relay).\n"
            "Those nodes may be offline, or the relay node can't reach them.",
            border_style="yellow",
        ))
    else:
        console.print(Panel(
            "[bold red]Sync failed - no nodes were updated.[/bold red]\n\n"
            "Check that nodes are online and SSH is working.",
            border_style="red",
        ))


def add_local_keys_to_cluster(cluster: ClusterConfig, config: AppConfig) -> None:
    """Add SSH keys from the current machine to the cluster config."""
    console.print()
    console.print("[bold cyan]Add Local SSH Keys to Cluster[/bold cyan]")
    console.print()
    console.print("[dim]This will add SSH public keys from this machine to the cluster config.[/dim]")
    console.print("[dim]These keys will then be included when syncing or provisioning.[/dim]")
    console.print()

    # Discover local keys
    local_keys = discover_ssh_keys()

    if not local_keys:
        console.print("[yellow]No SSH public keys found in ~/.ssh/[/yellow]")
        console.print("[dim]Generate a key with: ssh-keygen -t ed25519[/dim]")
        return

    # Show local keys
    console.print(f"[bold]Found {len(local_keys)} SSH key(s) on this machine:[/bold]")
    keys_table = Table(show_header=True, header_style="bold", border_style="cyan")
    keys_table.add_column("#", style="yellow", width=3)
    keys_table.add_column("Type", style="cyan", width=20)
    keys_table.add_column("File", style="white")

    for i, (path, key_content) in enumerate(local_keys, 1):
        parts = key_content.split(None, 2)
        key_type = parts[0] if parts else "unknown"
        keys_table.add_row(str(i), key_type, path.name)

    console.print(keys_table)
    console.print()

    # Check which keys are already in cluster config
    existing_key_ids = set()
    for key_str in cluster.ssh_keys:
        key = SSHKey.parse(key_str)
        if key:
            existing_key_ids.add(key.key_id)

    new_keys = []
    for path, key_content in local_keys:
        key = SSHKey.parse(key_content)
        if key and key.key_id not in existing_key_ids:
            new_keys.append((path, key_content))

    if not new_keys:
        console.print("[green]All local keys are already in the cluster config.[/green]")
        return

    console.print(f"[bold]{len(new_keys)} new key(s) to add:[/bold]")
    for path, _ in new_keys:
        console.print(f"  [green]+[/green] {path.name}")

    console.print()
    if not Confirm.ask("Add these keys to the cluster config?", default=True):
        console.print("[yellow]Cancelled.[/yellow]")
        return

    # Add the new keys
    for path, key_content in new_keys:
        cluster.ssh_keys.append(key_content)

    config.save()
    console.print(f"[green]Added {len(new_keys)} key(s) to cluster config.[/green]")
    console.print("[dim]These will be used for future provisioning and syncing.[/dim]")


def manually_add_ssh_key(cluster: ClusterConfig, config: AppConfig) -> None:
    """Manually add an SSH key by pasting it."""
    console.print()
    console.print("[bold cyan]Manually Add SSH Key[/bold cyan]")
    console.print()
    console.print("[dim]Paste an SSH public key from another machine.[/dim]")
    console.print("[dim]The key should look like: ssh-ed25519 AAAA... user@host[/dim]")
    console.print()

    key_input = Prompt.ask("[bold]Paste SSH public key[/bold]")

    if not key_input.strip():
        console.print("[yellow]No key entered. Cancelled.[/yellow]")
        return

    # Parse and validate the key
    key = SSHKey.parse(key_input.strip())
    if not key:
        console.print("[bold red]Invalid SSH key format.[/bold red]")
        console.print("[dim]Make sure you're pasting a public key (starts with ssh-rsa, ssh-ed25519, etc.)[/dim]")
        return

    # Check if already exists
    existing_key_ids = set()
    for key_str in cluster.ssh_keys:
        existing = SSHKey.parse(key_str)
        if existing:
            existing_key_ids.add(existing.key_id)

    if key.key_id in existing_key_ids:
        console.print("[yellow]This key is already in the cluster config.[/yellow]")
        return

    # Show the key details
    console.print()
    console.print("[bold]Key details:[/bold]")
    console.print(f"  Type: [cyan]{key.key_type}[/cyan]")
    console.print(f"  Comment: [white]{key.comment if key.comment else '[no comment]'}[/white]")
    console.print()

    if not Confirm.ask("Add this key to the cluster config?", default=True):
        console.print("[yellow]Cancelled.[/yellow]")
        return

    cluster.ssh_keys.append(key.full_key)
    config.save()
    console.print("[green]Key added to cluster config.[/green]")


def export_cluster(cluster: ClusterConfig) -> None:
    """Export cluster config to a JSON file for sharing with other machines."""
    import json

    console.print()
    console.print("[bold cyan]Export Cluster Config[/bold cyan]")
    console.print()
    console.print("[dim]This exports the cluster configuration to a file that can be[/dim]")
    console.print("[dim]transferred to another machine and imported there.[/dim]")
    console.print()

    # Show what will be exported
    console.print("[bold]Cluster details:[/bold]")
    console.print(f"  Name: [cyan]{cluster.name}[/cyan]")
    console.print(f"  Hostname prefix: [white]{cluster.hostname_prefix}[/white]")
    console.print(f"  DNS domain: [white]{cluster.dns_domain}[/white]")
    console.print(f"  Username: [white]{cluster.username}[/white]")
    console.print(f"  SSH keys: [white]{len(cluster.ssh_keys)} key(s)[/white]")
    console.print(f"  Nodes: [white]{len(cluster.get_node_hostnames())} node(s)[/white]")
    console.print()

    # Default filename
    default_filename = f"{cluster.name}-cluster.json"
    filename = Prompt.ask("Export filename", default=default_filename)

    if not filename.endswith(".json"):
        filename += ".json"

    # Build export data
    export_data = {
        "picluster_export": True,
        "version": "1.0",
        "cluster": {
            "name": cluster.name,
            "hostname_prefix": cluster.hostname_prefix,
            "dns_domain": cluster.dns_domain,
            "username": cluster.username,
            "ssh_keys": cluster.ssh_keys,
            "nodes": cluster.nodes,
        }
    }

    try:
        with open(filename, "w") as f:
            json.dump(export_data, f, indent=2)
        console.print()
        console.print(f"[green]Exported to: {filename}[/green]")
        console.print()
        console.print("[dim]Transfer this file to another machine and use 'Import cluster'[/dim]")
        console.print("[dim]in Manage Clusters to import it.[/dim]")
    except Exception as e:
        console.print(f"[bold red]Failed to export: {e}[/bold red]")


def import_cluster(config: AppConfig) -> None:
    """Import a cluster config from a JSON file."""
    import json

    console.print()
    console.print("[bold cyan]Import Cluster Config[/bold cyan]")
    console.print()
    console.print("[dim]Import a cluster configuration exported from another machine.[/dim]")
    console.print()

    filename = Prompt.ask("Import filename (path to .json file)")

    if not filename.strip():
        console.print("[yellow]No filename entered. Cancelled.[/yellow]")
        return

    # Read and parse the file
    try:
        with open(filename, "r") as f:
            import_data = json.load(f)
    except FileNotFoundError:
        console.print(f"[bold red]File not found: {filename}[/bold red]")
        return
    except json.JSONDecodeError as e:
        console.print(f"[bold red]Invalid JSON file: {e}[/bold red]")
        return

    # Validate the format
    if not import_data.get("picluster_export"):
        console.print("[bold red]This doesn't appear to be a piCluster export file.[/bold red]")
        return

    cluster_data = import_data.get("cluster", {})
    if not cluster_data.get("name"):
        console.print("[bold red]Invalid export file: missing cluster name.[/bold red]")
        return

    import_name = cluster_data["name"]
    import_keys = cluster_data.get("ssh_keys", [])
    import_nodes = cluster_data.get("nodes", {})

    console.print()
    console.print("[bold]Import details:[/bold]")
    console.print(f"  Name: [cyan]{import_name}[/cyan]")
    console.print(f"  Hostname prefix: [white]{cluster_data.get('hostname_prefix', 'N/A')}[/white]")
    console.print(f"  DNS domain: [white]{cluster_data.get('dns_domain', 'N/A')}[/white]")
    console.print(f"  Username: [white]{cluster_data.get('username', 'N/A')}[/white]")
    console.print(f"  SSH keys: [white]{len(import_keys)} key(s)[/white]")
    console.print(f"  Nodes: [white]{len(import_nodes)} node(s)[/white]")
    console.print()

    # Check if cluster already exists
    existing_cluster = config.get_cluster(import_name)

    if existing_cluster:
        console.print(f"[yellow]Cluster '{import_name}' already exists locally.[/yellow]")
        console.print()
        console.print("Options:")
        console.print("  [bold yellow]m[/bold yellow] - Merge SSH keys only (add imported keys to existing cluster)")
        console.print("  [bold yellow]r[/bold yellow] - Replace entire cluster (overwrite with imported config)")
        console.print("  [bold yellow]c[/bold yellow] - Cancel")
        console.print()

        choice = Prompt.ask("Select option", choices=["m", "r", "c"], default="m")

        if choice == "c":
            console.print("[yellow]Import cancelled.[/yellow]")
            return
        elif choice == "m":
            # Merge SSH keys only
            existing_key_ids = set()
            for key_str in existing_cluster.ssh_keys:
                key = SSHKey.parse(key_str)
                if key:
                    existing_key_ids.add(key.key_id)

            new_keys_added = 0
            for key_str in import_keys:
                key = SSHKey.parse(key_str)
                if key and key.key_id not in existing_key_ids:
                    existing_cluster.ssh_keys.append(key_str)
                    existing_key_ids.add(key.key_id)
                    new_keys_added += 1

            config.save()
            console.print(f"[green]Merged {new_keys_added} new SSH key(s) into existing cluster.[/green]")
            return
        else:
            # Replace - will fall through to create below
            pass

    # Create or replace the cluster
    new_cluster = ClusterConfig(
        name=import_name,
        hostname_prefix=cluster_data.get("hostname_prefix", "node"),
        dns_domain=cluster_data.get("dns_domain", "local"),
        username=cluster_data.get("username", ""),
        ssh_keys=import_keys,
        nodes=import_nodes,
    )

    config.clusters[import_name] = new_cluster
    config.save()

    action = "Replaced" if existing_cluster else "Imported"
    console.print(f"[green]{action} cluster '{import_name}'.[/green]")
    console.print(f"[dim]Contains {len(import_keys)} SSH key(s) and {len(import_nodes)} node(s).[/dim]")


def push_keys_to_sd_card(cluster: ClusterConfig) -> None:
    """Push SSH keys directly to an SD card or USB drive for a node that can't be reached via SSH."""
    console.print()
    console.print(Panel(
        "[bold]Push SSH Keys to SD Card / USB Drive[/bold]\n\n"
        "Use this when you can't SSH to a node because your key isn't on it.\n"
        "Insert the node's SD card or USB drive and this will:\n"
        "  1. Mount the root filesystem\n"
        "  2. Add the cluster's SSH keys to authorized_keys\n"
        "  3. Unmount safely\n\n"
        "After reinserting the drive in the Pi, you'll be able to SSH to it.",
        title="[cyan]SD Card / USB Key Push[/cyan]",
        border_style="cyan",
    ))
    console.print()

    if not cluster.ssh_keys:
        console.print("[yellow]No SSH keys configured for this cluster.[/yellow]")
        console.print("[dim]Add keys to the cluster config first (Edit cluster settings).[/dim]")
        return

    if not cluster.username:
        console.print("[yellow]No username configured for this cluster.[/yellow]")
        return

    # Show keys that will be pushed
    console.print(f"[bold]Keys to push ({len(cluster.ssh_keys)}):[/bold]")
    for key_str in cluster.ssh_keys:
        key = SSHKey.parse(key_str)
        if key:
            comment = key.comment if key.comment else "[no comment]"
            if len(comment) > 40:
                comment = comment[:37] + "..."
            console.print(f"  [dim]•[/dim] {key.key_type}: {comment}")

    console.print()
    console.print("[bold yellow]Insert the SD card or USB drive now.[/bold yellow]")
    console.print()

    if not Confirm.ask("SD card / USB drive inserted and ready?", default=True):
        console.print("[yellow]Cancelled.[/yellow]")
        return

    # Get sudo password
    sudo_password = getpass.getpass("Enter sudo password: ")

    # Verify sudo password
    import subprocess
    proc = subprocess.run(
        ["sudo", "-S", "-v"],
        input=f"{sudo_password}\n",
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        console.print("[bold red]Invalid sudo password![/bold red]")
        return

    # Select the device
    device = select_device_for_key_push(sudo_password)
    if not device:
        console.print("[yellow]No device selected.[/yellow]")
        return

    console.print()
    console.print(f"[dim]Selected device: {device}[/dim]")

    # Mount and update keys
    success = mount_and_push_keys(device, cluster.username, cluster.ssh_keys, sudo_password)

    if success:
        console.print()
        console.print(Panel(
            "[bold green]SSH keys pushed successfully![/bold green]\n\n"
            "Keys will be applied on next boot.",
            border_style="green",
        ))
        console.print()

        # Offer to eject the drive
        eject = Prompt.ask(
            "Eject the SD card now?",
            choices=["y", "n"],
            default="y",
        )
        if eject.lower() == "y":
            eject_device(device, sudo_password)
    else:
        console.print()
        console.print("[bold red]Failed to push keys. See errors above.[/bold red]")


def eject_device(device: str, sudo_password: str) -> bool:
    """Safely eject a device.

    Args:
        device: Device path (e.g., /dev/disk18 or /dev/sdb)
        sudo_password: Password for sudo operations

    Returns:
        True if ejected successfully, False otherwise
    """
    import platform
    import subprocess

    system = platform.system().lower()

    console.print(f"[dim]Ejecting {device}...[/dim]")

    if system == "darwin":
        # macOS: use diskutil eject
        result = subprocess.run(
            ["diskutil", "eject", device],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            console.print(f"[green]Successfully ejected {device}[/green]")
            return True
        else:
            console.print(f"[bold red]Failed to eject: {result.stderr}[/bold red]")
            return False
    else:
        # Linux: try udisksctl first, fall back to eject command
        result = subprocess.run(
            ["udisksctl", "power-off", "-b", device],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            console.print(f"[green]Successfully ejected {device}[/green]")
            return True

        # Fall back to eject command
        result = subprocess.run(
            ["sudo", "-S", "eject", device],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            console.print(f"[green]Successfully ejected {device}[/green]")
            return True
        else:
            console.print(f"[bold red]Failed to eject: {result.stderr}[/bold red]")
            return False


def select_device_for_key_push(sudo_password: str) -> str | None:
    """Select a device for key push (simplified version of select_device)."""
    console.print()
    console.print("[dim]Scanning for devices...[/dim]")

    devices = get_block_devices()

    if not devices:
        console.print("[bold red]No block devices found![/bold red]")
        return None

    # Filter to only removable/USB devices, exclude system disks
    selectable = [d for d in devices if not d["is_system_disk"]]

    if not selectable:
        console.print("[bold red]No suitable devices found.[/bold red]")
        console.print("[dim]Make sure the SD card or USB drive is inserted.[/dim]")
        return None

    # Show devices
    dev_table = Table(
        title="[bold green]Available Devices[/bold green]",
        show_header=True,
        header_style="bold cyan",
        border_style="cyan",
    )
    dev_table.add_column("#", style="yellow", width=3)
    dev_table.add_column("Device", style="bold white", width=12)
    dev_table.add_column("Size", style="cyan", width=10)
    dev_table.add_column("Model", style="white")
    dev_table.add_column("Type", width=8, justify="center")

    for i, device in enumerate(selectable, 1):
        transport = device.get("transport", "").upper()
        # Color the transport type
        if transport == "USB":
            transport_styled = "[bold green]USB[/bold green]"
        elif transport == "SATA":
            transport_styled = "[bold blue]SATA[/bold blue]"
        elif transport == "NVME":
            transport_styled = "[bold magenta]NVMe[/bold magenta]"
        else:
            transport_styled = f"[dim]{transport}[/dim]"
        dev_table.add_row(str(i), device["name"], device["size"], device["model"], transport_styled)

    dev_table.add_row("c", "[dim]Cancel[/dim]", "", "", "")
    console.print(dev_table)
    console.print()

    valid_choices = ["c"] + [str(i) for i in range(1, len(selectable) + 1)]
    choice = Prompt.ask("[bold cyan]Select device[/bold cyan]", choices=valid_choices, default="c")

    if choice == "c":
        return None

    return selectable[int(choice) - 1]["name"]


def push_keys_via_cloud_init(
    device: str,
    username: str,
    ssh_keys: list[str],
    sudo_password: str,
) -> bool:
    """Push SSH keys by modifying cloud-init user-data on the boot partition (FAT32).

    This approach works on both macOS and Linux because FAT32 is universally supported.
    Uses bootcmd which runs on every boot, so works for both fresh and already-booted Pis.

    Args:
        device: Device path (e.g., /dev/disk18)
        username: Username to verify in user-data
        ssh_keys: List of SSH public key strings to add
        sudo_password: Password for sudo operations

    Returns:
        True if successful, False otherwise
    """
    import subprocess
    import yaml

    # Find the boot partition (partition 1, FAT32)
    boot_partitions = [
        f"{device}s1",  # macOS: disk2s1
        f"{device}1", f"{device}p1",  # Linux: sdb1, nvme0n1p1
    ]

    boot_partition = None
    for part in boot_partitions:
        check = subprocess.run(
            ["sudo", "-S", "test", "-b", part],
            input=f"{sudo_password}\n".encode(),
            capture_output=True,
        )
        if check.returncode == 0:
            boot_partition = part
            break

    if not boot_partition:
        console.print("[bold red]Could not find boot partition.[/bold red]")
        return False

    console.print(f"[dim]Found boot partition: {boot_partition}[/dim]")

    # Check if boot partition is already mounted
    mount_check = subprocess.run(["mount"], capture_output=True, text=True)
    boot_mount_point = None

    for line in mount_check.stdout.splitlines():
        if boot_partition in line or "system-boot" in line:
            # Extract mount point
            parts = line.split(" on ")
            if len(parts) >= 2:
                boot_mount_point = parts[1].split(" (")[0]
                break

    # If not mounted, mount it
    temp_mount = False
    if not boot_mount_point:
        import random
        import string
        suffix = ''.join(random.choices(string.ascii_lowercase + string.digits, k=8))
        boot_mount_point = f"/tmp/picluster_boot_{suffix}"
        subprocess.run(
            ["sudo", "-S", "mkdir", "-p", boot_mount_point],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )
        # Use appropriate filesystem type: msdos on macOS, vfat on Linux
        import platform
        fs_type = "msdos" if platform.system().lower() == "darwin" else "vfat"
        mount_result = subprocess.run(
            ["sudo", "-S", "mount", "-t", fs_type, boot_partition, boot_mount_point],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )
        if mount_result.returncode != 0:
            console.print(f"[bold red]Failed to mount boot partition: {mount_result.stderr}[/bold red]")
            return False
        temp_mount = True

    try:
        # Check for user-data file (exists for Ubuntu/cloud-init, not for Fedora CoreOS)
        user_data_path = f"{boot_mount_point}/user-data"
        if not Path(user_data_path).exists():
            console.print("[dim]No user-data file found (not a cloud-init system).[/dim]")
            return False

        # Read existing user-data
        console.print("[dim]Reading cloud-init user-data...[/dim]")
        with open(user_data_path, 'r') as f:
            content = f.read()

        # Find the #cloud-config line (file may have garbage data before it)
        lines = content.splitlines()
        cloud_config_idx = None
        for i, line in enumerate(lines):
            if line.strip() == '#cloud-config':
                cloud_config_idx = i
                break

        if cloud_config_idx is None:
            console.print("[bold red]No #cloud-config header found in user-data.[/bold red]")
            return False

        # Parse YAML starting from after #cloud-config (skip the header and any garbage before it)
        yaml_content = '\n'.join(lines[cloud_config_idx + 1:])
        try:
            user_data = yaml.safe_load(yaml_content)
        except yaml.YAMLError as e:
            console.print(f"[bold red]Failed to parse user-data: {e}[/bold red]")
            return False

        if not user_data:
            console.print("[bold red]user-data is empty or invalid.[/bold red]")
            return False

        # Find the user in the users list
        users = user_data.get('users', [])
        target_user = None
        for user in users:
            if isinstance(user, dict) and user.get('name') == username:
                target_user = user
                break

        if not target_user:
            console.print(f"[bold red]User '{username}' not found in user-data.[/bold red]")
            console.print("[dim]Users in config: " + ", ".join(
                u.get('name', '?') if isinstance(u, dict) else str(u) for u in users
            ) + "[/dim]")
            return False

        # Get existing keys
        existing_keys = target_user.get('ssh_authorized_keys', [])
        existing_key_ids = set()
        for key_str in existing_keys:
            key = SSHKey.parse(key_str)
            if key:
                existing_key_ids.add(key.key_id)

        # Add new keys
        new_keys_added = 0
        for key_str in ssh_keys:
            key = SSHKey.parse(key_str)
            if key and key.key_id not in existing_key_ids:
                existing_keys.append(key.full_key)
                existing_key_ids.add(key.key_id)
                new_keys_added += 1

        # Update user-data
        target_user['ssh_authorized_keys'] = existing_keys

        # Also add a bootcmd to update authorized_keys on every boot
        # This ensures keys are added even for already-booted Pis on next reboot
        # bootcmd runs on every boot, unlike runcmd which only runs once
        ssh_dir = f"/home/{username}/.ssh"
        auth_keys_file = f"{ssh_dir}/authorized_keys"

        # Build the bootcmd script that adds keys idempotently
        bootcmd_script_lines = [
            f"mkdir -p {ssh_dir}",
            f"chmod 700 {ssh_dir}",
            f"chown {username}:{username} {ssh_dir}",
            f"touch {auth_keys_file}",
        ]

        # Add each key if not already present
        for key_str in existing_keys:
            # Escape single quotes in the key
            escaped_key = key_str.replace("'", "'\"'\"'")
            bootcmd_script_lines.append(
                f"grep -qF '{escaped_key}' {auth_keys_file} 2>/dev/null || echo '{escaped_key}' >> {auth_keys_file}"
            )

        bootcmd_script_lines.extend([
            f"chmod 600 {auth_keys_file}",
            f"chown {username}:{username} {auth_keys_file}",
        ])

        # Join into a single shell command
        bootcmd_entry = " && ".join(bootcmd_script_lines)

        # Add or update bootcmd in user-data
        # We'll add our script as the last bootcmd entry
        bootcmds = user_data.get('bootcmd', [])

        # Remove any existing picluster key sync bootcmd
        bootcmds = [cmd for cmd in bootcmds if not (isinstance(cmd, str) and 'picluster_ssh_sync' in cmd)]

        # Add our new bootcmd with a marker so we can identify it later
        bootcmds.append(f"# picluster_ssh_sync: {bootcmd_entry}")

        user_data['bootcmd'] = bootcmds

        # Write back
        console.print("[dim]Writing updated user-data...[/dim]")
        new_yaml = yaml.dump(user_data, default_flow_style=False, allow_unicode=True, sort_keys=False)
        new_content = "#cloud-config\n" + new_yaml

        # Need sudo to write to mounted FAT32 in some cases
        write_result = subprocess.run(
            ["sudo", "-S", "tee", user_data_path],
            input=f"{sudo_password}\n".encode() + new_content.encode(),
            capture_output=True,
        )

        if write_result.returncode != 0:
            console.print("[bold red]Failed to write user-data[/bold red]")
            return False

        console.print(f"[green]Added {new_keys_added} new key(s) to cloud-init user-data[/green]")
        if new_keys_added == 0:
            console.print("[dim]All keys were already present.[/dim]")

        console.print()
        console.print("[green]Keys will be applied on next boot (works for already-booted Pis too).[/green]")

        return True

    finally:
        # Unmount if we mounted it
        if temp_mount:
            subprocess.run(["sync"], capture_output=True)
            subprocess.run(
                ["sudo", "-S", "umount", boot_mount_point],
                input=f"{sudo_password}\n",
                capture_output=True,
                text=True,
            )
            subprocess.run(
                ["sudo", "-S", "rmdir", boot_mount_point],
                input=f"{sudo_password}\n",
                capture_output=True,
                text=True,
            )


def mount_and_push_keys(
    device: str,
    username: str,
    ssh_keys: list[str],
    sudo_password: str,
) -> bool:
    """Mount the device's rootfs and push SSH keys to authorized_keys.

    On macOS, this uses the cloud-init approach (modifying boot partition)
    since ext2fuse doesn't support modern ext4 features.

    Args:
        device: Device path (e.g., /dev/sdb)
        username: Username whose authorized_keys to update
        ssh_keys: List of SSH public key strings
        sudo_password: Password for sudo operations

    Returns:
        True if successful, False otherwise
    """
    import subprocess
    import tempfile
    import platform

    system = platform.system().lower()

    # On macOS, always use cloud-init approach (ext4 mounting is problematic)
    if system == "darwin":
        console.print("[dim]Using cloud-init approach...[/dim]")
        return push_keys_via_cloud_init(device, username, ssh_keys, sudo_password)

    # On Linux, try cloud-init approach first (works for Ubuntu with cloud-init)
    # but fall back to ext4 mount approach for Fedora CoreOS (which uses Ignition)
    console.print("[dim]Checking for cloud-init user-data...[/dim]")
    result = push_keys_via_cloud_init(device, username, ssh_keys, sudo_password)
    if result:
        return True

    # Cloud-init approach failed (likely Fedora CoreOS without user-data)
    # Fall back to direct ext4 mount approach
    console.print("[dim]Falling back to ext4 mount approach...[/dim]")

    # Direct ext4 mount approach for Fedora CoreOS
    # Determine partition - usually partition 2 for rootfs on Ubuntu/CoreOS
    # Try partition 2 first, then partition 3 (some layouts differ)
    # Naming conventions:
    #   Linux: /dev/sdb2, /dev/nvme0n1p2
    #   macOS: /dev/disk2s2 (s = slice)
    rootfs_partitions = [
        f"{device}s2", f"{device}s3",  # macOS: disk2s2, disk2s3
        f"{device}2", f"{device}p2",    # Linux: sdb2, nvme0n1p2
        f"{device}3", f"{device}p3",    # Linux: sdb3, nvme0n1p3
    ]

    rootfs_partition = None
    for part in rootfs_partitions:
        check = subprocess.run(
            ["sudo", "-S", "test", "-b", part],
            input=f"{sudo_password}\n".encode(),
            capture_output=True,
        )
        if check.returncode == 0:
            rootfs_partition = part
            break

    if not rootfs_partition:
        console.print(f"[bold red]Could not find rootfs partition on {device}[/bold red]")
        console.print("[dim]Expected partition 2 or 3 to be the root filesystem.[/dim]")
        return False

    console.print(f"[dim]Found rootfs partition: {rootfs_partition}[/dim]")

    # Platform-specific mount command
    import platform
    import time
    system = platform.system().lower()

    # On macOS, clean up any stale FUSE mounts for this device before proceeding
    if system == "darwin":
        # Find and unmount any existing mounts for this device's partitions
        mount_check = subprocess.run(["mount"], capture_output=True, text=True)
        for line in mount_check.stdout.splitlines():
            # Check if this line contains a mount for our device (e.g., /dev/disk18s2)
            if device in line and "picluster_mount" in line:
                # Extract mount point (third field in mount output)
                parts = line.split(" on ")
                if len(parts) >= 2:
                    stale_mount = parts[1].split(" (")[0]
                    console.print(f"[dim]Cleaning up stale mount: {stale_mount}[/dim]")
                    subprocess.run(
                        ["sudo", "-S", "umount", stale_mount],
                        input=f"{sudo_password}\n",
                        capture_output=True,
                        text=True,
                    )
                    time.sleep(0.5)
                    # Also try to remove the mount point directory
                    subprocess.run(
                        ["sudo", "-S", "rmdir", stale_mount],
                        input=f"{sudo_password}\n",
                        capture_output=True,
                        text=True,
                    )

    # On macOS, show partition info for debugging
    if system == "darwin":
        diskutil_result = subprocess.run(
            ["diskutil", "list", device],
            capture_output=True,
            text=True,
        )
        if diskutil_result.returncode == 0:
            console.print(f"[dim]Partitions on {device}:[/dim]")
            for line in diskutil_result.stdout.strip().split('\n'):
                console.print(f"[dim]  {line}[/dim]")

    # Create temp mount point
    # On macOS, use /Volumes/ which is the standard location for mounted volumes
    # /tmp and /var/folders can cause "mount point is itself on a macFUSE volume" errors
    if system == "darwin":
        import random
        import string
        suffix = ''.join(random.choices(string.ascii_lowercase + string.digits, k=8))
        mount_point = f"/Volumes/picluster_mount_{suffix}"
        # /Volumes requires sudo to create directories
        mkdir_result = subprocess.run(
            ["sudo", "-S", "mkdir", "-p", mount_point],
            input=f"{sudo_password}\n",
            capture_output=True,
            text=True,
        )
        if mkdir_result.returncode != 0:
            console.print(f"[bold red]Failed to create mount point: {mkdir_result.stderr.strip()}[/bold red]")
            return False
    else:
        mount_point = tempfile.mkdtemp(prefix="picluster_mount_")

    try:
        # Mount the partition
        console.print(f"[dim]Mounting {rootfs_partition}...[/dim]")
        used_fuse = False

        if system == "darwin":
            # macOS: ext4 requires fuse-ext2 (read-write) or ext4fuse (read-only)
            last_error = ""
            is_readonly = False

            # Try ext2fuse FIRST (supports read-write which we need)
            # Homebrew package: brew install gromgit/fuse/ext2fuse-mac
            # Note: ext2fuse uses -o rw, fuse-ext2 uses -o rw+
            # allow_other is needed so non-root users can access the mount when using sudo
            mount_result = None
            ext2fuse_found = False
            try:
                mount_result = subprocess.run(
                    ["ext2fuse", rootfs_partition, mount_point, "-o", "rw,allow_other"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                ext2fuse_found = True
                if mount_result.returncode != 0:
                    last_error = mount_result.stderr.strip() or f"ext2fuse failed with code {mount_result.returncode}"
                    console.print(f"[dim]ext2fuse failed: {last_error}[/dim]")
            except subprocess.TimeoutExpired:
                last_error = "ext2fuse timed out"
                console.print(f"[dim]{last_error}[/dim]")
            except FileNotFoundError:
                pass  # ext2fuse not installed

            if mount_result is None or mount_result.returncode != 0:
                # Try with sudo - allow_other lets non-root users access the mount
                try:
                    mount_result = subprocess.run(
                        ["sudo", "-S", "ext2fuse", rootfs_partition, mount_point, "-o", "rw,allow_other"],
                        input=f"{sudo_password}\n",
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    ext2fuse_found = True
                    if mount_result.returncode != 0:
                        last_error = mount_result.stderr.strip() or f"ext2fuse (sudo) failed with code {mount_result.returncode}"
                        console.print(f"[dim]ext2fuse with sudo failed: {last_error}[/dim]")
                except subprocess.TimeoutExpired:
                    last_error = "ext2fuse with sudo timed out"
                    console.print(f"[dim]{last_error}[/dim]")
                except FileNotFoundError:
                    pass

            if mount_result is None or mount_result.returncode != 0:
                # Try fuse-ext2 (alternative package with different options)
                try:
                    mount_result = subprocess.run(
                        ["sudo", "-S", "fuse-ext2", rootfs_partition, mount_point, "-o", "rw+,allow_other"],
                        input=f"{sudo_password}\n",
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    if mount_result.returncode != 0:
                        last_error = mount_result.stderr.strip() or f"fuse-ext2 failed with code {mount_result.returncode}"
                        console.print(f"[dim]fuse-ext2 failed: {last_error}[/dim]")
                except subprocess.TimeoutExpired:
                    last_error = "fuse-ext2 timed out"
                    console.print(f"[dim]{last_error}[/dim]")
                except FileNotFoundError:
                    if ext2fuse_found:
                        console.print("[dim]fuse-ext2 not found, ext2fuse was tried[/dim]")

            if mount_result is not None and mount_result.returncode == 0:
                # Verify mount has contents (ext2fuse sometimes mounts empty)
                verify = subprocess.run(
                    ["ls", mount_point],
                    capture_output=True,
                    text=True,
                )
                if verify.stdout.strip():
                    used_fuse = True
                else:
                    console.print("[dim]ext2fuse mounted but filesystem appears empty, trying other options...[/dim]")
                    # Unmount with multiple fallback methods
                    unmount_success = False
                    # Try sudo umount first
                    subprocess.run(
                        ["sudo", "-S", "umount", mount_point],
                        input=f"{sudo_password}\n",
                        capture_output=True,
                        text=True,
                    )
                    time.sleep(0.5)
                    # Check if still mounted
                    mount_check = subprocess.run(["mount"], capture_output=True, text=True)
                    if mount_point not in mount_check.stdout:
                        unmount_success = True
                    else:
                        # Try diskutil unmount force with sudo (FUSE mounts require sudo)
                        subprocess.run(
                            ["sudo", "-S", "diskutil", "unmount", "force", mount_point],
                            input=f"{sudo_password}\n",
                            capture_output=True,
                            text=True,
                        )
                        time.sleep(0.5)
                        mount_check = subprocess.run(["mount"], capture_output=True, text=True)
                        if mount_point not in mount_check.stdout:
                            unmount_success = True

                    if not unmount_success:
                        console.print(f"[yellow]Warning: Could not unmount {mount_point}, skipping retry[/yellow]")
                        mount_result = None
                    else:
                        # Try with force option
                        mount_result = subprocess.run(
                            ["sudo", "-S", "ext2fuse", rootfs_partition, mount_point, "-o", "rw,force,allow_other"],
                            input=f"{sudo_password}\n",
                            capture_output=True,
                            text=True,
                            timeout=30,
                        )
                        if mount_result.returncode == 0:
                            verify = subprocess.run(["ls", mount_point], capture_output=True, text=True)
                            if verify.stdout.strip():
                                used_fuse = True
                            else:
                                console.print("[dim]ext2fuse with force also mounted empty[/dim]")
                                # Unmount with multiple fallback methods
                                subprocess.run(
                                    ["sudo", "-S", "umount", mount_point],
                                    input=f"{sudo_password}\n",
                                    capture_output=True,
                                    text=True,
                                )
                                time.sleep(0.5)
                                mount_check = subprocess.run(["mount"], capture_output=True, text=True)
                                if mount_point in mount_check.stdout:
                                    # Try diskutil as fallback with sudo (FUSE mounts require sudo)
                                    subprocess.run(
                                        ["sudo", "-S", "diskutil", "unmount", "force", mount_point],
                                        input=f"{sudo_password}\n",
                                        capture_output=True,
                                        text=True,
                                    )
                                    time.sleep(0.5)
                                mount_result = None  # Fall through to ext4fuse

            if mount_result is None or (mount_result is not None and mount_result.returncode != 0) or not used_fuse:
                if mount_result and mount_result.stderr.strip():
                    last_error = mount_result.stderr.strip()

                # If ext2fuse/fuse-ext2 not available, try ext4fuse (READ-ONLY)
                try:
                    mount_result = subprocess.run(
                        ["ext4fuse", rootfs_partition, mount_point],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    if mount_result.returncode == 0:
                        is_readonly = True
                        used_fuse = True
                    else:
                        last_error = mount_result.stderr.strip()
                except subprocess.TimeoutExpired:
                    last_error = "ext4fuse timed out"
                except FileNotFoundError:
                    pass

                # Try ext4fuse with sudo
                if mount_result is None or mount_result.returncode != 0:
                    try:
                        mount_result = subprocess.run(
                            ["sudo", "-S", "ext4fuse", rootfs_partition, mount_point],
                            input=f"{sudo_password}\n",
                            capture_output=True,
                            text=True,
                            timeout=30,
                        )
                        if mount_result.returncode == 0:
                            is_readonly = True
                            used_fuse = True
                        else:
                            last_error = mount_result.stderr.strip()
                    except subprocess.TimeoutExpired:
                        last_error = "ext4fuse with sudo timed out"
                    except FileNotFoundError:
                        pass

            if mount_result is None or mount_result.returncode != 0:
                console.print("[bold red]Cannot mount ext4 partition on macOS.[/bold red]")
                if last_error:
                    console.print(f"[dim]Error: {last_error}[/dim]")
                console.print()
                console.print("[yellow]macOS cannot natively mount ext4 filesystems (used by Ubuntu/Fedora).[/yellow]")
                console.print()
                console.print("[bold]To use this feature on macOS, install ext4 support:[/bold]")
                console.print("  [cyan]brew install --cask macfuse[/cyan]")
                console.print("  [cyan]brew install gromgit/fuse/ext2fuse-mac[/cyan]")
                console.print()
                console.print("[dim]After installing macFUSE, allow the kernel extension in[/dim]")
                console.print("[dim]System Settings → Privacy & Security, then reboot.[/dim]")
                console.print()
                console.print("[dim]Or run this on a Linux machine where ext4 is natively supported.[/dim]")
                return False

            # Warn if mounted read-only
            if is_readonly:
                console.print("[bold red]ext4fuse mounted the partition as READ-ONLY.[/bold red]")
                console.print()
                console.print("[yellow]ext4fuse does not support writing files.[/yellow]")
                console.print("[yellow]To push SSH keys on macOS, you need ext2fuse (read-write support):[/yellow]")
                console.print()
                console.print("  [cyan]brew install gromgit/fuse/ext2fuse-mac[/cyan]")
                console.print()
                console.print("[dim]Or run this on a Linux machine where ext4 is natively supported.[/dim]")
                # Unmount and return
                subprocess.run(
                    ["sudo", "-S", "umount", mount_point],
                    input=f"{sudo_password}\n",
                    capture_output=True,
                    text=True,
                )
                return False
        else:
            # Linux: auto-detect filesystem type
            mount_result = subprocess.run(
                ["sudo", "-S", "mount", rootfs_partition, mount_point],
                input=f"{sudo_password}\n",
                capture_output=True,
                text=True,
            )

        if mount_result.returncode != 0:
            console.print(f"[bold red]Failed to mount: {mount_result.stderr}[/bold red]")
            return False

        try:
            # Find the authorized_keys file
            # Try common locations
            possible_paths = [
                f"{mount_point}/home/{username}/.ssh/authorized_keys",
                f"{mount_point}/root/.ssh/authorized_keys",  # CoreOS sometimes uses root
            ]

            auth_keys_path = None
            for path in possible_paths:
                check = subprocess.run(
                    ["sudo", "-S", "test", "-f", path],
                    input=f"{sudo_password}\n".encode(),
                    capture_output=True,
                )
                if check.returncode == 0:
                    auth_keys_path = path
                    break

            # If not found, try to create it
            if not auth_keys_path:
                ssh_dir = f"{mount_point}/home/{username}/.ssh"
                # Check if home directory exists
                home_check = subprocess.run(
                    ["sudo", "-S", "test", "-d", f"{mount_point}/home/{username}"],
                    input=f"{sudo_password}\n".encode(),
                    capture_output=True,
                )

                if home_check.returncode != 0:
                    # Show what's actually on the filesystem for debugging
                    console.print(f"[bold red]Home directory for {username} not found on this SD card.[/bold red]")

                    # List root contents
                    ls_root = subprocess.run(
                        ["sudo", "-S", "ls", "-la", mount_point],
                        input=f"{sudo_password}\n",
                        capture_output=True,
                        text=True,
                    )
                    if ls_root.returncode == 0:
                        console.print(f"[dim]Contents of {mount_point}:[/dim]")
                        for line in ls_root.stdout.strip().split('\n')[:10]:
                            console.print(f"[dim]  {line}[/dim]")

                    # List /home contents if it exists
                    ls_home = subprocess.run(
                        ["sudo", "-S", "ls", "-la", f"{mount_point}/home"],
                        input=f"{sudo_password}\n",
                        capture_output=True,
                        text=True,
                    )
                    if ls_home.returncode == 0:
                        console.print(f"[dim]Contents of {mount_point}/home:[/dim]")
                        for line in ls_home.stdout.strip().split('\n'):
                            console.print(f"[dim]  {line}[/dim]")
                    else:
                        console.print(f"[dim]No /home directory found[/dim]")

                    console.print()
                    console.print("[yellow]This SD card may be for a different OS or not provisioned yet.[/yellow]")
                    return False

                # Create .ssh directory
                subprocess.run(
                    ["sudo", "-S", "mkdir", "-p", ssh_dir],
                    input=f"{sudo_password}\n".encode(),
                    capture_output=True,
                )

                auth_keys_path = f"{ssh_dir}/authorized_keys"

            console.print(f"[dim]Updating: {auth_keys_path}[/dim]")

            # Read existing keys (if any)
            existing_content = ""
            read_result = subprocess.run(
                ["sudo", "-S", "cat", auth_keys_path],
                input=f"{sudo_password}\n",
                capture_output=True,
                text=True,
            )
            if read_result.returncode == 0:
                existing_content = read_result.stdout

            # Parse existing keys
            existing_key_ids = set()
            for line in existing_content.splitlines():
                key = SSHKey.parse(line)
                if key:
                    existing_key_ids.add(key.key_id)

            # Build new content with merged keys
            new_keys_added = 0
            new_content_lines = existing_content.strip().splitlines() if existing_content.strip() else []

            for key_str in ssh_keys:
                key = SSHKey.parse(key_str)
                if key and key.key_id not in existing_key_ids:
                    new_content_lines.append(key.full_key)
                    existing_key_ids.add(key.key_id)
                    new_keys_added += 1

            new_content = "\n".join(new_content_lines) + "\n"

            # Write the new content
            write_result = subprocess.run(
                ["sudo", "-S", "tee", auth_keys_path],
                input=f"{sudo_password}\n".encode() + new_content.encode(),
                capture_output=True,
            )

            if write_result.returncode != 0:
                console.print("[bold red]Failed to write authorized_keys[/bold red]")
                return False

            # Set correct permissions
            subprocess.run(
                ["sudo", "-S", "chmod", "600", auth_keys_path],
                input=f"{sudo_password}\n".encode(),
                capture_output=True,
            )

            # Set correct ownership
            subprocess.run(
                ["sudo", "-S", "chown", f"{username}:{username}", auth_keys_path],
                input=f"{sudo_password}\n".encode(),
                capture_output=True,
            )

            # Also ensure .ssh dir has correct permissions
            ssh_dir = str(Path(auth_keys_path).parent)
            subprocess.run(
                ["sudo", "-S", "chmod", "700", ssh_dir],
                input=f"{sudo_password}\n".encode(),
                capture_output=True,
            )
            subprocess.run(
                ["sudo", "-S", "chown", f"{username}:{username}", ssh_dir],
                input=f"{sudo_password}\n".encode(),
                capture_output=True,
            )

            console.print(f"[green]Added {new_keys_added} new key(s) to authorized_keys[/green]")
            if new_keys_added == 0:
                console.print("[dim]All keys were already present.[/dim]")

            return True

        finally:
            # Unmount
            console.print("[dim]Unmounting...[/dim]")
            if system == "darwin":
                # macOS: FUSE mounts require sudo to unmount
                result = subprocess.run(
                    ["sudo", "-S", "umount", mount_point],
                    input=f"{sudo_password}\n",
                    capture_output=True,
                    text=True,
                )
                if result.returncode != 0:
                    # Try diskutil as fallback with sudo (FUSE mounts require sudo)
                    subprocess.run(
                        ["sudo", "-S", "diskutil", "unmount", "force", mount_point],
                        input=f"{sudo_password}\n",
                        capture_output=True,
                        text=True,
                    )
            else:
                subprocess.run(
                    ["sudo", "-S", "umount", mount_point],
                    input=f"{sudo_password}\n".encode(),
                    capture_output=True,
                )
            subprocess.run(["sync"], capture_output=True)

    finally:
        # Clean up mount point directory
        try:
            if system == "darwin":
                # /Volumes requires sudo to remove
                subprocess.run(
                    ["sudo", "-S", "rmdir", mount_point],
                    input=f"{sudo_password}\n",
                    capture_output=True,
                    text=True,
                )
            else:
                import os
                os.rmdir(mount_point)
        except Exception:
            pass


def manage_single_cluster(cluster: ClusterConfig) -> bool:
    """Manage a single cluster. Returns True if cluster was deleted."""
    config = get_config()

    while True:
        view_cluster_details(cluster)

        console.print()
        console.print("Options:")
        console.print("  [bold yellow]e[/bold yellow] - Edit cluster settings")
        console.print("  [bold yellow]a[/bold yellow] - Add local SSH keys (auto-detect from ~/.ssh)")
        console.print("  [bold yellow]m[/bold yellow] - Manually add SSH key (paste)")
        console.print("  [bold yellow]s[/bold yellow] - Sync SSH keys across nodes (via network)")
        console.print("  [bold yellow]p[/bold yellow] - Push SSH keys to SD card (for unreachable nodes)")
        console.print("  [bold yellow]x[/bold yellow] - Export cluster config (to share with other machines)")
        console.print("  [bold yellow]r[/bold yellow] - Remove node from tracking")
        console.print("  [bold yellow]d[/bold yellow] - Delete cluster")
        console.print("  [bold yellow]b[/bold yellow] - Back")
        console.print("  [bold yellow]q[/bold yellow] - Quit piCluster")
        console.print()

        choice = Prompt.ask(
            "[bold cyan]Select option[/bold cyan]",
            choices=["e", "a", "m", "s", "p", "x", "r", "d", "b", "q"],
            default="b",
        )

        if choice == "q":
            console.print()
            console.print("[bold cyan]Goodbye![/bold cyan]")
            sys.exit(0)
        elif choice == "b":
            return False
        elif choice == "e":
            edit_cluster(cluster)
        elif choice == "a":
            add_local_keys_to_cluster(cluster, config)
        elif choice == "m":
            manually_add_ssh_key(cluster, config)
        elif choice == "s":
            sync_cluster_ssh_keys(cluster)
        elif choice == "p":
            push_keys_to_sd_card(cluster)
        elif choice == "x":
            export_cluster(cluster)
        elif choice == "r":
            remove_node_from_cluster(cluster)
        elif choice == "d":
            if delete_cluster(cluster):
                return True


def manage_clusters() -> None:
    """Manage cluster configurations."""
    config = get_config()

    while True:
        console.print()
        console.print("[bold cyan]Cluster Management[/bold cyan]")
        console.print()

        clusters = config.list_clusters()

        if clusters:
            table = Table(
                show_header=True,
                header_style="bold",
                border_style="cyan",
            )
            table.add_column("#", style="yellow", width=4)
            table.add_column("Cluster Name", style="bold white")
            table.add_column("Prefix", style="cyan")
            table.add_column("Nodes", style="green")
            table.add_column("Domain", style="dim")
            table.add_column("Unifi Group", style="dim")

            for i, cluster in enumerate(clusters, 1):
                table.add_row(
                    str(i),
                    cluster.name,
                    cluster.hostname_prefix,
                    str(len(cluster.nodes)),
                    cluster.dns_domain,
                    cluster.unifi_group or "-",
                )

            console.print(table)
            console.print()
            console.print("[dim]Enter a number to manage that cluster, or:[/dim]")
        else:
            console.print("[dim]No clusters configured.[/dim]")

        console.print()
        console.print("Options:")
        if clusters:
            console.print("  [bold yellow]1-N[/bold yellow] - Select cluster to manage")
        console.print("  [bold yellow]n[/bold yellow] - Create new cluster")
        console.print("  [bold yellow]i[/bold yellow] - Import cluster from file")
        console.print("  [bold yellow]b[/bold yellow] - Back to main menu")
        console.print("  [bold yellow]q[/bold yellow] - Quit piCluster")
        console.print()

        valid_choices = ["n", "i", "b", "q"] + [str(i) for i in range(1, len(clusters) + 1)]
        choice = Prompt.ask(
            "[bold cyan]Select option[/bold cyan]",
            choices=valid_choices,
            default="b",
        )

        if choice == "q":
            console.print()
            console.print("[bold cyan]Goodbye![/bold cyan]")
            sys.exit(0)
        elif choice == "b":
            break
        elif choice == "n":
            create_new_cluster()
        elif choice == "i":
            import_cluster(config)
        elif choice.isdigit():
            cluster_idx = int(choice) - 1
            if 0 <= cluster_idx < len(clusters):
                manage_single_cluster(clusters[cluster_idx])


def list_nodes() -> None:
    """List all provisioned nodes across clusters."""
    config = get_config()
    clusters = config.list_clusters()

    console.print()
    console.print("[bold cyan]Provisioned Nodes[/bold cyan]")
    console.print()

    if not clusters:
        console.print("[dim]No clusters configured.[/dim]")
        return

    total_nodes = 0
    for cluster in clusters:
        node_hostnames = cluster.get_node_hostnames()
        if node_hostnames:
            console.print(f"[bold]{cluster.name}[/bold] ({cluster.hostname_prefix})")

            table = Table(
                show_header=True,
                header_style="bold",
                border_style="dim",
                padding=(0, 2),
            )
            table.add_column("Hostname", style="cyan")
            table.add_column("OS", style="magenta")
            table.add_column("FQDN", style="dim")

            for node in sorted(node_hostnames):
                os_type = cluster.get_node_os(node)
                table.add_row(node, os_type.display_name(), f"{node}.{cluster.dns_domain}")
                total_nodes += 1

            console.print(table)
            console.print()
        else:
            console.print(f"[bold]{cluster.name}[/bold]: [dim]No nodes provisioned[/dim]")
            console.print()

    console.print(f"[dim]Total nodes: {total_nodes}[/dim]")


def build_connectivity_table(cluster_name: str, results: list, show_title: bool = True) -> tuple[Table, int]:
    """Build a connectivity results table.

    Args:
        cluster_name: Name of the cluster
        results: List of NodeStatus results
        show_title: Whether to show the table title

    Returns:
        Tuple of (table, online_count)
    """
    title = f"[bold]Connectivity Results: {cluster_name}[/bold]" if show_title else None

    table = Table(
        title=title,
        show_header=True,
        header_style="bold",
        border_style="cyan",
        row_styles=["on black", "on grey23"],
    )
    table.add_column("Hostname", style="bold white")
    table.add_column("IP Address", style="cyan")
    table.add_column("DNS", width=5)
    table.add_column("Ping", width=5)
    table.add_column("Latency", width=10)
    table.add_column("SSH", width=5)
    table.add_column("Status")

    online_count = 0
    for status in results:
        dns = "[bold green]OK[/bold green]" if status.dns_resolved else "[bold red]FAIL[/bold red]"
        ping = "[bold green]OK[/bold green]" if status.ping_ok else "[bold red]FAIL[/bold red]"
        latency = f"[green]{status.ping_latency_ms:.1f}ms[/green]" if status.ping_latency_ms else "[dim]-[/dim]"
        ssh = "[bold green]OK[/bold green]" if status.ssh_port_open else "[bold red]FAIL[/bold red]"
        ip = status.ip_address or "[dim]-[/dim]"

        if status.ping_ok and status.ssh_port_open:
            overall = "[bold green]ONLINE[/bold green]"
            online_count += 1
        elif status.ping_ok:
            overall = "[bold yellow]PARTIAL[/bold yellow]"
        elif status.dns_resolved:
            overall = "[bold red]UNREACHABLE[/bold red]"
        else:
            overall = "[bold red]OFFLINE[/bold red]"

        table.add_row(
            status.hostname,
            ip,
            dns,
            ping,
            latency,
            ssh,
            overall,
        )

    return table, online_count


def build_status_legend() -> Text:
    """Build a legend explaining the status values."""
    legend = Text()
    legend.append("Status: ", style="bold dim")
    legend.append("ONLINE", style="bold green")
    legend.append("=DNS+Ping+SSH  ", style="dim")
    legend.append("PARTIAL", style="bold yellow")
    legend.append("=DNS+Ping  ", style="dim")
    legend.append("UNREACHABLE", style="bold red")
    legend.append("=DNS only  ", style="dim")
    legend.append("OFFLINE", style="bold red")
    legend.append("=No DNS", style="dim")
    return legend


def run_live_connectivity(cluster: ClusterConfig, interval: int = 5) -> None:
    """Run live connectivity monitoring.

    Args:
        cluster: Cluster to monitor
        interval: Refresh interval in seconds
    """
    import signal
    import threading
    import time

    from rich.console import Group
    from rich.text import Text

    console.print()
    console.print(f"[bold cyan]Live Connectivity Monitor: {cluster.name}[/bold cyan]")
    console.print(f"[dim]Refreshing every {interval} seconds. Press Ctrl+C to stop.[/dim]")
    console.print()

    # Shared state for background connectivity checks
    check_state: dict = {
        "results": None,
        "last_update": None,
        "stop": False,
    }

    # Flag to track if we should stop
    stop_requested = False

    def signal_handler(signum: int, frame: object) -> None:
        """Handle SIGINT gracefully."""
        nonlocal stop_requested
        stop_requested = True

    def run_checks() -> None:
        """Run connectivity checks in background thread."""
        while not check_state["stop"]:
            try:
                results = check_cluster_connectivity(
                    cluster.get_node_hostnames(), cluster.dns_domain
                )
                check_state["results"] = results
                check_state["last_update"] = datetime.now()
            except Exception:
                pass  # Keep previous results on error

            # Wait for next check interval (in small increments for responsive stop)
            for _ in range(interval * 10):
                if check_state["stop"]:
                    break
                time.sleep(0.1)

    # Start background check thread
    check_thread = threading.Thread(target=run_checks, daemon=True)
    check_thread.start()

    # Set up signal handler for graceful shutdown
    original_handler = signal.signal(signal.SIGINT, signal_handler)

    try:
        with Live(console=console, refresh_per_second=4, transient=True) as live:
            while not stop_requested:
                results = check_state["results"]
                last_update = check_state["last_update"]

                if results is None:
                    # Still waiting for first results
                    summary = Text()
                    summary.append("Checking connectivity...", style="bold cyan")
                    live.update(summary)
                else:
                    # Build display
                    table, online_count = build_connectivity_table(cluster.name, results)
                    legend = build_status_legend()

                    summary = Text()
                    summary.append(f"Summary: {online_count}/{len(results)} nodes online", style="bold")
                    if last_update:
                        summary.append(f"  |  Last update: {last_update.strftime('%H:%M:%S')}", style="dim")
                    summary.append(f"  |  Press Ctrl+C to stop", style="dim")

                    display = Group(table, Text(""), legend, Text(""), summary)
                    live.update(display)

                time.sleep(0.1)

    except Exception:
        # Catch any exception during Live display (including keyboard interrupt edge cases)
        pass
    finally:
        # Restore original signal handler before cleanup
        signal.signal(signal.SIGINT, original_handler)
        # Signal thread to stop
        check_state["stop"] = True
        # Give the thread a moment to stop
        check_thread.join(timeout=0.5)
        # Print message
        print()  # Raw print for clean newline
        console.print("[yellow]Live monitoring stopped.[/yellow]")
        console.print()


def test_connectivity() -> None:
    """Test connectivity to nodes in a cluster."""
    config = get_config()
    clusters = config.list_clusters()

    console.print()
    console.print("[bold cyan]Test Cluster Connectivity[/bold cyan]")
    console.print()

    if not clusters:
        console.print("[yellow]No clusters configured.[/yellow]")
        return

    # Select cluster
    if len(clusters) == 1:
        cluster = clusters[0]
        console.print(f"Using cluster: [bold]{cluster.name}[/bold]")
    else:
        table = Table(show_header=True, header_style="bold", border_style="cyan")
        table.add_column("#", style="yellow", width=4)
        table.add_column("Cluster", style="bold white")
        table.add_column("Nodes", style="cyan")
        table.add_column("Domain", style="dim")

        for i, c in enumerate(clusters, 1):
            table.add_row(str(i), c.name, str(len(c.nodes)), c.dns_domain)

        table.add_row("c", "[dim]Cancel[/dim]", "", "")
        console.print(table)
        console.print()

        choices = ["c"] + [str(i) for i in range(1, len(clusters) + 1)]
        choice = Prompt.ask("Select cluster", choices=choices, default="1")

        if choice.lower() == "c":
            return

        cluster = clusters[int(choice) - 1]

    if not cluster.nodes:
        console.print(f"[yellow]No nodes in cluster '{cluster.name}'.[/yellow]")
        return

    # Ask for test mode
    console.print()
    console.print("Test mode:")
    console.print("  [bold yellow]1[/bold yellow] - Single test")
    console.print("  [bold yellow]2[/bold yellow] - Live monitoring (real-time updates)")
    console.print()

    mode = Prompt.ask("Select mode", choices=["1", "2"], default="1")

    if mode == "2":
        interval = Prompt.ask("Refresh interval (seconds)", default="5")
        try:
            interval_secs = int(interval)
            if interval_secs < 1:
                interval_secs = 5
        except ValueError:
            interval_secs = 5

        run_live_connectivity(cluster, interval_secs)
        return

    # Single test mode with refresh option
    while True:
        console.print()
        node_hostnames = cluster.get_node_hostnames()
        console.print(f"[dim]Testing connectivity to {len(node_hostnames)} nodes in {cluster.name}...[/dim]")
        console.print()

        # Run connectivity checks
        results = check_cluster_connectivity(node_hostnames, cluster.dns_domain)

        # Display results
        table, online_count = build_connectivity_table(cluster.name, results)

        console.print(table)
        console.print()
        console.print(build_status_legend())
        console.print()
        console.print(f"[bold]Summary:[/bold] {online_count}/{len(results)} nodes online")

        if online_count == len(results):
            console.print("[bold green]All nodes are reachable![/bold green]")
        elif online_count == 0:
            console.print("[bold red]No nodes are reachable.[/bold red]")
            console.print("[dim]Check that nodes are powered on and connected to the network.[/dim]")

        # Refresh option
        console.print()
        console.print("Options:")
        console.print("  [bold yellow]r[/bold yellow] - Refresh")
        console.print("  [bold yellow]l[/bold yellow] - Switch to live monitoring")
        console.print("  [bold yellow]b[/bold yellow] - Back")
        console.print("  [bold yellow]q[/bold yellow] - Quit piCluster")
        console.print()

        action = Prompt.ask("Select option", choices=["r", "l", "b", "q"], default="b")

        if action == "q":
            console.print()
            console.print("[bold cyan]Goodbye![/bold cyan]")
            sys.exit(0)
        elif action == "b":
            break
        elif action == "l":
            interval = Prompt.ask("Refresh interval (seconds)", default="5")
            try:
                interval_secs = int(interval)
                if interval_secs < 1:
                    interval_secs = 5
            except ValueError:
                interval_secs = 5

            run_live_connectivity(cluster, interval_secs)
            break


def power_management() -> None:
    """Manage power state of cluster nodes."""
    config = get_config()
    clusters = config.list_clusters()

    console.print()
    console.print("[bold cyan]Power Management[/bold cyan]")
    console.print()

    if not clusters:
        console.print("[yellow]No clusters configured.[/yellow]")
        return

    # Select cluster
    if len(clusters) == 1:
        cluster = clusters[0]
        console.print(f"Using cluster: [bold]{cluster.name}[/bold]")
    else:
        table = Table(show_header=True, header_style="bold", border_style="cyan")
        table.add_column("#", style="yellow", width=4)
        table.add_column("Cluster", style="bold white")
        table.add_column("Nodes", style="cyan")

        for i, c in enumerate(clusters, 1):
            table.add_row(str(i), c.name, str(len(c.nodes)))

        table.add_row("c", "[dim]Cancel[/dim]", "")
        console.print(table)
        console.print()

        choices = ["c"] + [str(i) for i in range(1, len(clusters) + 1)]
        choice = Prompt.ask("Select cluster", choices=choices, default="1")

        if choice.lower() == "c":
            return

        cluster = clusters[int(choice) - 1]

    if not cluster.nodes:
        console.print(f"[yellow]No nodes in cluster '{cluster.name}'.[/yellow]")
        return

    # Validate cluster has username for SSH
    if not cluster.username:
        console.print()
        console.print("[yellow]This cluster doesn't have a username configured.[/yellow]")
        cluster.username = select_username()
        config.save()
    else:
        console.print()
        console.print(f"Username: [cyan]{cluster.username}[/cyan]")
        if Confirm.ask("Change username for this session?", default=False):
            cluster.username = select_username()
            if Confirm.ask("Save as default for this cluster?", default=False):
                config.save()

    # Select action
    console.print()
    console.print("Action:")
    console.print("  [bold yellow]s[/bold yellow] - Shutdown node")
    console.print("  [bold yellow]r[/bold yellow] - Reboot node")
    console.print("  [bold yellow]b[/bold yellow] - Back")
    console.print("  [bold yellow]q[/bold yellow] - Quit piCluster")
    console.print()

    action = Prompt.ask("Select action", choices=["s", "r", "b", "q"], default="b")

    if action == "q":
        console.print()
        console.print("[bold cyan]Goodbye![/bold cyan]")
        sys.exit(0)
    elif action == "b":
        return

    is_reboot = action == "r"
    action_name = "reboot" if is_reboot else "shutdown"

    # Select node(s)
    console.print()
    console.print(f"[bold]Select node to {action_name}:[/bold]")

    nodes_table = Table(show_header=True, header_style="bold", border_style="cyan")
    nodes_table.add_column("#", style="yellow", width=4)
    nodes_table.add_column("Hostname", style="cyan")
    nodes_table.add_column("FQDN", style="dim")

    # Build a mapping of node number -> hostname
    # Extract the number suffix from each hostname (e.g., pi-node-00 -> 0)
    sorted_nodes = sorted(cluster.get_node_hostnames())
    node_number_map: dict[str, str] = {}  # number string -> hostname

    for node in sorted_nodes:
        # Extract the number suffix (e.g., "pi-node-00" -> "00" -> "0")
        parts = node.rsplit("-", 1)
        if len(parts) == 2 and parts[1].isdigit():
            node_num = str(int(parts[1]))  # "00" -> "0", "07" -> "7"
            node_number_map[node_num] = node
            nodes_table.add_row(node_num, node, f"{node}.{cluster.dns_domain}")
        else:
            # Fallback: use index if hostname doesn't follow pattern
            idx = str(sorted_nodes.index(node))
            node_number_map[idx] = node
            nodes_table.add_row(idx, node, f"{node}.{cluster.dns_domain}")

    nodes_table.add_row("a", "[bold]All nodes[/bold]", "")
    nodes_table.add_row("c", "[dim]Cancel[/dim]", "")
    console.print(nodes_table)
    console.print()

    node_choices = ["c", "a"] + list(node_number_map.keys())
    node_choice = Prompt.ask("Select node", choices=node_choices)

    if node_choice == "c":
        return

    # Determine which nodes to act on
    if node_choice == "a":
        selected_nodes = sorted_nodes
    else:
        selected_nodes = [node_number_map[node_choice]]

    # Confirmation
    console.print()
    if len(selected_nodes) == 1:
        console.print(f"[bold yellow]Warning:[/bold yellow] This will {action_name} [bold]{selected_nodes[0]}[/bold]")
    else:
        console.print(f"[bold yellow]Warning:[/bold yellow] This will {action_name} [bold]{len(selected_nodes)} nodes[/bold]:")
        for node in selected_nodes:
            console.print(f"  • {node}")

    console.print()
    if not Confirm.ask(f"Proceed with {action_name}?", default=False):
        console.print("[yellow]Cancelled.[/yellow]")
        return

    # Execute shutdown/reboot
    console.print()
    if len(selected_nodes) == 1:
        # Single node - run directly
        node = selected_nodes[0]
        console.print(f"[dim]Sending {action_name} command to {node}...[/dim]")
        result = shutdown_node(node, cluster.dns_domain, username=cluster.username, reboot=is_reboot)
        if result.success:
            console.print(f"[green]{result.message}[/green]")
        else:
            console.print(f"[red]{result.message}[/red]")
    else:
        # Multiple nodes - run in parallel so all get the command
        console.print(f"[dim]Sending {action_name} command to {len(selected_nodes)} nodes in parallel...[/dim]")
        results = shutdown_multiple_nodes(
            selected_nodes, cluster.dns_domain, username=cluster.username, reboot=is_reboot
        )
        for result in results:
            if result.success:
                console.print(f"[green]{result.message}[/green]")
            else:
                console.print(f"[red]{result.message}[/red]")

    console.print()
    if is_reboot:
        console.print("[dim]Nodes will be back online in 1-2 minutes.[/dim]")
    else:
        console.print("[dim]Nodes are shutting down. Safe to perform hardware maintenance.[/dim]")


def rebuild_node() -> None:
    """Rebuild an existing node with a different OS."""
    console.print()
    console.print(Panel(
        "[bold]Node Rebuild Wizard[/bold]\n\n"
        "This wizard allows you to reinstall an existing node with a different OS.\n"
        "The hostname and cluster settings will be preserved.",
        title="[cyan]Rebuild Node[/cyan]",
        border_style="cyan",
    ))
    console.print()

    config = get_config()
    clusters = config.list_clusters()

    if not clusters:
        console.print("[yellow]No clusters configured. Create a cluster first.[/yellow]")
        return

    # Select cluster
    console.print("[bold cyan]Step 1: Select Cluster[/bold cyan]")
    if len(clusters) == 1:
        cluster = clusters[0]
        console.print(f"Using cluster: [bold]{cluster.name}[/bold]")
    else:
        table = Table(show_header=True, header_style="bold", border_style="cyan")
        table.add_column("#", style="yellow", width=4)
        table.add_column("Cluster", style="bold white")
        table.add_column("Nodes", style="cyan")

        for i, c in enumerate(clusters, 1):
            table.add_row(str(i), c.name, str(len(c.get_node_hostnames())))

        table.add_row("c", "[dim]Cancel[/dim]", "")
        console.print(table)
        console.print()

        choices = ["c"] + [str(i) for i in range(1, len(clusters) + 1)]
        choice = Prompt.ask("Select cluster", choices=choices, default="1")

        if choice.lower() == "c":
            return

        cluster = clusters[int(choice) - 1]

    node_hostnames = cluster.get_node_hostnames()
    if not node_hostnames:
        console.print(f"[yellow]No nodes in cluster '{cluster.name}'.[/yellow]")
        return

    # Validate cluster has required settings (dns_domain, username, ssh_keys)
    config = get_config()
    if not cluster.dns_domain:
        console.print()
        console.print("[yellow]This cluster doesn't have a DNS domain configured.[/yellow]")
        cluster.dns_domain = select_domain()
        config.save()

    if not cluster.username:
        console.print()
        console.print("[yellow]This cluster doesn't have a username configured.[/yellow]")
        cluster.username = select_username()
        config.save()
    else:
        console.print()
        console.print(f"Username: [cyan]{cluster.username}[/cyan]")
        if Confirm.ask("Change username for this session?", default=False):
            cluster.username = select_username()
            if Confirm.ask("Save as default for this cluster?", default=False):
                config.save()

    if not cluster.ssh_keys:
        console.print()
        console.print("[yellow]This cluster doesn't have SSH keys configured.[/yellow]")
        cluster.ssh_keys = select_ssh_keys()
        config.save()
    else:
        # Show current SSH keys and offer to change them
        console.print()
        console.print(f"SSH Keys: [cyan]{len(cluster.ssh_keys)} key(s) configured[/cyan]")
        for key in cluster.ssh_keys:
            parts = key.split(None, 2)
            key_type = parts[0] if parts else "unknown"
            comment = parts[2] if len(parts) > 2 else "[no comment]"
            if len(comment) > 40:
                comment = comment[:37] + "..."
            console.print(f"  [dim]• {key_type}: {comment}[/dim]")
        if Confirm.ask("Add SSH keys for this session?", default=False):
            new_keys = select_ssh_keys()
            # Merge new keys with existing, deduplicating by key content
            existing_set = set(cluster.ssh_keys)
            added_count = 0
            for key in new_keys:
                if key not in existing_set:
                    cluster.ssh_keys.append(key)
                    existing_set.add(key)
                    added_count += 1
            if added_count > 0:
                console.print(f"[green]Added {added_count} new key(s). Total: {len(cluster.ssh_keys)} key(s)[/green]")
                if Confirm.ask("Save as default for this cluster?", default=False):
                    config.save()
            else:
                console.print("[dim]No new keys added (all already present).[/dim]")

    # Select node to rebuild
    console.print()
    console.print("[bold cyan]Step 2: Select Node to Rebuild[/bold cyan]")

    nodes_table = Table(show_header=True, header_style="bold", border_style="cyan")
    nodes_table.add_column("#", style="yellow", width=4)
    nodes_table.add_column("Hostname", style="cyan")
    nodes_table.add_column("Current OS", style="magenta")
    nodes_table.add_column("FQDN", style="dim")

    sorted_nodes = sorted(node_hostnames)
    node_number_map: dict[str, str] = {}

    for node in sorted_nodes:
        os_type = cluster.get_node_os(node)
        parts = node.rsplit("-", 1)
        if len(parts) == 2 and parts[1].isdigit():
            node_num = str(int(parts[1]))
            node_number_map[node_num] = node
            nodes_table.add_row(node_num, node, os_type.display_name(), f"{node}.{cluster.dns_domain}")
        else:
            idx = str(sorted_nodes.index(node))
            node_number_map[idx] = node
            nodes_table.add_row(idx, node, os_type.display_name(), f"{node}.{cluster.dns_domain}")

    nodes_table.add_row("c", "[dim]Cancel[/dim]", "", "")
    console.print(nodes_table)
    console.print()

    node_choices = ["c"] + list(node_number_map.keys())
    node_choice = Prompt.ask("Select node", choices=node_choices)

    if node_choice == "c":
        return

    hostname = node_number_map[node_choice]
    current_os = cluster.get_node_os(hostname)

    console.print()
    console.print(f"Selected: [bold]{hostname}[/bold] (currently {current_os.display_name()})")

    # Select new OS
    console.print()
    console.print("[bold cyan]Step 3: Select New Operating System[/bold cyan]")
    new_os = select_os()

    if new_os == current_os:
        console.print(f"[yellow]Node is already running {new_os.display_name()}.[/yellow]")
        if not Confirm.ask("Reinstall anyway?", default=False):
            return

    # From here, reuse the provisioning logic
    console.print()
    console.print("[bold cyan]Step 4: Authentication[/bold cyan]")
    sudo_password = getpass.getpass("Enter sudo password: ")

    import subprocess
    proc = subprocess.run(
        ["sudo", "-S", "-v"],
        input=f"{sudo_password}\n",
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        console.print("[bold red]Invalid sudo password![/bold red]")
        return

    console.print("[green]Authentication successful.[/green]")

    # Container runtime check for CoreOS or version selection for Ubuntu
    container_runtime = None
    ubuntu_version: UbuntuVersion | None = None
    step_num = 5

    if new_os == OSType.COREOS:
        console.print()
        console.print(f"[bold cyan]Step {step_num}: Container Runtime[/bold cyan]")
        container_runtime = select_container_runtime()
        if container_runtime is None:
            console.print("[yellow]Rebuild cancelled - no container runtime available.[/yellow]")
            return
        step_num += 1
    else:
        # Ubuntu - select version
        console.print()
        console.print(f"[bold cyan]Step {step_num}: Ubuntu Version[/bold cyan]")
        ubuntu_version = select_ubuntu_version()
        if ubuntu_version is None:
            console.print("[yellow]Rebuild cancelled.[/yellow]")
            return
        step_num += 1

    # Device selection
    console.print()
    console.print(f"[bold cyan]Step {step_num}: Device Selection[/bold cyan]")
    device = select_device(sudo_password)
    if device is None:
        console.print("[yellow]Rebuild cancelled.[/yellow]")
        return

    # Confirmation
    console.print()
    step_num += 1
    console.print(f"[bold cyan]Step {step_num}: Confirmation[/bold cyan]")

    summary_table = Table(show_header=False, box=None, padding=(0, 2))
    summary_table.add_column("Field", style="cyan")
    summary_table.add_column("Value", style="bold white")

    summary_table.add_row("Operation", "[yellow]Rebuild[/yellow]")
    summary_table.add_row("Cluster", cluster.name)
    summary_table.add_row("Hostname", hostname)
    summary_table.add_row("Username", cluster.username)
    summary_table.add_row("SSH Keys", f"{len(cluster.ssh_keys)} key(s)")
    summary_table.add_row("Previous OS", current_os.display_name())
    summary_table.add_row("New OS", new_os.display_name())
    if ubuntu_version:
        summary_table.add_row("Ubuntu Version", ubuntu_version.version)
    summary_table.add_row("Target Device", device)
    if container_runtime:
        summary_table.add_row("Container Runtime", container_runtime.capitalize())

    console.print(Panel(summary_table, title="[bold]Rebuild Summary[/bold]", border_style="yellow"))
    console.print()

    if not Confirm.ask("[bold]Proceed with rebuild?[/bold]", default=False):
        console.print("[yellow]Rebuild cancelled.[/yellow]")
        return

    # Execute rebuild (same as provisioning but updates OS)
    console.print()
    step_num += 1
    console.print(f"[bold cyan]Step {step_num}: Rebuilding[/bold cyan]")
    console.print()

    config_path = None
    install_success = False
    install_message = ""
    firmware_success = True
    firmware_message = "Firmware included in image"

    if new_os == OSType.COREOS:
        ignition_dir = config.data_dir / "ignition"
        ignition_dir.mkdir(parents=True, exist_ok=True)

        console.print("[dim]Generating Ignition configuration...[/dim]")
        config_path = generate_and_save_ignition(
            hostname, ignition_dir, username=cluster.username, ssh_keys=cluster.ssh_keys
        )
        console.print(f"[green]Ignition config saved to: {config_path}[/green]")

        console.print()
        console.print(f"[dim]Installing Fedora CoreOS via {container_runtime}...[/dim]")
        install_result = run_coreos_installer(device, config_path, sudo_password, ignition_dir, container_runtime)
        install_success = install_result.success
        install_message = install_result.message

        if install_success:
            console.print(f"[green]{install_message}[/green]")
        else:
            console.print(f"[red]{install_message}[/red]")

        if requires_firmware_install(new_os):
            console.print()
            console.print("[dim]Installing UEFI firmware...[/dim]")
            firmware_result = install_uefi_firmware(device, sudo_password)
            firmware_success = firmware_result.success
            firmware_message = firmware_result.message

            if firmware_success:
                console.print(f"[green]{firmware_message}[/green]")
            else:
                console.print(f"[red]{firmware_message}[/red]")
    else:
        def progress_callback(msg: str) -> None:
            console.print(f"[dim]{msg}[/dim]")

        version_str = f" {ubuntu_version.version}" if ubuntu_version else ""
        console.print(f"[dim]Installing Ubuntu Server{version_str}...[/dim]")
        install_result = run_ubuntu_installer(
            device, hostname, sudo_password, progress_callback, console, ubuntu_version,
            username=cluster.username, ssh_keys=cluster.ssh_keys
        )
        install_success = install_result.success
        install_message = install_result.message
        config_path = config.data_dir / "cloudinit" / f"user-data-{hostname}"

        if install_success:
            console.print(f"[green]{install_message}[/green]")
        else:
            console.print(f"[red]{install_message}[/red]")

    # Update node OS type
    overall_success = install_success and firmware_success
    if overall_success:
        cluster.update_node_os(hostname, new_os)
        config.save()
        console.print()
        console.print(f"[bold green]Node {hostname} rebuilt successfully with {new_os.display_name()}![/bold green]")

    # Offer to eject
    if overall_success:
        console.print()
        if Confirm.ask(f"[bold cyan]Safely eject {device}?[/bold cyan]", default=True):
            console.print("[dim]Ejecting device...[/dim]")
            eject_result = safely_eject_device(device, sudo_password)
            if eject_result.success:
                console.print(f"[bold green]{eject_result.message}[/bold green]")
            else:
                console.print(f"[yellow]{eject_result.message}[/yellow]")


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    """Launch the interactive piCluster provisioning tool."""
    if ctx.invoked_subcommand is not None:
        return

    show_banner()

    while True:
        try:
            choice = show_main_menu()

            if choice == "1":
                provision_node()
            elif choice == "2":
                rebuild_node()
            elif choice == "3":
                manage_clusters()
            elif choice == "4":
                list_nodes()
            elif choice == "5":
                test_connectivity()
            elif choice == "6":
                power_management()
            elif choice == "7":
                console.print()
                console.print("[bold cyan]Goodbye![/bold cyan]")
                sys.exit(0)

            console.print()
            if not Confirm.ask("Return to main menu?", default=True):
                console.print()
                console.print("[bold cyan]Goodbye![/bold cyan]")
                sys.exit(0)

        except KeyboardInterrupt:
            # Ctrl+C pressed - ask if user wants to exit
            print()  # Use raw print for immediate newline
            print()
            try:
                if Confirm.ask("[yellow]Exit piCluster?[/yellow]", default=False):
                    console.print()
                    console.print("[bold cyan]Goodbye![/bold cyan]")
                    sys.exit(0)
            except KeyboardInterrupt:
                # Another Ctrl+C during the prompt - just continue to main menu
                print()
            # Otherwise continue to main menu


@app.command()
def version() -> None:
    """Show version information."""
    console.print(f"piCluster version {__version__}")


if __name__ == "__main__":
    app()
