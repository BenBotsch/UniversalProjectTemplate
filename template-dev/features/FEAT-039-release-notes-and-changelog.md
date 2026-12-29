---
id: "FEAT-039"
title: "Configure Release Notes Categories and Changelog Process"
epic: "EPIC-09"
phase: 4
status: "implemented"
priority: "high"
effort: "s"
target_repo: "universal-project-template"
spec_refs: ["§9.3", "§9.4", "§9.5", "§17.4"]
dependencies: ["FEAT-008", "FEAT-012"]
blocked_by_decisions: []
agent_ready: true
related_issues: ["#68"]
created_at: "2026-11-10"
updated_at: "2026-12-29"
---

# FEAT-039: Configure Release Notes Categories and Changelog Process

## Objective

GitHub-generated release notes are grouped by labels, and `CHANGELOG.md` follows Keep a Changelog
with a documented, manual-first update process.

## Background

§9.5 gives the `.github/release.yml` example and warns that it does not compute a SemVer number.
§9.4 release structure (tags `vX.Y.Z`, categories, Keep a Changelog). §9.3 SemVer including the
special meaning of `0.y.z`.

## Scope

- `.github/release.yml`; changelog maintenance rules; a check that `CHANGELOG.md` has an
  `Unreleased` section.

### Out of Scope

- Version computation and automated changelog generation (`FEAT-040`).

## Deliverables

| Path | Description |
|---|---|
| `.github/release.yml` | §9.5 categories; plus `Security` (`impact:security`) and `Performance` (`impact:performance`), both placed before "Other Changes" |
| `docs/governance/branching-and-releases.md` (section) | "Changelog": who updates `Unreleased`, when it is cut, `0.y.z` interpretation |
| `scripts/ci/check_changelog.py` | Fails if `CHANGELOG.md` lacks `## [Unreleased]` or has malformed version headings |
| `tests/ci/test_check_changelog.py` | Valid, missing section, bad heading |

## Requirements

1. **R1:** Every label used in `release.yml` exists in `labels.yml` (checked by `check_labels.py` from `FEAT-008`).
2. **R2:** `skip-changelog` excludes PRs from notes.
3. **R3:** Changelog check runs in `quality.yml` as job `changelog-check`.

## Tasks

- [x] **T1:** `release.yml` and label consistency.
- [x] **T2:** Changelog checker and job.
- [x] **T3:** Documentation section.

## Acceptance Criteria

- [x] Release notes can be categorized via labels (§17.4).
- [x] `CHANGELOG.md` follows Keep a Changelog and is checked in CI.

## Verification

```text
python -I scripts/ci/check_changelog.py
python -I scripts/ci/check_labels.py
# Preview without creating a release or a draft:
gh api repos/<owner>/<repo>/releases/generate-notes -f tag_name=v0.2.1 -f target_commitish=main -f previous_tag_name=v0.1.0 --jq .body
```

## Implementation Notes

- `check_labels.py` did not read `release.yml` before; it does now, and
  `tests/ci/test_check_labels.py` runs that check in CI.
- The changelog check also accepts the headings that release-please writes (`FEAT-040`). In the
  template, `## [Unreleased]` stands below the releases, so that `init` keeps only that heading.
- Preview on 2026-12-29 with the command above: #58 (`type:feature`) is listed under Features, #63
  (`type:bug`) under Bug Fixes, #61 (`type:documentation`) under Documentation, and #55
  (`skip-changelog`) is left out. Breaking Changes, Security, Performance and Improvements were not
  shown, because no pull request in that range has their labels.
- Pull requests without a `type:*` or `impact:*` label are listed under Other Changes. Most older ones
  have none.

## Agent Notes

- **Allowed paths:** files listed above, `quality.yml` job, this feature file, backlog status.
- **Requires approval:** creating a draft release on GitHub.
- **Pitfalls:** Do not claim the notes determine the version number (§9.5).
