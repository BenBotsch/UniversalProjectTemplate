# Development Workflow

This is the path of a change from issue to release. The details of each step are in the linked
documents.

## Regular Changes

1. **Specify the issue.** Fill in the issue form, complete triage and set `status:ready`; see
   [Issue Management](issue-management.md#triage-procedure).
2. **Update `develop`** and set the issue to `status:in-progress`. Create a branch only for the
   exceptions named in the [Branch Model](branching-and-releases.md#branch-model).
3. **Implement and run the checks** listed in
   [CONTRIBUTING.md](../../CONTRIBUTING.md#tests-and-checks).
4. **Get the change reviewed** by a review agent and fix the confirmed findings; see
   [Agent Review](review-policy.md#agent-review).
5. **Commit to `develop`** in small steps with [Conventional Commits](commit-conventions.md) and
   `Refs: #<number>`. On a work branch, open a pull request against `develop` instead, fill in every
   section of the template and merge it with the configured
   [merge strategy](branching-and-releases.md#merge-strategy).
6. **Push after approval and watch CI.** Fix a failing run before you continue with other work. Close
   the issue if its acceptance criteria are met; commits on `develop` do not close it automatically.

## Releases

<!-- The numbering continues the steps above. -->
<!-- markdownlint-disable MD029 -->
7. **Test the release candidate** from a defined state of `develop`, optionally on a
   `release/X.Y.Z` branch.
8. **Open a release pull request into `main`** and get it approved against the
   [release criteria](branching-and-releases.md#release-criteria).
9. **Tag the release** as `vX.Y.Z`, only on the approved release commit on `main`.
10. **Build, attest and publish the artifacts** in CI, and update the
    [changelog](../../CHANGELOG.md).
11. **Synchronize `main` into `develop`**, including hotfixes and release fixes; see
    [Synchronizing `main` into `develop`](branching-and-releases.md#synchronizing-main-into-develop).
<!-- markdownlint-enable MD029 -->

## Hotfixes

An urgent fix of released code starts from `main` instead of `develop`:

1. Create `hotfix/<issue-number>-<summary>` from `main`.
2. Open the pull request against `main`; the release criteria apply.
3. Tag and publish a patch release.
4. Synchronize `main` into `develop`.
