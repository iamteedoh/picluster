# Contributing to picluster

Thank you for your interest in picluster. Before opening an issue or pull
request, please read this policy so nobody wastes time.

## Maintenance expectations

This project is solo-maintained in spare time on a **best-effort** basis. There
is no SLA, guaranteed response timeline, or commercial support.

## What we accept: bug fixes only (issue first)

External pull requests are **only accepted for confirmed bug fixes**:

1. Search existing [Issues](https://github.com/iamteedoh/picluster/issues)
   and [Discussions](https://github.com/iamteedoh/picluster/discussions)
   first.
2. Open a [Bug Report](https://github.com/iamteedoh/picluster/issues/new?template=bug_report.yml)
   with clear reproduction steps and redacted environment details.
3. **Wait for the maintainer to confirm the bug** (adds the `confirmed` or
   `accepted` label) before writing code.
4. Reference the confirmed issue in your pull request body using a GitHub closing
   keyword (for example, `Fixes #123`).

**Unsolicited pull requests** — including feature PRs, speculative refactors,
or PRs that do not link an open `confirmed` or `accepted` issue — **are closed
automatically without review**.

## Feature requests (GitHub Discussions only)

Do not open GitHub Issues or pull requests for feature requests.

- Propose new features and enhancements in
  [GitHub Discussions (Ideas)](https://github.com/iamteedoh/picluster/discussions/categories/ideas).
- Ask usage questions in
  [GitHub Discussions (Q&A)](https://github.com/iamteedoh/picluster/discussions/categories/q-a).
- If the maintainer decides to adopt an idea, it will be promoted to a tracked
  issue. External feature PRs are only considered if an issue is explicitly
  labeled `accepted`.

## Forking is welcomed and encouraged

This project is free software under the [GNU Affero General Public License v3.0](LICENSE).
If you need a feature that is out of scope here, **please fork the repository
and customize it for your workflow**.

- **No support for forks:** Bugs, questions, or build issues from modified forks
  cannot be supported in this repository.
- **Distinguish your fork:** In line with AGPLv3 §7(b)/(c) and good open-source
  etiquette, rename or clearly distinguish modified forks so users do not
  confuse them with official releases or report fork bugs upstream.

## AI-assisted contributions

You are 100% responsible for every line of code you submit, regardless of what
tools helped write it.

- **Mandatory disclosure:** Complete the **AI Assistance Disclosure** section in
  the pull request template honestly.
- **Strict quality bar:** You must understand every line changed, keep the diff
  minimal and strictly scoped to the confirmed issue, and locally run and verify
  the full validation suite below before opening a PR.
- **Zero tolerance for unverified AI output:** Speculative, bloated, unverified,
  or hallucinated AI-generated PRs will be closed immediately without review,
  and repeat offenders may be blocked from the repository.
- **Clean git history:** Do not include AI co-author trailers or attribution
  boilerplate in commit messages or PR titles.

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
- `.github/workflows/` — CI validation, PR policy gate, release-please, and binary build automation

## Pull request process

1. Confirm there is an open issue labeled `confirmed` or `accepted`.
2. Create a focused branch from `main`.
3. Make the smallest complete fix, add or update focused tests, and update docs
   only where relevant.
4. Run the full validation suite locally and record your verification in the PR.
5. Use a [Conventional Commit](https://www.conventionalcommits.org/) PR title
   (`fix:`, `docs:`, `test:`, `refactor:`, `ci:`, `chore:`). The PR title
   becomes the squash commit subject and drives `release-please`.
6. Complete every section of `.github/pull_request_template.md`, including
   `Fixes #<issue>` and the AI Assistance Disclosure.
7. Include `SPDX-License-Identifier: AGPL-3.0-or-later` within the first 8 lines
   of any newly added source file.
8. Wait for CI checks to pass (external fork CI runs require maintainer
   approval).

## Security vulnerabilities

**Do not open public issues or pull requests for security vulnerabilities.**
Follow [SECURITY.md](SECURITY.md) to report vulnerabilities privately.

## License (inbound = outbound)

By submitting a pull request, patch, or other contribution to this repository,
you confirm that you have the right to contribute the work and agree that your
contributions are licensed under the project's
[GNU Affero General Public License v3.0](LICENSE) (inbound = outbound, no CLA
required).
