# Contributing to piCluster

Thanks for helping improve piCluster. This guide covers local setup,
validation, and the pull request process.

## Ways to contribute

- **Report a bug** using the repository's bug report form.
- **Request a feature** using the feature request form.
- **Send a pull request** after opening an issue for non-trivial changes.
- **Report a vulnerability privately** by following [SECURITY.md](SECURITY.md).

## Prerequisites

- Python 3.10 or newer (CI validates with 3.12)
- gitleaks 8.30.1 or newer
- Docker or Podman only when exercising the Fedora CoreOS installation flow
- A Raspberry Pi 4 with a spare SD card or USB SSD only when testing real
  provisioning end to end

## Set up from a clean clone

```bash
git clone https://github.com/iamteedoh/picluster.git
cd picluster

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Never commit SSH private keys, sudo passwords, cluster configuration exports,
or anything from your local `~/.picluster/` data directory.

## Run the validation suite

Run the same checks that protect `main`:

```bash
python -m compileall -q .
gitleaks git . --config .gitleaks.toml --redact --no-banner
```

The dev extras also install `ruff`, `mypy`, and `pytest` for deeper local
checking (`ruff check .`, `mypy src`, `pytest`). Flashing and SSH features are
destructive by nature — test against disposable SD cards and lab nodes, never
against a disk or host you cannot afford to lose.

## Project layout

- `src/picluster/cli.py` — interactive menus and provisioning workflows
- `src/picluster/config.py` — cluster/app configuration and JSON persistence
- `src/picluster/ubuntu.py`, `cloudinit.py`, `oled.py` — Ubuntu Server flow
- `src/picluster/installer.py`, `ignition.py`, `firmware.py` — Fedora CoreOS flow
- `src/picluster/ssh_sync.py`, `connectivity.py`, `power.py`, `network.py` — node management
- `src/picluster/container.py`, `report.py` — runtime detection and reports
- `tests/` — pytest test suite
- `.github/workflows/` — CI, release-please, and binary build automation

## Pull request process

1. Create a branch from `main`.
2. Make the smallest complete change and update documentation.
3. Run the full validation suite above.
4. Use a [Conventional Commit](https://www.conventionalcommits.org/) PR title:
   `feat:`, `fix:`, `docs:`, `refactor:`, `ci:`, `test:`, or `chore:`.
5. Complete the pull request template and link the related public issue.
6. Wait for all required checks to pass, then squash-merge.

The PR title becomes the squash commit subject and drives release-please:
`fix:` creates a patch release, `feat:` creates a minor release, and a `!` or
`BREAKING CHANGE:` footer creates a breaking release.

## License

By contributing, you agree that your contributions are licensed under the
project's [GNU General Public License v3](LICENSE).
