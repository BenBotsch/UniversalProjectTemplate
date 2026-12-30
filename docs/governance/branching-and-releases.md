# Branching and Releases

The repository uses a simplified GitFlow with a release branch `main` and an integration branch
`develop`. The model is configured in [`.project/workflow.yml`](../../.project/workflow.yml); this
document explains it. If the two disagree, the configuration is authoritative and this document is
corrected.

## Branch Model

| Branch | Purpose | Created from | Merged into |
|---|---|---|---|
| `main` | Released, stable code; default branch | Initial | Receives release and hotfix pull requests |
| `develop` | Regular work, committed directly | `main` | `main` through a release pull request |
| `feature/*` | Exception: new functionality that needs its own branch | `develop` | `develop` |
| `fix/*` | Exception: bug fix that needs its own branch | `develop` | `develop` |
| `chore/*` | Exception: maintenance that needs its own branch | `develop` | `develop` |
| `hotfix/*` | Urgent fix of released code | `main` | `main`, then synchronized into `develop` |
| `release/*` | Optional release stabilization | `develop` | `main`, then synchronized into `develop` |

Regular work goes to `develop` without a branch, as decided in
[ADR-0008](../architecture/adr/0008-direct-work-on-develop.md). Use a work branch for a risky or
long-running change, for parallel work on the same files, and for contributions from outside.

### Creating `develop`

In a project created from this template, `develop` is created from that project's own `main`.
Do not rely on branches copied from the template; they do not share a meaningful history with
the new repository.

```text
git switch main
git pull --ff-only origin main
git switch -c develop
git push -u origin develop
```

`main` stays the default branch. Pull requests from work branches target `develop` explicitly.

## Branch Names

```text
<purpose>/<issue-number>-<short-kebab-case-summary>
release/<X.Y.Z>
```

| Work | Branch | Pull request target |
|---|---|---|
| Feature for issue #42 | `feature/42-document-cropping` | `develop` |
| Bug fix for issue #77 | `fix/77-empty-input` | `develop` |
| Maintenance for issue #88 | `chore/88-ci-refactor` | `develop` |
| Hotfix for issue #105 | `hotfix/105-credential-leak` | `main` |
| Release 1.4.0 | `release/1.4.0` | `main` |

Branch names must match `branching.branch_name_pattern` in `workflow.yml`:

```text
^((feature|fix|hotfix|chore)/[0-9]+-[a-z0-9]+(-[a-z0-9]+)*|release/[0-9]+\.[0-9]+\.[0-9]+)$
```

The summary is lowercase kebab-case without leading, trailing or double hyphens. Documentation,
CI and refactoring work uses `chore/` or the branch type of the issue; the commit type still says
`docs`, `ci` or `refactor`. A branch without an issue number is an exception that needs a reason
in the pull request.

## Merge Strategy

| Pull request | Strategy | Reason |
|---|---|---|
| Work branch into `develop` | Squash merge | One conventional commit per pull request; the title becomes the commit message |
| Release into `main` | Merge commit | Keeps the commits of `develop` in the history of `main` |
| Hotfix into `main` | Squash merge | One conventional commit per hotfix, like work branches into `develop` |
| Synchronization of `main` into `develop` | Merge commit | `develop` must contain every commit of `main`; a squash would make the branches diverge |

The strategy is decided in
[ADR-0004](../architecture/adr/0004-merge-policy.md) and
[ADR-0005](../architecture/adr/0005-squash-hotfixes.md); it is configured in
`pull_requests.merge_strategy` in `workflow.yml`. Rebase merges are disabled. Before a project
changes the strategy, record a new ADR in [`docs/architecture/adr/`](../architecture/adr/README.md)
and update the configuration and this section together. GitHub cannot enforce a merge method per
source branch, so the person who merges picks the method from this table.

## Synchronizing `main` into `develop`

Two branches mean extra synchronization work. After each of these events, open a pull request
from `main` into `develop` and merge it with a merge commit:

- A release pull request was merged into `main`, so that `develop` contains the release commit
  and any release fixes.
