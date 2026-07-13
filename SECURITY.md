# Security Policy

## Reporting a vulnerability

**Do not report security vulnerabilities through public GitHub issues.**

Use GitHub's private vulnerability reporting instead:

1. Open the repository's **Security** tab.
2. Select **Report a vulnerability**.
3. Provide the details requested below.

If private reporting is unavailable, contact the maintainer through the
[iamteedoh GitHub profile](https://github.com/iamteedoh).

## What to include

- A description of the issue and its potential impact
- Reproduction steps or a minimal proof of concept
- The affected release, commit, platform, and component
- A suggested remediation, if known

Never include live SSH private keys, sudo passwords, cluster configuration
exports, private hostnames, or unredacted logs in a report.

## Security-sensitive areas

piCluster flashes operating systems onto disks and configures SSH access for
cluster nodes, so the most sensitive surfaces are:

- Block device selection, unmounting, and image flashing (system disk
  protection against writing to the wrong drive)
- Handling of the sudo password used for privileged flash and mount operations
- Generated Ignition and cloud-init configs (created users get passwordless
  sudo and key-only SSH access)
- SSH key collection, merging, and distribution to node `authorized_keys`
  files, including the SD card push and relay sync paths
- Remote power commands executed over SSH
- Download and decompression of OS images and UEFI firmware archives
- Local cluster state and exports under `~/.picluster/`

## Supported versions

Security fixes land on `main` and ship in the next tagged release. Test
against the latest release or `main` before reporting an issue.
