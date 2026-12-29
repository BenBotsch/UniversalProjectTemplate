---
id: "ADR-0007"
title: "Release the template with release-please"
status: "accepted"
created_at: "2026-12-21"
related_issues: ["#68"]
---

# ADR-0007: Release the template with release-please

## Context

Releases 0.1.0 and 0.2.0 were prepared by hand: version numbers in four files, the changelog, the
tag and the GitHub release. The history already consists of Conventional Commits, so version and
changelog can be derived from it. A person must still approve every publication
(`releases.require_human_approval` in `.project/workflow.yml`), `main` accepts changes only
through pull requests, and during `0.x` breaking changes raise the minor version while features
and fixes raise the patch version.

## Decision

The template repository uses release-please. On every push to `main` it opens or updates a pull
request with the next version and the changelog; merging that pull request is the approval, after
which release-please creates the tag and the GitHub release. It authenticates as a GitHub App, so
that the checks run on its pull request.

The workflow and its configuration are template-only. Derived projects get the label-grouped
release notes (`.github/release.yml`) and the changelog check, and choose their own release
automation.

## Alternatives Considered

- semantic-release: it tags and publishes as soon as a commit reaches `main`, so it has no
  approval step without extra machinery, it commits the changelog to a protected branch and it
  starts versions at `1.0.0`.
- An own release script: it would repeat the version and changelog logic that release-please
  maintains.
- Continuing by hand: repetitive, and the version in one of the files is easy to forget.

## Consequences

- A GitHub App with write access to contents, issues and pull requests has to be kept; its private
  key is a secret of the environment `release`.
- `CHANGELOG.md` entries of released versions are generated from commit headers, so the
  header of every `feat`, `fix`, `perf` and `refactor` commit has to read well for users.
- The action has to be updated like every other pinned action and is added to the Actions
  allow-list.
- Release candidates are not produced; `releases.tag_pattern` allows only final releases.