- A hotfix was merged into `main`.
- A Dependabot security update was merged into `main`. Dependabot version updates can target
  `develop`, but security update pull requests target the default branch.

Resolve conflicts in the synchronization pull request, never by force-pushing either branch.

## Dependency Updates

[`.github/dependabot.yml`](../../.github/dependabot.yml) configures Dependabot version updates:

- Version update pull requests target `develop`, are opened weekly and carry the labels
  `area:ci-cd` and `type:task`.
- Their commit messages and titles start with `ci(deps):`, so they follow the commit conventions.
- The template configures only the `github-actions` ecosystem. Add an ecosystem such as `pip`,
  `npm` or `docker` only when the project contains its manifest files. Use only labels that exist
  in `.project/labels.yml`.
- Security update pull requests ignore `target-branch` and always target the default branch
  (`main`). After merging one, synchronize `main` into `develop` as described in
  [Synchronizing `main` into `develop`](#synchronizing-main-into-develop).

## Semantic Versioning

Versions follow [Semantic Versioning 2.0.0](https://semver.org/):

| Change | Example | Triggered by |
|---|---|---|
| Patch | `1.0.0` → `1.0.1` | `fix`, `perf` and other changes without new functionality |
| Minor | `1.0.0` → `1.1.0` | `feat` |
| Major | `1.0.0` → `2.0.0` | Breaking change (`!` or `BREAKING CHANGE:`) |
| Release candidate | `1.1.0-rc.1` | Optional pre-release before a final release |

**Versions `0.y.z`** mark initial development; the public interface is not stable. During `0.x`:

- A breaking change increments the minor version, for example `0.3.2` → `0.4.0`.
- New functionality and fixes increment the patch version, for example `0.3.2` → `0.3.3`.
- `1.0.0` is released when the public interface is declared stable.

Tags have the form `vX.Y.Z` (`releases.tag_pattern` in `workflow.yml`). The pattern currently
allows only final releases; using release-candidate tags requires extending it first.

## Release Structure

- `main` contains released code only. A tag `vX.Y.Z` is created only on the approved release
  commit on `main`.
- Release notes are generated from pull request labels and grouped as configured in
  [`.github/release.yml`](../../.github/release.yml): breaking changes, security,
  performance, features, bug fixes, improvements, documentation and other changes. A pull request with
  `skip-changelog` is left out. A change committed directly to `develop` has no label; take it from
  `CHANGELOG.md`. The notes do not determine the version number.
- [CHANGELOG.md](../../CHANGELOG.md) follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
- Release artifacts are built reproducibly in CI, not on a developer machine.
- Release candidates and staged publication are optional.
- Packages document target platforms, minimum versions, checksums, SBOM or attestation and
  license information.
- A human approves every publication.

## Changelog

- Whoever makes a notable change adds it to the `Unreleased` section of
  [CHANGELOG.md](../../CHANGELOG.md) in the same commit or pull request.
- The person who prepares a release moves those entries into a new section
  `## [X.Y.Z] - YYYY-MM-DD` and leaves an empty `Unreleased` section above it.
- During `0.x` the version follows the rules in [Semantic Versioning](#semantic-versioning):
  features and fixes raise the patch version, breaking changes the minor version.
- The job `changelog-check` fails if the `Unreleased` section is missing or stands between two
  releases, or if a version heading is malformed (`python -I scripts/ci/check_changelog.py`).

<!-- template-only:start -->
## Release Automation

The template repository releases itself with
[release-please](https://github.com/googleapis/release-please)
([ADR-0007](../architecture/adr/0007-release-please.md)). Derived projects do not inherit the
workflow, its configuration or the releases of the template.

1. A pull request from `develop` into `main` is merged with a merge commit. Give it a title of the
   type `chore`, so that it adds no changelog entry of its own.
2. `.github/workflows/release-please.yml` opens or updates a pull request into `main` with the
   next version, the changelog entries and the version in `.project/project.yml` and in the
   bootstrap tool. It derives both from the Conventional Commits since the last release.
3. A maintainer reviews that pull request and merges it with a merge commit. Nothing is released
   before this merge.
   For the first release, the maintainer first moves the hand-written entries below `Unreleased` in
   `CHANGELOG.md` into the new version section, on the branch of the pull request. A later push to
   `main` can overwrite that edit, so merge directly afterwards.
4. The same workflow then creates the tag `vX.Y.Z` and the GitHub release. Its notes come from the
   description of the release pull request, that is from the commits, and not from the labels in
   `.github/release.yml`. After the first release, the maintainer adds the hand-written entries to the
   notes of the GitHub release as well.
5. [Synchronize `main` into `develop`](#synchronizing-main-into-develop).

Versions follow the rules above, including `0.x`. This replaces the first two rules under
[Changelog](#changelog): apart from the first release, do not edit the version or the changelog by
hand. To change a release pull request, change the commits or add a `Release-As: X.Y.Z` footer to
a commit. The configuration is in `release-please-config.json`, the current version in
`.release-please-manifest.json`. Release candidates are not produced.

### Setup

The workflow job is skipped until the repository variable `RELEASE_APP_CLIENT_ID` is set. A pull
request opened with the built-in workflow token starts no checks, so a GitHub App is needed:

1. Create a GitHub App with the repository permissions *Contents*, *Issues* and *Pull requests*
   set to *Read and write*, without a webhook, and install it on this repository only.
2. Add `<app-name>[bot]` to `pull_requests.automation_authors` in `.project/workflow.yml` and bring
   the change to `main`. Without it, `quality-gate` rejects the release pull request because of its
   branch name and the missing issue. Derived projects inherit the entry; it has no effect there,
   because the app is installed on this repository only.
3. Update the Actions allow-list with `project-bootstrap configure-repo`.
4. Create the environment `release`, restrict its deployment branches to `main` and add the
   private key of the app as its secret `RELEASE_APP_PRIVATE_KEY`.
5. Set the repository variable `RELEASE_APP_CLIENT_ID` to the client ID of the app. This comes last,
   because it activates the workflow.
<!-- template-only:end -->

## Release Criteria

A release is approved only if all of these are true:

1. All required checks succeeded; a skipped check does not count as passed.
2. The version number fits the changes, and the changelog is updated.
3. There are no unresolved critical security findings.
4. Breaking changes are clearly documented.
5. Compatibility with the supported platforms is documented.
6. The artifacts are unambiguously linked to the tagged commit.
7. A rollback or hotfix plan is available.
8. An authorized person, or a protected approval mechanism, approved the release.

## Branch Protection

| Rule | `main` | `develop` |
|---|---|---|
| Prevent direct pushes | Yes | No |
| Require a pull request before merge | Yes | No |
| Require the `quality-gate` check | Yes | No; it runs after every push |
| Require resolved conversations | Yes | No |
| Prevent force pushes | Yes | Yes |
| Prevent deletion | Yes | Yes |
| Require review | Depends on team size | No |
| Require release approval | Yes | Not applicable |

The column for `develop` applies while `protection.direct_push_to_development` in `bootstrap.yml` is
`true`. Otherwise `develop` has the same rules as `main`, without the release approval.

`quality-gate` is the only required status check; it fails when a gate that applies was skipped,
failed or is not implemented. Do not require individual jobs, because GitHub treats a skipped job
as passed. See the [Quality Model](quality-model.md#enforcement-in-ci).

Whether these rules can be **enforced** depends on repository visibility and the GitHub plan.
Branch protection and rulesets are available for public repositories on GitHub Free, but may be
unavailable for private repositories on the same plan. Where a rule cannot be enforced
technically, it is an organizational rule that every contributor follows; do not report it as
enforced. Check the current plan conditions before setting up protection. Review rules for small
teams are described in the [Review Policy](review-policy.md). How `project-bootstrap
apply-rulesets` enforces these rules, and what it reports where it cannot, is described in
[Branch Protection](branch-protection.md).
