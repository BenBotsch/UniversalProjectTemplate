# Review Policy

Every change to `develop` is checked by a review agent or a reviewer, and every change to `main` goes
through a pull request. Review makes sure that the change does what its issue asks for, nothing else,
and that the reported evidence is real.

## Agent Review

After an implementation, the agent that wrote it starts one review agent with fresh context, for
example a subagent or a new session:

- **Input:** the diff, the issue with its acceptance criteria and the checks that were run. The
  reasoning of the author is left out, because a reviewer who knows it tends to confirm it.
- **Task:** look for errors, missing tests, violated rules and unrelated changes. The review agent
  reads and runs checks, but does not edit files.
- **Result:** findings with file, line, severity and a concrete failure. The author verifies each one,
  fixes the confirmed ones and runs the affected checks again.
- **Limit:** one review per change. A second one is useful only after a substantial rework.

The result is evidence, not an approval. Changes under [Elevated Attention](#elevated-attention) are
also shown to the maintainer before the push. Typo and formatting changes need no agent review.

## What Reviewers Check

- The change satisfies the acceptance criteria of the linked issue and contains no unrelated
  changes.
- The pull request title follows the [commit conventions](commit-conventions.md) and the target
  branch matches the [branch model](branching-and-releases.md#branch-names).
- Every section of the pull request template is filled in. "Tests Executed" contains commands
  that were actually run and their actual results.
- Tests cover the changed behavior, including relevant failure paths. No test was removed,
  skipped or weakened to make the pull request pass.
- Affected documentation is updated, and significant decisions are recorded as ADRs.
- The release-relevant labels on the pull request are correct: the `type:*` label,
  `impact:breaking` or `impact:security` where they apply, and `skip-changelog` for changes without
  user-visible effect.

The author resolves or answers every review conversation before merge.

## Elevated Attention

Some changes can weaken the safeguards of the repository itself. Review them line by line, and do
not approve them without understanding every effect:

- CI and automation: `.github/workflows/` and other files in `.github/`.
- Project configuration: `.project/`, including labels, quality gates and branch rules.
- Secrets, tokens, permissions and access rights, including `permissions:` blocks in workflows.
- Release mechanics: versioning, tagging, publishing and changelog generation.
- Security policy: `SECURITY.md`.
- Architecture decisions: `docs/architecture/`.

These paths are listed in `pull_requests.elevated_review_paths` in
[`.project/workflow.yml`](../../.project/workflow.yml) and in
[`.github/CODEOWNERS`](../../.github/CODEOWNERS).

## Changes by Agents

Pull requests prepared by coding agents follow the same review rules as any other. An agent never
approves its own potentially sensitive changes. It merges its own pull requests only under a
[standing merge approval](agent-permissions.md#standing-merge-approval); unless its scope
includes the elevated review paths above, a human reviews and merges changes to them. The
boundaries are defined in [AGENTS.md](../../AGENTS.md#agent-boundaries).

## Solo Development

A project with a single maintainer works directly on `develop` with the agent review above and uses
pull requests for releases, hotfixes and work branches. For these pull requests:

- GitHub does not count an author's own approval as a review. Do not require approving reviews or
  code owner approval on a solo account, or every merge blocks.
- CI checks and the pull request template remain mandatory; they are the review evidence.
- Before merging, the maintainer reviews the complete diff of the pull request, with the
  checklist above.
- Manual approval rules must not assume that a second person exists.
- In private repositories on GitHub Free, branch protection may not be enforceable. Treat the
  rules as organizational rules and do not claim technical enforcement.

When a second maintainer joins, set `protection.direct_push_to_development` to `false` and require one
approving review from someone other than the author.
