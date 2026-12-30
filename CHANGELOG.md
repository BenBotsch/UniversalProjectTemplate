# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html). Release tags
use the scheme `vX.Y.Z`.

<!-- template-only:start -->
<!--
release-please writes each new release above the newest version below; do not add entries by hand.
The "Unreleased" heading stays under this block, because a derived project keeps only that part.
The lint rules are off because generated entries use other list markers and blank lines.
-->
<!-- markdownlint-disable MD004 MD012 -->

## [0.2.0] - 2026-12-21

Adds the repository audit with a health score.

### Added

- `project-bootstrap audit --repo` reports, without writing, how a repository differs from its
  configuration and which command fixes each difference.
- `audit` computes a health score with separately listed security violations and compares the
  template version with the latest release. The weights are in the new `health` section of
  `bootstrap.yml`.
- End-to-end tests of the bootstrap flow against a mock GitHub API.

### Changed

- `project-bootstrap validate` also runs the repository validation of the checkout given by
  `--path`. The unimplemented `--repo` option is removed; `audit` checks the live repository.
- `bootstrap.yml` uses `schema_version` 1.4. Older versions are still valid; `audit` then reports
  the indicators without a score. See the migration note in `.project/README.md`.
- The JSON report of `project-bootstrap` uses `report_version` 1.1, which adds the optional
  `health` object.

### Fixed

- `project-bootstrap init` reports a rejected GitHub request, such as a missing permission, and
  exits with code `1` instead of ending with a traceback.
- A second `project-bootstrap init` no longer replaces the license or the copyright holder of
  an initialized project with the configured defaults; `--license` changes them.

### Known Limitations

- `project-bootstrap audit` does not detect that an initialization never reached the default
  branch.
- The end-to-end tests do not run against a live GitHub repository yet.
- `python` is the only technology profile.
- Rulesets may be unavailable for private repositories on GitHub Free.
- CodeQL is not configured.
- Python tool dependencies are pinned without hashes.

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

<!-- markdownlint-enable MD004 MD012 -->
<!-- template-only:end -->

## [Unreleased]

<!-- template-only:start -->
<!--
Written by hand before release-please was introduced. Move these entries into the first release
pull request; see "Release Automation" in docs/governance/branching-and-releases.md.
-->

### Added

- Release notes are grouped by labels (`.github/release.yml`), and the job `changelog-check`
  checks the headings of this file.
- Live end-to-end suite of the bootstrap flow against a public and a private test repository,
  started by hand with the workflow `bootstrap-e2e.yml`.
- `protection.direct_push_to_development` in `bootstrap.yml` lets work reach the development branch
  without a pull request. `apply-rulesets` then protects the branch only against deletion and force
  pushes.
- `AGENTS.md` requires a review agent after every implementation and forbids `Co-Authored-By`
  trailers of coding agents.
- The documentation policy describes one README structure for all projects, and the README follows it.

### Changed

- Regular work is committed directly to `develop`; work branches are the exception.
- `bootstrap.yml` uses `schema_version` 1.5. Older versions are still valid and keep pull requests
  required on the development branch. See the migration note in `.project/README.md`.
<!-- template-only:end -->
