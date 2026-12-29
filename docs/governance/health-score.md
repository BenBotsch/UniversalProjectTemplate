# Health Score

`project-bootstrap audit --repo OWNER/NAME` judges a repository with a score from 0 to 100 and
lists security violations separately. The audit only reads. It takes the configuration from the
local `.project/` directory and reads files from the default branch of the repository.
`project-bootstrap audit --owner OWNER` does the same for every repository of an owner, each with its
own configuration.

## Indicators

Each indicator is `pass`, `fail` or `unknown`. `unknown` means that the audit cannot determine the
answer; the indicator is then left out of the score.

| Indicator | Weight | Passes when | Unknown when |
|---|---|---|---|
| `readme` | 5 | `README.md` exists and is not empty | |
| `agent_instructions` | 10 | The file in `agents.instructions` exists, is not empty and, outside the template, contains no placeholder token | `agents.enabled` is `false` |
| `issue_templates` | 5 | The required files under `.github/ISSUE_TEMPLATE/` exist, plus one form named after each issue type in `workflow.yml`, for example `bug.yml` | `bootstrap.configure_issue_templates` is `false` |
| `labels` | 5 | No label drift | Label synchronization is disabled or the labels cannot be read |
| `branches` | 10 | The default and development branches match `project.yml` | The branches cannot be read |
| `ci_workflows` | 10 | The workflow file of every implemented gate in `quality-gates.yml` exists | No gate is implemented |
| `tests` | 15 | Never: see below. It fails when a language has no implemented test gate | A test gate is configured for every language, no language is set, or `quality.require_tests` is `false` |
| `security_configuration` (critical) | 15 | Actions permissions, workflow token and security features match `bootstrap.yml` | The settings cannot be read |
| `secret_findings` (critical) | 10 | There is no open secret scanning alert | Secret scanning is off or unavailable, or the token may not read alerts |
| `release_protection` (critical) | 10 | The rulesets of the default branch, development branch and release tags match | The plan offers no rulesets, they are disabled or not configured, or a required check never ran |
| `docs_index` | 5 | `docs/INDEX.md` lists every document under `docs/` and has no broken link | |

Indicators that need files are also `unknown` when GitHub cannot list the files of the default
branch, for example in an empty repository.

An indicator can also be `unknown` because a request to GitHub failed or GitHub truncated the file
list. The audit is then incomplete and exits with `1`, even if everything else passes. The detail of
the indicator gives the reason.

A successful check run does not show that tests were executed, so `tests` never passes. Verify test
execution in the workflow logs or in the coverage report.

The template has no release workflow. `release_protection` therefore checks what protects a
release: the rulesets of the release branch and the release tags, see
[Branch Protection](branch-protection.md).

## Score

The score is the weight of the passed indicators divided by the weight of all passed and failed
indicators, as a percentage rounded down. It is missing when no weighted indicator could be
determined. Read it together with the `unknown` indicators: they neither raise nor lower it.

## Security Violations

A failed critical indicator is a security violation. The report lists violations separately, limits
the score to `critical_score_cap` (49) and `audit` exits with `1`, even without drift. Passed
indicators cannot compensate a violation.

A feature that GitHub does not offer for the repository, such as rulesets in a private repository
on GitHub Free, is `unknown`, not a violation. The open secret alerts are only counted; the audit
asks GitHub to omit the secrets.

## Configuration

The weights and the cap are in the `health` section of `.project/bootstrap.yml`, which needs
`schema_version: "1.4"`. A weight of `0` removes an indicator from the score, but not from the
report or from the security violations. Which indicators are critical is fixed. Without the
section the report has the indicators and violations, but no score.

## Template Version

The report also compares `template.version` in `project.yml` with the latest release of
`template.source`: `current`, `outdated` or `unknown`. It is information only and changes neither
the score nor the exit code.
