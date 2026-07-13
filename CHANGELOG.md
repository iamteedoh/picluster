# Changelog

All notable changes to piCluster will be documented in this file.

This project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Release entries are maintained by release-please from Conventional Commit PR
titles merged into `main`. The releases below predate that automation and
were written by hand.

## [0.3.42] - 2026-01-22

### Bug Fixes
- **Fixed "reboot all nodes" only rebooting one node**: Power management commands for multiple nodes are now sent in parallel using a thread pool. Previously, commands were sent sequentially which could cause subsequent nodes to not receive the command if one node was slow to respond or the SSH connection hung.

## [0.3.41] - 2026-01-22

### Documentation
- **Comprehensive README rewrite**: Complete overhaul of the README.md as an owner's manual with:
  - Detailed legends and reference tables for all menu options
  - Step-by-step workflows with visual examples
  - Device selection color legends (USB/SATA/NVMe)
  - Connectivity status legend (ONLINE/PARTIAL/UNREACHABLE/OFFLINE)
  - SSH key management section with full feature documentation
  - Multi-machine workflow guide with step-by-step instructions
  - Expanded troubleshooting section with 9 common issues
  - Configuration file field reference
  - OS-specific details for Ubuntu and CoreOS
  - OLED display layout diagram and technical specs
  - Architecture module overview

## [0.3.40] - 2026-01-22

### New Features
- **Eject SD card after pushing keys**: After successfully pushing SSH keys to an SD card, piCluster now prompts to safely eject the drive. Uses `diskutil eject` on macOS and `udisksctl`/`eject` on Linux.

## [0.3.39] - 2026-01-22

### Bug Fixes
- **Fixed push keys failing on Linux for Fedora CoreOS**: The cloud-init approach (added in v0.3.36) requires a `user-data` file, which doesn't exist on Fedora CoreOS (which uses Ignition). On Linux, we now try cloud-init first (for Ubuntu), then fall back to the ext4 mount approach (for Fedora CoreOS). macOS still uses cloud-init only (since ext4 mounting is problematic there).

## [0.3.38] - 2026-01-22

### Bug Fixes
- **Fixed YAML parsing for corrupted user-data files**: Now finds the `#cloud-config` header line and parses from there, skipping any garbage data that may appear before it.

## [0.3.37] - 2026-01-22

### Bug Fixes
- **Fixed YAML parsing error for user-data**: Simplified YAML parsing to let the parser handle the `#cloud-config` header as a comment, fixing "expected document start" errors.

## [0.3.36] - 2026-01-22

### Changed
- **Linux: Cloud-init approach now used on Linux too**: The "Push SSH keys to SD card" feature now uses the same cloud-init approach on Linux as it does on macOS. Benefits:
  - Consistent behavior across platforms
  - Works for already-booted Pis (bootcmd runs on every reboot)
  - Uses FAT32 boot partition which is universally supported

## [0.3.35] - 2026-01-22

