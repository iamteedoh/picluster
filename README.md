# piCluster

[![CI](https://github.com/iamteedoh/picluster/actions/workflows/ci.yml/badge.svg)](https://github.com/iamteedoh/picluster/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)
[![GitHub Sponsors](https://img.shields.io/badge/GitHub%20Sponsors-%E2%9D%A4-ea4aaa?logo=githubsponsors)](https://github.com/sponsors/iamteedoh)
[![Patreon](https://img.shields.io/badge/Patreon-support-f96854?logo=patreon)](https://patreon.com/iamteedoh)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/iamteedoh)

> [!IMPORTANT]
> **Contribution & Maintenance Policy:** This project is solo-maintained on a best-effort basis.
> - **Bug fixes only:** Pull requests are only accepted for bugs that have a **confirmed** GitHub Issue first.
> - **Feature requests:** Share ideas in [GitHub Discussions (Ideas)](https://github.com/iamteedoh/picluster/discussions/categories/ideas) — unsolicited feature PRs will be closed without review.
> - **Want custom features?** Forking under the AGPLv3 license is welcomed and encouraged (forks are self-supported).
>
> Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening an issue or pull request.

A CLI tool to automate Raspberry Pi 4 cluster node provisioning with **Fedora CoreOS** or **Ubuntu Server 24.04 LTS**.

---

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [Usage Guide](#usage-guide)
  - [Main Menu](#main-menu)
  - [1. Provision New Node](#1-provision-new-node)
  - [2. Rebuild Node](#2-rebuild-node)
  - [3. Manage Clusters](#3-manage-clusters)
  - [4. List Nodes](#4-list-nodes)
  - [5. Test Connectivity](#5-test-connectivity)
  - [6. Power Management](#6-power-management)
- [SSH Key Management](#ssh-key-management)
  - [Overview](#ssh-key-management-overview)
  - [Add Local SSH Keys](#add-local-ssh-keys-a)
  - [Manually Add SSH Key](#manually-add-ssh-key-m)
  - [Sync SSH Keys](#sync-ssh-keys-s)
  - [Push Keys to SD Card](#push-keys-to-sd-card-p)
  - [Export Cluster](#export-cluster-x)
  - [Import Cluster](#import-cluster-i)
  - [Multi-Machine Workflow](#multi-machine-workflow)
- [Configuration](#configuration)
  - [Directory Structure](#directory-structure)
  - [Cluster Configuration File](#cluster-configuration-file)
- [OS-Specific Details](#os-specific-details)
  - [Ubuntu Server 24.04 LTS](#ubuntu-server-2404-lts)
  - [Fedora CoreOS](#fedora-coreos)
- [OLED Display Support](#oled-display-support)
- [Architecture](#architecture)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [License](#license)
- [Contributing](#contributing)
- [Security](#security)

---

## Overview

**piCluster** simplifies the process of provisioning Raspberry Pi 4 nodes for cluster deployments. Whether you're building a Kubernetes cluster, a home lab, or a distributed computing environment, piCluster automates:

- OS image downloading and caching
- Disk flashing with proper configurations
- Cloud-init/Ignition configuration generation
- SSH key deployment and synchronization
- OLED display setup (for UCTRONICS Pi Rack)
- Cluster node tracking and management
- Network connectivity testing
- Remote power management

---

## Features

| Feature | Description |
|---------|-------------|
| **Dual OS Support** | Choose between Fedora CoreOS or Ubuntu Server per node |
| **Automatic Hostname Management** | Sequential hostname generation (node-00, node-01, etc.) |
| **Image Caching** | Ubuntu images cached locally for faster re-provisioning |
| **Version Selection** | Check online for newer Ubuntu versions before provisioning |
| **OLED Display Integration** | Auto-configure UCTRONICS I2C OLED panels on Ubuntu |
| **Cluster Tracking** | Manage multiple clusters with persistent configuration |
| **SSH Key Management** | Sync keys across nodes, add local keys, export/import between machines |
| **Multi-Machine Support** | Share cluster configs between provisioning machines |
| **Connectivity Testing** | DNS, ping, and SSH port verification with live monitoring |
| **Power Management** | Remote shutdown/reboot via SSH |
| **Safe Device Handling** | System disk protection and safe eject |
| **Rich CLI Interface** | Beautiful terminal UI with color-coded tables and status indicators |

---

## Prerequisites

### Supported Platforms

| Platform | Status |
|----------|--------|
| **Linux (x86_64)** | Full support |
| **macOS (Apple Silicon)** | Full support |
| **macOS (Intel)** | Full support |

### Required Software

**Linux:**

| Software | Purpose | Installation |
|----------|---------|--------------|
| **Python 3.10+** | Runtime | `sudo apt install python3 python3-pip python3-venv` |
| **curl** | Image downloading | `sudo apt install curl` |
| **xz-utils** | Image decompression | `sudo apt install xz-utils` |
| **Docker** or **Podman** | CoreOS installation only | See [Docker Install](https://docs.docker.com/engine/install/) |

**macOS:**

| Software | Purpose | Installation |
|----------|---------|--------------|
| **Python 3.10+** | Runtime | `brew install python@3.10` |
| **curl** | Image downloading | Pre-installed |
| **xz** | Image decompression | `brew install xz` |
| **Docker** | CoreOS installation only | [Docker Desktop](https://docs.docker.com/desktop/mac/install/) |
| **macFUSE** | Required for ext4 support | `brew install --cask macfuse` |
| **ext2fuse-mac** | Mount ext4 partitions (for SSH key push to SD card) | `brew install gromgit/fuse/ext2fuse-mac` |

**Note**: macFUSE and ext2fuse-mac are only required if you want to use the "Push SSH keys to SD card" feature on macOS for Fedora CoreOS nodes. After installing macFUSE, you must allow the kernel extension in System Settings > Privacy & Security, then reboot. Ubuntu nodes use the cloud-init approach which works without FUSE.

### Hardware Requirements

- Raspberry Pi 4 (any RAM variant)
- USB SSD or SD card for each node
- USB card reader/adapter
- Network connectivity (Ethernet recommended)
- (Optional) UCTRONICS Pi Rack with I2C OLED displays

### Network Requirements

- DHCP server on your network
- DNS resolution (or use `.local` mDNS)
- SSH access (port 22) for power management features

---

## Installation

### Option A: Download Binary (Recommended)

Download the latest pre-built binary for your platform from the [Releases](https://github.com/iamteedoh/picluster/releases) page:

| Platform | Binary |
|----------|--------|
| Linux (x86_64) | `picluster-linux-amd64` |
| macOS (Apple Silicon) | `picluster-macos-arm64` |
| macOS (Intel) | `picluster-macos-amd64` |

```bash
# Download (example for Linux)
curl -L -o picluster https://github.com/iamteedoh/picluster/releases/latest/download/picluster-linux-amd64

# Make executable
chmod +x picluster

# Move to PATH (optional)
sudo mv picluster /usr/local/bin/

# Verify
picluster version
```

### Option B: Install from Source

If you prefer to install from source or want to contribute:

```bash
# Clone the repository
git clone https://github.com/iamteedoh/picluster.git
cd picluster

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install
pip install -e .

# Verify
picluster version
```

### Option C: Build Binary Locally

To build your own standalone binary:

```bash
# Install with dev dependencies
pip install -e ".[dev]"

# Build with PyInstaller
pyinstaller --onefile --name picluster src/picluster/cli.py

# Binary will be in dist/picluster
./dist/picluster version
```

---

## Quick Start

1. **Connect your USB SSD/SD card** to your computer

2. **Run piCluster**:
   ```bash
   picluster
   ```

3. **Select "Provision New Node"** (Option 1)

4. **Follow the wizard**:
   - Enter sudo password
   - Create or select a cluster (new clusters prompt for username and SSH keys)
   - Confirm username and SSH keys (or change for this session)
   - Confirm hostname
   - Select OS (Ubuntu or CoreOS)
   - Select target device from the color-coded table
   - Confirm and provision

5. **Insert the drive into your Pi** and power on

6. **Wait for first boot** (Ubuntu will reboot once to enable I2C)

7. **SSH into your new node**:
   ```bash
   ssh your-username@your-hostname.your-domain
   ```

---

## Usage Guide

### Main Menu

When you launch piCluster, you'll see the main menu with the following options:

```
╔══════════════════════════════════════════════════════════════════════════╗
║   ██████╗ ██╗ ██████╗██╗     ██╗   ██╗███████╗████████╗███████╗██████╗   ║
║   ██╔══██╗██║██╔════╝██║     ██║   ██║██╔════╝╚══██╔══╝██╔════╝██╔══██╗  ║
║   ██████╔╝██║██║     ██║     ██║   ██║███████╗   ██║   █████╗  ██████╔╝  ║
║   ██╔═══╝ ██║██║     ██║     ██║   ██║╚════██║   ██║   ██╔══╝  ██╔══██╗  ║
║   ██║     ██║╚██████╗███████╗╚██████╔╝███████║   ██║   ███████╗██║  ██║  ║
║   ╚═╝     ╚═╝ ╚═════╝╚══════╝ ╚═════╝ ╚══════╝   ╚═╝   ╚══════╝╚═╝  ╚═╝  ║
║                 Raspberry Pi 4 Cluster Provisioning Tool                 ║
╚══════════════════════════════════════════════════════════════════════════╝
```

**Menu Options Legend:**

| Option | Action | Description |
|--------|--------|-------------|
| `1` | Provision New Node | Set up a new Raspberry Pi node with CoreOS or Ubuntu |
| `2` | Rebuild Node | Reinstall OS on existing node (can switch between CoreOS/Ubuntu) |
| `3` | Manage Clusters | View, create, modify clusters; manage SSH keys |
| `4` | List Nodes | Show all provisioned nodes across clusters |
| `5` | Test Connectivity | Check if cluster nodes are reachable on the network |
| `6` | Power Management | Shutdown or reboot nodes for maintenance |
| `7` | Exit | Exit the application |

---

### 1. Provision New Node

**Purpose**: Set up a fresh Raspberry Pi node with your choice of OS.

**Workflow Steps**:

| Step | Action | Description |
|------|--------|-------------|
| 1 | Authentication | Enter sudo password (required for disk operations) |
| 2 | Cluster Selection | Choose existing cluster or create new one |
| 3 | Credential Review | Confirm or change username/SSH keys for this session |
| 4 | Hostname Assignment | Accept auto-generated hostname or customize |
| 5 | OS Selection | Choose Ubuntu Server or Fedora CoreOS |
| 6 | Version/Runtime | Ubuntu: Pick version; CoreOS: Select Docker/Podman |
| 7 | Device Selection | Choose target USB/SD device (color-coded by type) |
| 8 | Confirmation | Review and confirm settings |
| 9 | Provisioning | Watch progress as OS is installed |
| 10 | Eject | Safely eject the device when complete |

**Device Selection Legend:**

| Color | Device Type |
|-------|-------------|
| **Green** | USB device |
| **Blue** | SATA device |
| **Magenta** | NVMe device |

| Status | Meaning |
|--------|---------|
| **Ready** | Device is unmounted and ready to use |
| **Mounted** | Device has mounted partitions (will be unmounted) |

**Per-Session Credentials**:

Before provisioning, you can change the username and SSH keys for the current session only. This is useful when:
- You want to use different credentials for a specific node
- You're provisioning a node for someone else
- You want to test with different SSH keys

Changes apply only to the current provisioning operation and don't modify saved cluster settings unless you choose to save them.

**Example Session**:
```
Step 2: Cluster Selection
┌─────┬──────────────┬─────────────┬───────┬────────────────┐
│ #   │ Cluster Name │ Prefix      │ Nodes │ Domain         │
├─────┼──────────────┼─────────────┼───────┼────────────────┤
│ 1   │ pi-cluster   │ pi-node     │ 3     │ home.local     │
│ 2   │ Create New   │             │       │                │
│ c   │ Cancel       │             │       │                │
└─────┴──────────────┴─────────────┴───────┴────────────────┘
```

---

### 2. Rebuild Node

**Purpose**: Reinstall an existing node, optionally switching between Ubuntu and CoreOS.

**When to Use**:
- Switch a node from CoreOS to Ubuntu (or vice versa)
- Reinstall a corrupted node
- Update to a newer OS version

**Workflow**:
1. Select cluster
2. Select node to rebuild (shows current OS)
3. Select new OS (can reinstall same OS or switch)
4. Select Ubuntu version or container runtime
5. Select target device
6. Confirm and rebuild

**Node Selection Table Legend:**

| Column | Description |
|--------|-------------|
| `#` | Node number (matches hostname suffix) |
| `Hostname` | Full hostname of the node |
| `Current OS` | Currently installed operating system |
| `FQDN` | Fully qualified domain name |

---

### 3. Manage Clusters

**Purpose**: Create, edit, and delete cluster configurations; manage SSH keys.

**Cluster List Menu:**

| Key | Action | Description |
|-----|--------|-------------|
| `1-N` | Select cluster | Enter the single cluster management menu |
| `n` | New cluster | Create a new cluster |
| `i` | Import cluster | Import a cluster configuration from a JSON file |
| `b` | Back | Return to main menu |
| `q` | Quit | Exit piCluster |

**Single Cluster Menu** (after selecting a cluster):

| Key | Action | Description |
|-----|--------|-------------|
| `e` | Edit settings | Modify cluster name, domain, username, etc. |
| `a` | Add local SSH keys | Add SSH keys from this machine (`~/.ssh/`) |
| `m` | Manually add SSH key | Paste an SSH public key directly |
| `s` | Sync SSH keys | Synchronize SSH keys across all cluster nodes |
| `p` | Push keys to SD card | Push cluster SSH keys directly to a node's SD card |
| `x` | Export cluster | Export cluster configuration to a JSON file |
| `r` | Remove node | Remove a node from cluster tracking |
| `d` | Delete cluster | Delete the entire cluster configuration |
| `b` | Back | Return to cluster list |
| `q` | Quit | Exit piCluster |

**Cluster Details Display:**

```
┌─────────────────────────────────────────────────────────────┐
│                     Cluster Details                         │
├─────────────────────────────────────────────────────────────┤
│ Hostname Prefix    pi-node                                  │
│ DNS Domain         home.local                               │
│ Username           <YOUR_USER>                              │
│ SSH Keys           3 key(s)                                 │
│ Unifi Group        -                                        │
│ Next Hostname      pi-node-03                               │
├─────────────────────────────────────────────────────────────┤
│ Nodes (3):                                                  │
│ ┌───┬─────────────┬──────────────────────┬────────────────┐ │
│ │ # │ Hostname    │ OS                   │ FQDN           │ │
│ ├───┼─────────────┼──────────────────────┼────────────────┤ │
│ │ 1 │ pi-node-00  │ Ubuntu Server 24.04  │ pi-node-00...  │ │
│ │ 2 │ pi-node-01  │ Ubuntu Server 24.04  │ pi-node-01...  │ │
│ │ 3 │ pi-node-02  │ Fedora CoreOS        │ pi-node-02...  │ │
│ └───┴─────────────┴──────────────────────┴────────────────┘ │
└─────────────────────────────────────────────────────────────┘
```

---

### 4. List Nodes

**Purpose**: Display all provisioned nodes across all clusters.

**Output Includes:**
- Cluster name and hostname prefix
- Node hostnames
- OS type (Ubuntu/CoreOS)
- FQDN

**Example Output:**

```
Provisioned Nodes

pi-cluster (pi-node)
┌─────────────┬──────────────────────┬────────────────────────┐
│ Hostname    │ OS                   │ FQDN                   │
├─────────────┼──────────────────────┼────────────────────────┤
│ pi-node-00  │ Ubuntu Server 24.04  │ pi-node-00.home.local  │
│ pi-node-01  │ Ubuntu Server 24.04  │ pi-node-01.home.local  │
│ pi-node-02  │ Fedora CoreOS        │ pi-node-02.home.local  │
└─────────────┴──────────────────────┴────────────────────────┘

Total nodes: 3
```

---

### 5. Test Connectivity

**Purpose**: Verify nodes are reachable on the network.

**Test Modes:**

| Mode | Description |
|------|-------------|
| **Single Test (1)** | One-time check with manual refresh option |
| **Live Monitoring (2)** | Real-time updates at configurable intervals |

**Checks Performed:**

| Check | Description | Status |
|-------|-------------|--------|
| **DNS** | Resolves FQDN and short hostname | OK/FAIL |
| **Ping** | ICMP reachability test | OK/FAIL |
| **Latency** | Ping round-trip time | Xms |
| **SSH** | Port 22 availability | OK/FAIL |

**Status Legend:**

| Status | Meaning |
|--------|---------|
| **ONLINE** | DNS + Ping + SSH all successful |
| **PARTIAL** | DNS + Ping successful, SSH failed |
| **UNREACHABLE** | DNS successful, Ping failed |
| **OFFLINE** | DNS resolution failed |

**Connectivity Table Example:**

```
┌─────────────┬───────────────┬─────┬──────┬─────────┬─────┬──────────────┐
│ Hostname    │ IP Address    │ DNS │ Ping │ Latency │ SSH │ Status       │
├─────────────┼───────────────┼─────┼──────┼─────────┼─────┼──────────────┤
│ pi-node-00  │ 192.0.2.100   │ OK  │ OK   │ 1.2ms   │ OK  │ ONLINE       │
│ pi-node-01  │ 192.0.2.101   │ OK  │ OK   │ 0.8ms   │ OK  │ ONLINE       │
│ pi-node-02  │ -             │ FAIL│ FAIL │ -       │ FAIL│ OFFLINE      │
└─────────────┴───────────────┴─────┴──────┴─────────┴─────┴──────────────┘

Status: ONLINE=DNS+Ping+SSH  PARTIAL=DNS+Ping  UNREACHABLE=DNS only  OFFLINE=No DNS
```

**Live Monitoring Controls:**

| Key | Action |
|-----|--------|
| `Ctrl+C` | Stop monitoring and return to menu |

---

### 6. Power Management

**Purpose**: Remotely shutdown or reboot cluster nodes via SSH.

**Actions:**

| Key | Action |
|-----|--------|
| `s` | Shutdown node(s) |
| `r` | Reboot node(s) |
| `b` | Back to main menu |
| `q` | Quit piCluster |

**Node Selection:**

| Key | Action |
|-----|--------|
| `0-N` | Specific node (number matches hostname suffix) |
| `a` | All nodes in cluster |
| `c` | Cancel |

**Example**: To reboot node `pi-node-02`, select `r` for reboot, then `2` for the node.

---

## SSH Key Management

### SSH Key Management Overview

When you provision nodes from different machines (e.g., your laptop and desktop), each machine adds its own SSH keys to the nodes it provisions. This can lead to:
- Machine A can SSH to nodes it provisioned, but not nodes provisioned by Machine B
- Nodes can't SSH to each other unless they share keys
- Adding a new machine to your workflow requires updating all nodes

piCluster solves this with comprehensive SSH key management tools.

### Add Local SSH Keys (a)

**Purpose**: Add SSH keys from the current machine to the cluster configuration.

**How it Works**:
1. Scans `~/.ssh/` for public keys (`*.pub` files)
2. Shows discovered keys with type and filename
3. Identifies which keys are already in the cluster config
4. Adds new keys to the cluster config

**When to Use**:
- Setting up piCluster on a new machine that should have access to existing cluster
- Adding keys generated after cluster was created

**Example Output:**

```
Add Local SSH Keys to Cluster

Found 3 SSH key(s) on this machine:
┌───┬────────────────────┬────────────────────┐
│ # │ Type               │ File               │
├───┼────────────────────┼────────────────────┤
│ 1 │ ssh-ed25519        │ id_ed25519.pub     │
│ 2 │ ssh-rsa            │ id_rsa.pub         │
│ 3 │ ecdsa-sha2-nistp256│ id_ecdsa.pub       │
└───┴────────────────────┴────────────────────┘

2 new key(s) to add:
  + id_ed25519.pub
  + id_ecdsa.pub

Add these keys to the cluster config? [Y/n]
```

### Manually Add SSH Key (m)

**Purpose**: Add an SSH key by pasting it directly into the terminal.

**How it Works**:
1. Paste a full SSH public key line
2. Key is validated and parsed
3. Check for duplicates
4. Add to cluster config

**When to Use**:
- Adding a key from a machine where you can't run piCluster (e.g., a CI server)
- Adding a key received via email or chat

**Key Format**: Must start with `ssh-rsa`, `ssh-ed25519`, `ecdsa-sha2-*`, etc.

### Sync SSH Keys (s)

**Purpose**: Synchronize SSH authorized_keys across all nodes in a cluster.

**How it Works**:
1. **Fetch Phase**: Connect to each node and read `~/.ssh/authorized_keys`
2. **Merge Phase**: Combine all keys, removing duplicates
3. **Optional**: Include keys from cluster config
4. **Push Phase**: Write merged keys to all nodes

**Relay Mode**:

If some nodes can't be reached directly (your key isn't on them), piCluster uses **relay mode**:
1. SSH to a reachable node (e.g., node-00)
2. From that node, SSH to unreachable nodes
3. The relay node uses ITS keys (not yours) to reach the target

This works because nodes provisioned from the same machine share keys.

**When to Use**:
- After provisioning nodes from different machines
- After adding new SSH keys to your machines
- To enable node-to-node SSH access

**Sync Flow Diagram:**

```
Your Machine
     │
     ├──SSH──► node-00 (reachable)
     │              │
     │              └──relay SSH──► node-02 (unreachable from you)
     │
     └──SSH──► node-01 (reachable)
```

### Push Keys to SD Card (p)

**Purpose**: Push SSH keys directly to a node's SD card when you can't reach it via SSH.

**How it Works**:

For **Ubuntu** (cloud-init approach):
1. Mount the boot partition (FAT32, universally supported)
2. Read the `user-data` cloud-init file
3. Add SSH keys to the `ssh_authorized_keys` section
4. Add a `bootcmd` that applies keys on every boot

For **Fedora CoreOS** (ext4 mount approach, Linux only):
1. Mount the root filesystem (ext4)
2. Update `~/.ssh/authorized_keys` directly

**When to Use**:
- Node was provisioned by another machine and you have no SSH access
- SSH key sync relay mode doesn't work (no other reachable nodes)
- Fresh reinstall where you forgot to configure keys

**Platform Support:**

| Platform | Ubuntu | Fedora CoreOS |
|----------|--------|---------------|
| Linux | Supported | Supported |
| macOS | Supported | Requires ext2fuse-mac |

### Export Cluster (x)

**Purpose**: Export cluster configuration to a JSON file for sharing with other machines.

**Exported Data**:
- Cluster name and settings
- Hostname prefix
- DNS domain
- Username
- SSH keys (all keys in config)
- Node list with OS types

**Output File**: `{cluster-name}-cluster.json`

### Import Cluster (i)

**Purpose**: Import a cluster configuration from a JSON file.

**Import Options** (if cluster already exists):

| Option | Action |
|--------|--------|
| `m` | Merge SSH keys only - add imported keys to existing config |
| `r` | Replace entirely - overwrite with imported config |
| `c` | Cancel |

### Multi-Machine Workflow

**Scenario**: You have Machine A (laptop) and Machine B (desktop). You want to provision nodes from either machine.

**Initial Setup on Machine A:**

1. Create cluster and provision first nodes
2. Export cluster config:
   ```
   Manage Clusters → Select cluster → x (Export)
   ```
3. Save `pi-cluster.json`

**Setup on Machine B:**

1. Transfer `pi-cluster.json` to Machine B
2. Import the cluster:
   ```
   Manage Clusters → i (Import) → Select file
   ```
3. Add Machine B's SSH keys:
   ```
   Manage Clusters → Select cluster → a (Add local keys)
   ```

**Sync All Nodes:**

4. From either machine (whichever has SSH access):
   ```
   Manage Clusters → Select cluster → s (Sync SSH keys)
   ```

**Result**: Both machines can SSH to all nodes, and future provisioning from either machine will include all keys.

---

## Configuration

### Directory Structure

piCluster stores all data in `~/.picluster/`:

```
~/.picluster/
├── clusters.json          # Cluster definitions and node tracking
├── ignition/              # Fedora CoreOS Ignition configs
│   └── config-hostname.ign
├── cloudinit/             # Ubuntu cloud-init configs (reference copies)
│   └── user-data-hostname
├── reports/               # Provisioning reports
│   └── hostname-YYYYMMDD-HHMMSS.txt
└── images/                # Cached Ubuntu images (~1GB each)
    └── ubuntu-24.04.3-preinstalled-server-arm64+raspi.img.xz
```

### Cluster Configuration File

**Location**: `~/.picluster/clusters.json`

**Format**:

```json
{
  "clusters": {
    "pi-cluster": {
      "name": "pi-cluster",
      "hostname_prefix": "pi-node",
      "nodes": {
        "pi-node-00": "ubuntu",
        "pi-node-01": "ubuntu",
        "pi-node-02": "coreos"
      },
      "dns_domain": "home.local",
      "unifi_group": "",
      "username": "<YOUR_USER>",
      "ssh_keys": [
        "ssh-ed25519 AAAA... user@laptop",
        "ssh-ed25519 BBBB... user@desktop",
        "ssh-rsa CCCC... ci-server"
      ]
    }
  }
}
```

**Field Reference:**

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Cluster name for identification |
| `hostname_prefix` | string | Prefix for auto-generated hostnames |
| `nodes` | object | Map of hostname to OS type (`ubuntu` or `coreos`) |
| `dns_domain` | string | DNS domain for FQDN resolution |
| `unifi_group` | string | Optional UniFi network group (documentation only) |
| `username` | string | SSH user created on all nodes |
| `ssh_keys` | array | List of SSH public keys authorized for node access |

---

## OS-Specific Details

### Ubuntu Server 24.04 LTS

**Features**:
- Full Linux experience with apt package management
- I2C support for OLED displays
- Cloud-init for first-boot configuration
- Automatic reboot after provisioning to enable I2C

**User Configuration**:

| Setting | Value |
|---------|-------|
| Username | Configured during cluster creation |
| Groups | `sudo`, `adm`, `dialout`, `i2c` |
| Sudo | Passwordless |
| SSH | Key-based authentication only |

**OLED Service** (automatically installed):

| Item | Value |
|------|-------|
| Script Location | `/opt/pi-status/pi_status.py` |
| Service Name | `pi-status.service` |
| Display Refresh | Every 2 seconds |

**What's Displayed**:
- Hostname
- IP Address
- CPU Temperature
- CPU Usage %
- Memory Usage %
- Disk Usage %

### Fedora CoreOS

**Features**:
- Immutable, container-optimized OS
- Automatic updates
- Ignition for configuration

**Requirements**:
- Docker or Podman on provisioning machine
- UEFI firmware installation (handled automatically)

**User Configuration**:

| Setting | Value |
|---------|-------|
| Username | Configured during cluster creation |
| Groups | `sudo`, `wheel` |
| SSH | Key-based authentication only |

**Container Runtime Selection**:

| Runtime | Notes |
|---------|-------|
| Docker | Most common, requires Docker Desktop on macOS |
| Podman | Daemonless alternative, preferred on Fedora |

---

## OLED Display Support

piCluster automatically configures UCTRONICS I2C OLED displays (128x32) on Ubuntu nodes.

**Display Layout**:

```
┌────────────────────────┐
│ hostname        51.6C  │  ← Hostname + CPU Temperature
│ IP:192.0.2.100         │  ← IP Address
│ C:5%   M:23%    D:12%  │  ← CPU, Memory, Disk usage
└────────────────────────┘
```

**Technical Details**:

| Setting | Value |
|---------|-------|
| I2C Address | `0x3C` |
| I2C Port | `1` (`/dev/i2c-1`) |
| Display Type | SSD1306 128x32 |
| Refresh Rate | Every 2 seconds |

**First Boot Note**: Ubuntu reboots once after first boot to enable I2C. The OLED display won't work until after this reboot.

---

## Architecture

### Module Overview

```
piCluster/
└── src/picluster/
    ├── cli.py          # Main interactive interface, menus, workflows
    ├── config.py       # Cluster/app configuration, JSON persistence
    ├── ssh_sync.py     # SSH key synchronization across nodes
    ├── ubuntu.py       # Ubuntu image download, flash, cloud-init
    ├── oled.py         # OLED display Python script and setup
    ├── installer.py    # CoreOS installation via container
    ├── ignition.py     # Ignition config generation
    ├── firmware.py     # UEFI firmware installation
    ├── cloudinit.py    # Cloud-init YAML generation
    ├── connectivity.py # Network testing utilities
    ├── power.py        # SSH-based power management
    ├── network.py      # Network domain detection
    ├── container.py    # Docker/Podman detection
    └── report.py       # Provisioning reports
```

**Data Flow**:

1. `cli.py` orchestrates the provisioning workflow
2. `config.py` manages cluster state in `~/.picluster/clusters.json`
3. For Ubuntu: `ubuntu.py` + `cloudinit.py` + `oled.py`
4. For CoreOS: `ignition.py` + `installer.py` + `firmware.py`
5. `ssh_sync.py` handles cross-node key synchronization
6. `connectivity.py` and `power.py` provide node management

---

## Troubleshooting

### Common Issues

#### 1. "Waiting for cache lock" during Ubuntu first boot

**Cause**: Cloud-init is still installing packages in the background.

**Solution**: Wait 10-15 minutes for cloud-init to complete. Monitor with:
```bash
tail -f /var/log/cloud-init-output.log
```

#### 2. Can't SSH into newly provisioned node

**Possible Causes**:
- Cloud-init hasn't finished yet (wait for auto-reboot on Ubuntu)
- Wrong hostname/IP
- SSH keys not properly configured

**Debug**:
```bash
# Check if node is reachable
ping hostname.domain

# Try with verbose SSH
ssh -v your-username@hostname.domain
```

#### 3. OLED display not working on Ubuntu

**Checklist**:
```bash
# Check I2C device exists
ls /dev/i2c-*

# Scan for OLED (should show 3c)
sudo i2cdetect -y 1

# Check service status
systemctl status pi-status

# Check service logs
journalctl -u pi-status -f
```

**Common Fixes**:
- Reboot if I2C device missing (first boot enables I2C)
- If service shows `ModuleNotFoundError` (e.g., "No module named 'psutil'"), the virtualenv is broken. Recreate it:
  ```bash
  sudo apt install -y python3-pip python3-venv i2c-tools
  sudo rm -rf /opt/pi-status/venv
  sudo python3 -m venv /opt/pi-status/venv
  sudo /opt/pi-status/venv/bin/pip install -r /opt/pi-status/requirements.txt
  sudo systemctl restart pi-status
  ```

#### 4. CoreOS installation fails

**Check**:
- Docker or Podman is running: `docker ps` or `podman ps`
- Container can pull images: `docker pull quay.io/coreos/coreos-installer:release`

#### 5. Device not showing up for selection

**Cause**: System disk protection is filtering it out.

**Check**:
```bash
lsblk -o NAME,SIZE,TYPE,MOUNTPOINT,TRAN
```

Devices with system mounts (`/`, `/boot`, `/home`) are excluded for safety.

#### 6. "Permission denied" during power management

**Cause**: SSH keys not set up or different user.

**Solution**: Ensure you can SSH manually:
```bash
ssh your-username@hostname.domain
```

#### 7. Can't SSH to nodes provisioned from another machine

**Cause**: Each machine adds its own SSH keys during provisioning.

**Solutions** (in order of preference):

1. **Sync SSH keys** (if you can reach at least one node):
   ```
   Manage Clusters → Select cluster → s (Sync SSH keys)
   ```

2. **Push keys to SD card** (if no nodes are reachable):
   ```
   Manage Clusters → Select cluster → p (Push keys to SD card)
   ```

3. **Import/Export cluster config** (for preventive setup):
   ```
   Export from Machine A → Import on Machine B → Add local keys → Sync
   ```

#### 8. SSH key sync not working via relay

**Cause**: The relay node itself can't reach the target node.

**Debug**:
```bash
# SSH to a reachable node
ssh your-username@reachable-node.domain

# From that node, try to SSH to the target
ssh your-username@unreachable-node.domain
```

If this fails, the nodes don't share SSH keys. Use the "Push keys to SD card" option.

#### 9. ext4 mount fails on macOS

**Cause**: macOS cannot natively mount ext4 filesystems.

**Solution for Ubuntu nodes**: The cloud-init approach is used automatically (modifies boot partition which is FAT32).

**Solution for CoreOS nodes**:
```bash
# Install macFUSE
brew install --cask macfuse
# Allow kernel extension in System Settings → Privacy & Security
# Reboot

# Install ext2fuse
brew install gromgit/fuse/ext2fuse-mac
```

---

## Development

### Running Tests

```bash
pytest
pytest --cov=picluster  # With coverage
```

### Linting and Formatting

```bash
ruff check .    # Lint
ruff format .   # Format
mypy src        # Type checking
```

### Project Structure

```
piCluster/
├── src/picluster/     # Source code
├── tests/             # Test files
├── .github/           # CI, release automation, issue/PR templates
├── pyproject.toml     # Project metadata
├── picluster.spec     # PyInstaller build spec
├── CHANGELOG.md       # Version history
└── README.md          # This file
```

---

## License

This program is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.

See [LICENSE](LICENSE) for the full license text.

---

## Contributing

This project is solo-maintained on a best-effort basis. Bug-fix pull requests
are accepted only for confirmed issues; propose feature ideas in
[GitHub Discussions (Ideas)](https://github.com/iamteedoh/picluster/discussions/categories/ideas).
See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, the validation suite,
and the full contribution policy.

---

## Security

To report a vulnerability privately, follow [SECURITY.md](SECURITY.md). Please
do not open public issues for security problems.

---

*Built for the Raspberry Pi community*
