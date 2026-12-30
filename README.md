<!-- template-only:start -->
<h1 align="center">Universal Project Template</h1>

<div align="center">

**One starting point for projects that people and coding agents develop together.**

[![CI](https://github.com/BenBotsch/UniversalProjectTemplate/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/BenBotsch/UniversalProjectTemplate/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/tag/BenBotsch/UniversalProjectTemplate?label=release&sort=semver)](https://github.com/BenBotsch/UniversalProjectTemplate/releases)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776ab?logo=python&logoColor=white)
![Language: any](https://img.shields.io/badge/language-any-6f42c1)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[Documentation](docs/INDEX.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) ·
[Portfolio](https://portfolio.bennybotsch.workers.dev/en/)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="template-dev/readme/banner-dark.svg">
  <img src="template-dev/readme/banner.svg" alt="The five steps of the template: create, initialize, choose a profile, protect the branches and audit the repository.">
</picture>

</div>

A language-agnostic starting point for new GitHub repositories. It brings the rules, the checks and
the tool that sets the repository up.

To keep the rules of several coding agents in sync, see
[AgenticEngineeringTemplate](https://github.com/BenBotsch/AgenticEngineeringTemplate).

## Contents of This Template

- [What You Get](#what-you-get)
- [How the Template Works](#how-the-template-works)
- [Using This Template](#using-this-template)
- [The README of your project](#contents), from there to the end of the page

## What You Get

- **One rule set for people and agents.** `AGENTS.md` defines branches, commits, tests and the
  review after every implementation.
- **One required check.** The `quality-gate` job combines all checks; a skipped required check
  counts as failed.
- **Configuration as files.** `.project/` describes the project, its gates and its workflow, each
  file validated against a versioned schema.
- **Setup by command.** `project-bootstrap` shows a plan before it changes anything, and `audit`
  reports later how a repository differs from its configuration.
- **No prescribed language.** Technology profiles add the files for a concrete stack.

## How the Template Works

```mermaid
flowchart LR
    template[Template repository] -->|create| repo[New repository]
    repo -->|init| project[Named project]
    project -->|profile| stack[Project with a stack]
    config[".project/*.yml"] --> tool[project-bootstrap]
    tool -->|"configure-repo, apply-rulesets"| github[GitHub settings and rulesets]
    tool -->|audit| report[Drift and health score]
    stack --> gate[quality-gate]
    config --> gate
```

`init` turns the copy into your project, a profile adds the files of its stack, and `quality-gate`
checks every change from then on.

## Using This Template

To turn a repository created from this template into a project:

1. Create the repository from the template on GitHub and give it a description. The script in
   `scripts/bootstrap/` does this and synchronizes the labels; see its
   [README](scripts/bootstrap/README.md).
2. Clone the new repository, install the bootstrap tool from `tools/engineering-bootstrap/` of
   the clone and open an issue for the initialization.
3. Run `project-bootstrap init --repo <owner>/<name>` in the clone to review the plan, then again
   with `--apply --issue <number>`. It deletes the template-only files and this part of the
   README, replaces the placeholders, writes the license you choose and commits the result on a
   branch.
4. Push the branch and open a pull request to `develop`, so that you can review what the tool
   changed. Later work goes directly to `develop`. Then select a technology profile and fill in the
   sections below.

The tool's README in `tools/engineering-bootstrap/` describes the options of `init`.

Everything below is the README that your project starts with.
<!-- template-only:end -->

<h1 align="center">PROJECT_NAME</h1>

<div align="center">

PROJECT_DESCRIPTION

![CI](https://github.com/OWNER/REPOSITORY/actions/workflows/ci.yml/badge.svg?branch=develop)

</div>

Describe in two or three sentences which problem the project solves and for whom. Add badges for
the main dependencies, the release and the license to the header, and a logo or banner with a light
and a dark version.

## Contents

- [Overview](#overview)
- [How It Works](#how-it-works)
- [Installation](#installation)
- [Usage](#usage)
- [Results](#results)
- [Limits](#limits)
- [Project Layout](#project-layout)
- [Development](#development)
- [Documentation](#documentation)
- [Roadmap](#roadmap)
- [License](#license)

## Overview

Describe the main capabilities of the project, with one image that shows the result.

### Supported Platforms

List the operating systems, runtimes or devices the project supports.

### Technology Stack

List languages, frameworks and package managers. Keep this list consistent with
`technology` in [.project/project.yml](.project/project.yml).

## How It Works

Show the main components and how data flows between them, and link to the architecture section of
the [documentation index](docs/INDEX.md#architecture).

```mermaid
flowchart LR
    input[Input] --> core[Core logic] --> output[Output]
```

## Installation

Show the commands from a fresh clone to a working setup.

### Requirements

List the tools and versions needed to build and run the project.

## Usage

Show the shortest path to a running result, then the most common tasks with their commands and
output.

## Results

Show what the project achieves, with figures or tables, and say how each number was measured.

## Limits

Say what the project does not do and what the results do not show.

## Project Layout

| Path | Purpose |
|---|---|
| `.github/` | Issue forms, pull request template, CODEOWNERS, workflows, Dependabot, release notes |
| `.project/` | Machine-readable project metadata used by bootstrap, validation and the dashboard |
| `docs/` | Project documentation; start at [docs/INDEX.md](docs/INDEX.md) |
| `scripts/` | Bootstrap, CI and maintenance scripts |
| `tests/`, `examples/` | Optional, depending on the technology profile |
| `AGENTS.md` | Binding rules for contributors and coding agents |
| `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `SUPPORT.md`, `CHANGELOG.md` | Community and policy files |
| `LICENSE` | License of the project; see [License](#license) |
| `.editorconfig`, `.gitattributes`, `.gitignore` | Cross-platform formatting, line endings and ignore rules |

The template prescribes no programming language and no source layout. Language-specific files
such as `pyproject.toml`, `CMakeLists.txt` or `package.json` come from technology profiles.

## Development

Local setup, branches, commits and pull requests are described in [CONTRIBUTING.md](CONTRIBUTING.md). Read it
before you open an issue or a pull request. For questions, see [SUPPORT.md](SUPPORT.md).

### Tests and Quality

Every change runs through the quality gates defined in
[.project/quality-gates.yml](.project/quality-gates.yml). A required check that was skipped or is
not implemented counts as failed. The `quality-gate` job is the single required check; see the
[Quality Model](docs/governance/quality-model.md). The commands for local checks are listed in
[CONTRIBUTING.md](CONTRIBUTING.md#tests-and-checks).

### Security

Do not report vulnerabilities in public issues. Follow [SECURITY.md](SECURITY.md).

## Documentation

Start at [docs/INDEX.md](docs/INDEX.md). Rules for contributors and coding agents are in
[AGENTS.md](AGENTS.md).

## Roadmap

Planning happens in the GitHub Issues and milestones of
[OWNER/REPOSITORY](https://github.com/OWNER/REPOSITORY/issues).

## License

The template is licensed under the [MIT License](LICENSE). A project created from the template
receives this `LICENSE` file as a copy. Each project decides on its own license explicitly: keep
the MIT License with the project's copyright holder, or replace the file with another license.