### Changed
- **macOS: Keys now work for already-booted Pis**: Added a `bootcmd` to cloud-init that runs on every boot and adds the SSH keys to authorized_keys. This means:
  - Keys are applied on next reboot, even for already-booted Pis
  - No need to reset cloud-init or use SSH relay mode
  - The bootcmd is idempotent (won't add duplicate keys)

## [0.3.34] - 2026-01-22

### Changed
- **macOS: Use cloud-init approach instead of ext2fuse**: On macOS, the "Push SSH keys to SD card" feature now modifies the cloud-init user-data file on the boot partition (FAT32) instead of trying to use ext2fuse on the ext4 root filesystem. This is more reliable because:
  - FAT32 is natively supported on macOS (no FUSE needed)
  - ext2fuse doesn't support modern ext4 features used by Ubuntu 24.04
  - Works for freshly provisioned SD cards that haven't been booted yet
- Added note that if the Pi has already been booted, SSH key sync should be used instead.

## [0.3.33] - 2026-01-22

### Bug Fixes
- **Fixed diskutil unmount force requiring sudo**: All `diskutil unmount force` calls now use sudo, which is required to unmount FUSE filesystems. This was causing the unmount between ext2fuse and ext4fuse attempts to fail silently, resulting in "mount point is itself on a macFUSE volume" errors.

## [0.3.32] - 2026-01-22

### Bug Fixes
- **Fixed ext2fuse mount appearing empty on macOS**: Added `allow_other` option to all FUSE mount commands. When mounting with sudo, FUSE filesystems are only accessible to root by default. The `allow_other` option allows non-root users to access the mounted filesystem.

## [0.3.31] - 2026-01-22

### Documentation
- Added missing changelog entries for v0.3.29 and v0.3.30 releases.

## [0.3.30] - 2026-01-22

### Bug Fixes
- **Improved FUSE unmount reliability on macOS**: Added `diskutil unmount force` as fallback when `sudo umount` fails for FUSE mounts.
- **Verify unmount success before retry**: Now checks mount table to confirm unmount succeeded before attempting another mount, preventing the "mount point is itself on a macFUSE volume" error.
- **Skip retry on unmount failure**: If unmount fails, displays a warning and skips the retry attempt instead of causing a cryptic FUSE error.

## [0.3.29] - 2026-01-22

### Bug Fixes
- **Fixed macOS FUSE mounts requiring sudo to unmount**: All `umount` calls on macOS now use `sudo`, fixing stale FUSE mounts that couldn't be cleaned up.
- **Added stale mount cleanup on startup**: When pushing SSH keys to SD card, the tool now detects and cleans up any orphaned picluster FUSE mounts for the selected device before proceeding.
- **Added delay after unmount**: Added 0.5 second sleep after unmount operations to give FUSE time to fully release the mount point.

## [0.3.8] - 2026-01-22

### Documentation
- **Comprehensive README update**: Added documentation for all SSH key management features (sync, add local, manual paste, push to SD card, export/import).
- **Multi-machine workflow guide**: Step-by-step instructions for sharing cluster access between provisioning machines.
- **macOS prerequisites**: Added macOS-specific software requirements and installation instructions.
- **New troubleshooting entries**: Added solutions for multi-machine SSH access issues and relay mode debugging.
- **Updated architecture diagram**: Added ssh_sync.py module to the architecture overview.

## [0.3.7] - 2026-01-22

### New Features
- **Export/Import cluster config**: Share cluster configurations between machines:
  - `x` - Export cluster to JSON file (in Manage Cluster menu)
  - `i` - Import cluster from file (in Manage Clusters menu)
  - When importing to a machine that already has the cluster, you can merge SSH keys only or replace the entire config

- **Manually add SSH key**: New option `m` in Manage Cluster to paste an SSH public key directly. Useful for adding keys from other machines without file transfer.

### Workflow for Multi-Machine Setup
1. On Machine A: Manage Clusters → Select cluster → `x` to export
2. Transfer the `.json` file to Machine B
3. On Machine B: Manage Clusters → `i` to import (merge keys)
4. Now Machine B's cluster config has all of Machine A's SSH keys
5. Provisioning from either machine will include all keys

## [0.3.6] - 2026-01-22

### New Features
- **Add local SSH keys to cluster**: New option "a" in Manage Clusters to add SSH keys from the current machine to the cluster config. Detects keys in `~/.ssh/` and lets you add them so they're included in future provisioning and syncing.

- **Push SSH keys to SD card**: New option "p" in Manage Clusters for nodes you can't reach via SSH. Insert the node's SD card, and piCluster will:
  - Mount the root filesystem
  - Add cluster SSH keys to the node's `authorized_keys`
  - Unmount safely

  This solves the "chicken and egg" problem when nodes were provisioned from different machines with different keys.

### Bug Fixes
- **Improved connectivity table cleanup**: Added `console.clear()` for more reliable cleanup when exiting live monitoring.

## [0.3.5] - 2026-01-22

### Bug Fixes
- **Fixed connectivity table staying on screen**: The live connectivity monitoring table now clears properly when pressing Ctrl+C, instead of remaining visible behind the menu.
- **Fixed SSH key sync for unreachable nodes**: Changed from ProxyJump (which still required YOUR credentials) to relay mode. Now when syncing keys:
  - piCluster SSHs to a reachable node (e.g., node-00)
  - That node then SSHs to unreachable nodes using ITS own keys
  - This works because nodes provisioned together share keys, even if your machine doesn't have access to all nodes

## [0.3.4] - 2026-01-22

### New Features
- **SSH key sync with ProxyJump**: When syncing SSH keys, if some nodes can't be reached directly (e.g., your public key isn't on them), piCluster will automatically try to reach them via nodes that ARE reachable. This uses SSH ProxyJump (`-J` flag) to hop through an accessible node to reach otherwise inaccessible ones. Now you can sync keys even if you can only SSH to some of your nodes.

## [0.3.3] - 2026-01-22

### New Features
- **SSH key selection per session**: When provisioning or rebuilding nodes, you can now change SSH keys for the current session (similar to username). Displays currently configured keys with type and comment, and offers options to select from detected keys, paste new keys, or specify a file path.

### UI Improvements
- **Improved device selection**: Device selection now uses a clean Rich table with number-based selection instead of duplicated lists. Both System Disks and Available Devices tables now have proper borders.
- **Streamlined device tables**: Color-coded device types (USB green, SATA blue, NVMe magenta) and status (Ready/Mounted) in a single unified table.

### Dependencies
- Removed `questionary` library - device selection now uses Rich tables with standard prompts for a cleaner, more consistent UI.

## [0.3.2] - 2026-01-22

### New Features
- **SSH key synchronization**: New "Sync SSH keys across nodes" option in Manage Clusters menu. This fetches authorized_keys from all reachable nodes, merges them (removing duplicates), and pushes the unified set back to all nodes. Enables SSH access between all nodes and from any machine whose key was previously on any single node.

## [0.3.1] - 2026-01-22

### UI Improvements
- **Updated banner art**: The banner now displays "PiCLUSTER" instead of the truncated "PICLUST".
- **Enhanced device selection menu**: Device selection now features a beautiful Rich table with color-coded device types (USB in green, SATA in blue, NVMe in magenta) and status indicators (Ready/Mounted). Includes improved warnings and a cleaner confirmation flow.

