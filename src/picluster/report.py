# SPDX-License-Identifier: AGPL-3.0-or-later
"""Completion report generation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table


@dataclass
class ProvisioningReport:
    """Report of a node provisioning operation."""

    hostname: str
    cluster_name: str
    device: str
    ignition_path: Path
    coreos_installed: bool
    coreos_message: str
    firmware_installed: bool
    firmware_message: str
    dns_domain: str
    timestamp: datetime
    username: str = ""

    @property
    def success(self) -> bool:
        """Check if provisioning was fully successful."""
        return self.coreos_installed and self.firmware_installed

    @property
    def fqdn(self) -> str:
        """Get the fully qualified domain name."""
        return f"{self.hostname}.{self.dns_domain}"


def display_report(report: ProvisioningReport, console: Console | None = None) -> None:
    """Display a provisioning report to the console.

    Args:
        report: The provisioning report to display
        console: Rich console instance (creates one if not provided)
    """
    if console is None:
        console = Console()

    # Status indicator
    if report.success:
        status = "[bold green]SUCCESS[/bold green]"
        border_style = "green"
    else:
        status = "[bold red]FAILED[/bold red]"
        border_style = "red"

    # Build the report table
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("Field", style="cyan")
    table.add_column("Value")

    table.add_row("Status", status)
    table.add_row("Timestamp", report.timestamp.strftime("%Y-%m-%d %H:%M:%S"))
    table.add_row("", "")
    table.add_row("Cluster", report.cluster_name)
    table.add_row("Hostname", report.hostname)
    table.add_row("FQDN", report.fqdn)
    table.add_row("Device", report.device)
    table.add_row("", "")

    # CoreOS installation status
    coreos_status = "[green]Installed[/green]" if report.coreos_installed else "[red]Failed[/red]"
    table.add_row("CoreOS", coreos_status)
    if not report.coreos_installed:
        table.add_row("", f"[dim]{report.coreos_message}[/dim]")

    # Firmware status
    fw_status = "[green]Installed[/green]" if report.firmware_installed else "[red]Failed[/red]"
    table.add_row("UEFI Firmware", fw_status)
    if not report.firmware_installed:
        table.add_row("", f"[dim]{report.firmware_message}[/dim]")

    table.add_row("", "")
    table.add_row("Ignition Config", str(report.ignition_path))

    # Wrap in a panel
    panel = Panel(
        table,
        title=f"[bold]Provisioning Report: {report.hostname}[/bold]",
        border_style=border_style,
        padding=(1, 2),
    )

    console.print()
    console.print(panel)

    # Next steps
    if report.success:
        console.print()
        console.print("[bold cyan]Next Steps:[/bold cyan]")
        console.print("  1. Safely eject the SSD from your Linux machine")
        console.print("  2. Connect the SSD to the Raspberry Pi 4 (USB 3.0 port)")
        console.print("  3. Power on the Pi and wait for boot to complete")
        console.print(f"  4. SSH into the node: [bold]ssh {report.username}@{report.hostname}[/bold]")
        console.print()
        console.print("[dim]Note: You may need to check your router/DHCP server for the IP address[/dim]")
    else:
        console.print()
        console.print("[bold yellow]Troubleshooting:[/bold yellow]")
        if not report.coreos_installed:
            console.print("  - Ensure Docker is installed and running")
            console.print("  - Verify the target device is correct and not mounted")
            console.print("  - Check that you have sufficient permissions")
        if not report.firmware_installed:
            console.print("  - Ensure the EFI partition was created during CoreOS install")
            console.print("  - Check network connectivity for firmware download")


def save_report(report: ProvisioningReport, output_dir: Path) -> Path:
    """Save a provisioning report to a file.

    Args:
        report: The provisioning report to save
        output_dir: Directory to save the report in

    Returns:
        Path to the saved report file
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp_str = report.timestamp.strftime("%Y%m%d_%H%M%S")
    filename = f"report-{report.hostname}-{timestamp_str}.txt"
    output_path = output_dir / filename

    status = "SUCCESS" if report.success else "FAILED"

    content = f"""Provisioning Report: {report.hostname}
{'=' * 50}

Status: {status}
Timestamp: {report.timestamp.strftime("%Y-%m-%d %H:%M:%S")}

Cluster: {report.cluster_name}
Hostname: {report.hostname}
FQDN: {report.fqdn}
Device: {report.device}

CoreOS Installation: {"Installed" if report.coreos_installed else "Failed"}
{f"  Error: {report.coreos_message}" if not report.coreos_installed else ""}

UEFI Firmware: {"Installed" if report.firmware_installed else "Failed"}
{f"  Error: {report.firmware_message}" if not report.firmware_installed else ""}

Ignition Config: {report.ignition_path}
"""

    with open(output_path, "w") as f:
        f.write(content)

    return output_path
