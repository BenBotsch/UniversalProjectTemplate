---
id: "ADR-0008"
title: "Work Directly on develop"
status: "accepted"
created_at: "2026-12-21"
related_issues: ["#69"]
---

# ADR-0008: Work Directly on develop

## Context

Every change needed a work branch and a pull request into `develop`, and a ruleset enforced both. The
projects built from this template have one maintainer who works with coding agents. There, the pull
request adds a branch, a merge and a synchronization per change, but no second person who reviews.
Other repositories of the same maintainer already work directly on `develop`.

## Decision

Regular work is committed to `develop` directly. `main` receives changes only through release and
hotfix pull requests, as before.

- A work branch with a pull request into `develop` is the exception: for a risky or long-running
  change, for parallel work on the same files, for outside contributors and Dependabot, or when the
  maintainer asks for one. [ADR-0004](0004-merge-policy.md) still decides how it is merged.
- Every implementation is checked by one review agent with fresh context before it is reported as
  done. The [Review Policy](../../governance/review-policy.md#agent-review) describes the review.
- `protection.direct_push_to_development` in `.project/bootstrap.yml` is `true`; the field is new in
  schema version `1.5`. `apply-rulesets` then protects `develop` only against deletion and force
  pushes. Without the field, pull requests stay required.

## Alternatives Considered

- **Keep pull requests for every change:** the required check runs before the merge, but each change
  costs a branch and a merge that nobody else looks at.
- **Bypass actors in the ruleset:** the rule would look strict and not apply to the person who makes
  almost every change.
- **Keep the required check without the pull request rule:** GitHub rejects a direct push when the
  commit has no successful check run yet, so nothing could be pushed.

## Consequences

- CI still runs on every push to `develop`, but only after the push. A failing run is fixed first,
  before other work continues.
- Commit messages reach `develop` as written. `commitlint` checks them in the release pull request
  into `main`, which is late, so each commit must be conventional from the start.
- The release pull request is the only enforced gate. `quality-gate` stays required on `main`.
- A project with several maintainers should set the field to `false` and `protection.mode` to `team`.
