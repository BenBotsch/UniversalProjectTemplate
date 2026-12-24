<!-- template-only:start -->
<h1 align="center">Universal Project Template</h1>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="template-dev/readme/banner-dark.svg">
    <img src="template-dev/readme/banner.svg" alt="The five steps of the template: create, initialize, choose a profile, protect the branches and audit the repository.">
  </picture>
</p>

A language-agnostic starting point for projects that people and coding agents develop together.
It brings the rules, the checks and the tool that sets up a new GitHub repository.

To keep the rules of several coding agents in sync, see
[AgenticEngineeringTemplate](https://github.com/BenBotsch/AgenticEngineeringTemplate).
More of my projects are on [my portfolio](https://portfolio.bennybotsch.workers.dev/en/).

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

## How It Works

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

<p align="center">PROJECT_DESCRIPTION</p>

<p align="center">
  <img src="https://github.com/OWNER/REPOSITORY/actions/workflows/ci.yml/badge.svg?branch=develop" alt="Status of the checks on develop">
</p>

[Features](#features) · [Architecture](#architecture) · [Quick Start](#quick-start) ·
[Development](#development) · [Documentation](#documentation) · [License](#license)

Describe in two or three sentences which problem the project solves and for whom. Add one image
that shows the result, with a light and a dark version.

## Features

Describe the main capabilities of the project.

## Architecture

Show the main components and how data flows between them, and link to the architecture section of
the [documentation index](docs/INDEX.md#architecture).

```mermaid
flowchart LR
    input[Input] --> core[Core logic] --> output[Output]
```

## Supported Platforms

List the operating systems, runtimes or devices the project supports.

## Technology Stack

List languages, frameworks and package managers. Keep this list consistent with
`technology` in [.project/project.yml](.project/project.yml).

## Requirements

List the tools and versions needed to build and run the project.

## Quick Start

Show the shortest path from a fresh clone to a running result.

## Development

Local setup, branches, commits and pull requests are described in [CONTRIBUTING.md](CONTRIBUTING.md).

## Tests and Quality

Every change runs through the quality gates defined in
[.project/quality-gates.yml](.project/quality-gates.yml). A required check that was skipped or is
not implemented counts as failed. The `quality-gate` job is the single required check; see the
[Quality Model](docs/governance/quality-model.md). The commands for local checks are listed in
[CONTRIBUTING.md](CONTRIBUTING.md#tests-and-checks).

## Project Structure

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

## Documentation

Start at [docs/INDEX.md](docs/INDEX.md). Rules for contributors and coding agents are in
[AGENTS.md](AGENTS.md).

## Roadmap

Planning happens in the GitHub Issues and milestones of
[OWNER/REPOSITORY](https://github.com/OWNER/REPOSITORY/issues).

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before you open an issue or a pull request. For questions,
see [SUPPORT.md](SUPPORT.md).

## Security

Do not report vulnerabilities in public issues. Follow [SECURITY.md](SECURITY.md).

## License

The template is licensed under the [MIT License](LICENSE). A project created from the template
receives this `LICENSE` file as a copy. Each project decides on its own license explicitly: keep
the MIT License with the project's copyright holder, or replace the file with another license.
