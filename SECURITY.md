# Security Policy

## Reporting a vulnerability

**Do not report security vulnerabilities through public GitHub issues,
discussions, or pull requests.**

Use GitHub's private vulnerability reporting instead:

1. Open the repository's **Security** tab or go directly to
   [Report a vulnerability](https://github.com/iamteedoh/picluster/security/advisories/new).
2. Provide the details requested below.

If private reporting is unavailable, contact the maintainer through the
[iamteedoh GitHub profile](https://github.com/iamteedoh).

## Triage expectations

This is a solo-maintained open-source project handled on a **best-effort**
basis. Valid security reports are prioritized as time permits. There is no paid
bug bounty program.

## What to include

- A clear description of the vulnerability and its potential impact
- Reproduction steps or a minimal proof of concept
- The affected release tag, commit SHA, OS/platform, and component
- A suggested remediation, if known

Never include live bearer tokens, passwords, SSH keys, kubeconfigs, private
hostnames, or unredacted personal data in a report.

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

Security fixes land on `main` and ship in the next tagged release. Please test
against the latest release or `main` before reporting a vulnerability.
