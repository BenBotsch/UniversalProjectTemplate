# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html). Release tags
use the scheme `vX.Y.Z`.

## [Unreleased]

<!-- template-only:start -->
### Added

- `project-bootstrap audit --repo` reports, without writing, how a repository differs from its
  configuration and which command fixes each difference.
- `audit` computes a health score with separately listed security violations and compares the
  template version with the latest release. The weights are in the new `health` section of
  `bootstrap.yml` (`schema_version` 1.4).

### Changed

- `project-bootstrap validate` also runs the repository validation of the checkout given by
  `--path`. The unimplemented `--repo` option is removed; `audit` will cover the live repository.

### Fixed

- `project-bootstrap init` reports a rejected GitHub request, such as a missing permission, and
  exits with code `1` instead of ending with a traceback.
- A second `project-bootstrap init` no longer replaces the license or the copyright holder of
  an initialized project with the configured defaults; `--license` changes them.
<!-- template-only:end -->

<!-- template-only:start -->
## [0.1.0] - 2026-12-21

First release of the template.

### Added

- Repository foundation: community and policy files, documentation index and architecture
  decision records.
- Agent rules in `AGENTS.md`, thin adapter files and governance documents for the agent workflow,
  permissions, reviews, security and quality.
- Issue forms, label taxonomy, issue validation workflow, pull request template and CODEOWNERS.
- Machine-readable project configuration in `.project/` with JSON Schemas and a validator.
- CI with repository, pull request and commit validation, secret scanning, checks of action
  pinning and the Actions allow-list, and a single required `quality-gate` check.
- Dependabot version updates for GitHub Actions and the pinned Python tools, with a seven-day
  cooldown.
- `scripts/bootstrap/New-ProjectRepository.ps1` to create a repository from the template.
- `project-bootstrap` CLI with `init`, `apply-profile`, `validate`, `sync-labels`,
  `configure-repo` and `apply-rulesets`.
- Technology profile mechanism and the `python` profile (uv, Ruff, mypy, pytest, build,
  pip-audit and an optional figure check with FigureKit).

### Changed

- **Breaking** for repositories created from `main` before this release: `quality-gate` is the
  only required status check, `quality.yml` and `pr-validation.yml` run only as reusable
  workflows called by `ci.yml`, and `quality-gates.yml` needs `schema_version` 1.1 or later.

### Requirements

- `project-bootstrap` needs Python 3.12 or later.
- `New-ProjectRepository.ps1` needs Windows PowerShell 5.1 or PowerShell 7, the GitHub CLI and the
  `powershell-yaml` module.
- CI is tested on `ubuntu-latest` only.

### Known Limitations

- `project-bootstrap audit` and `validate --repo` are not implemented.
- `python` is the only technology profile.
- Rulesets may be unavailable for private repositories on GitHub Free.
- CodeQL is not configured.
- Python tool dependencies are pinned without hashes.
<!-- template-only:end -->