## [0.3.0] - 2026-01-22

### Bug Fixes
- **Fixed Ctrl+C prompt visibility on macOS**: The "Exit piCluster?" prompt now displays properly when pressing Ctrl+C.
- **Fixed macOS "Disk not ejected properly" warning**: Disks are now properly ejected after cloud-init configuration to prevent the macOS warning dialog.

## [0.2.7] - 2026-01-22

### Bug Fixes
- **Fixed Ctrl+C exiting app on macOS**: Added KeyboardInterrupt handler to main loop so Ctrl+C now asks if you want to exit instead of immediately terminating.
- **Fixed macOS unmount failures**: Added force unmount fallback when normal unmount fails (e.g., when Finder is accessing the volume).

### Improvements
- **Username change per session**: When provisioning, rebuilding, or using power management, you can now change the username for the current session without modifying the saved cluster settings.

## [0.2.6] - 2025-01-21

### Bug Fixes
- **Fixed live monitoring showing all nodes as FAIL/OFFLINE**: Removed terminal mode manipulation (termios/tty/cbreak) that was interfering with subprocess calls for ping and SSH checks. Live monitoring now uses simple Ctrl+C handling without modifying terminal settings.

## [0.2.5] - 2025-01-21

### Bug Fixes
- **Fixed boot partition not found after flashing**: The root cause was mixing sudo password and image data on the same stdin stream, which caused data corruption. Now authenticates sudo separately using `sudo -S -v` first, then runs `dd` with cached credentials so decompressed data goes directly to dd without any password mixing.

## [0.2.4] - 2025-01-21

### Bug Fixes
- **Fixed Ctrl+C not printing newline**: Now uses raw print() for immediate newline output so shell prompt appears cleanly on a new line.
- **Fixed boot partition not found**: Added multiple partition table re-read methods (partprobe, blockdev, hdparm, udevadm settle) and increased wait time with retries. Now waits up to 15 seconds with periodic re-scans.

## [0.2.3] - 2025-01-21

### Bug Fixes
- **Fixed boot partition not found after flashing**: Added `partprobe` after flashing to re-read the partition table so the kernel sees the new partitions.
- **Fixed live monitoring refresh delay**: Removed "Refreshing..." message that caused perceived 10+ second delays. Display now updates seamlessly as soon as new results are available.

### Improvements
- **Added 'b' key to go back from live monitoring**: Press 'b' to return to the menu, or Ctrl+C to exit the application completely.
- **Clean prompt on Ctrl+C**: Pressing Ctrl+C now prints newlines so the shell prompt appears cleanly on a new line.

## [0.2.2] - 2025-01-21

### Bug Fixes
- **Fixed "flush of closed file" error during image flashing**: Corrected thread synchronization to properly handle subprocess stdin/stderr without using `communicate()` after stdin is closed.
- **Fixed live monitoring not returning to main menu on Ctrl+C**: Properly stop the Rich Live display before exiting the monitoring function.

## [0.2.1] - 2025-01-21

### Bug Fixes
- **Fixed xzcat/liblzma compatibility issue on Fedora**: Replaced system `xzcat` command with Python's built-in `lzma` module. This fixes the "version XZ_5.6.0 not found" error that occurred when running PyInstaller binaries on some systems.
- **Fixed "write to closed file" error during image flashing**: Corrected thread synchronization issue with lzma decompression.
- **Fixed Ctrl+C not returning to main menu**: Live monitoring now properly handles Ctrl+C and returns to menu instead of requiring multiple presses or killing the app.
- **Fixed 5-second delay before live monitoring displays**: Connectivity monitor now shows "Checking..." immediately instead of waiting for first results.

### Improvements
- **Changed cancel option from '0' to 'C'**: In device selection menus, the cancel option is now 'C' instead of '0' for better clarity and consistency.
- **Improved live monitoring responsiveness**: Connectivity checks run in background thread, UI stays responsive during network operations.

## [0.2.0] - 2025-01-20

### New Features
- **macOS support**: Full provisioning support on macOS including drive detection, image flashing, and cloud-init configuration.

### Technical Changes
- Drive detection using `diskutil` on macOS
- Raw device paths (`/dev/rdiskN`) for faster flashing on macOS
- Network domain detection using `scutil --dns` on macOS

## [0.1.0] - 2025-01-19

### New Features
- **Interactive SSH key selection**: Discovers keys from `~/.ssh/*.pub` and prompts for selection during cluster creation.
- **Username prompt**: No longer hardcoded; users choose their username when creating a cluster.
- **Auto-detected DNS domain**: Detects domain from system network configuration.
- **Standalone binaries**: PyInstaller builds via GitHub Actions for Linux and macOS.

### Changes
- License changed from MIT to GPL-3.0

## [0.0.1] - Initial Release

- Initial implementation of piCluster CLI
- Fedora CoreOS provisioning for Raspberry Pi 4
- Cluster management with automatic hostname tracking
- Ignition config generation
- UEFI firmware installation
- Connectivity testing and live monitoring
