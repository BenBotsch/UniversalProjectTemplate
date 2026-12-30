# Dashboard Data

Data model and exporter of the planned dashboard, which shows several repositories side by side.
The exporter writes one JSON snapshot per repository, and the dashboard reads only these files. This
directory exists only in the template until the dashboard gets its own repository.

| Path | Content |
|---|---|
| [`schemas/repository-snapshot.schema.json`](schemas/repository-snapshot.schema.json) | JSON Schema of a snapshot |
| [`exporter/export.py`](exporter/export.py) | Exporter |
| [`samples/`](samples/) | Invented snapshots, one per audit status, for tests of the user interface |

## Usage

Run both commands in a checkout of the template, in Bash or PowerShell 7. The token comes from
`GITHUB_TOKEN`, `GH_TOKEN` or `gh auth login`. Both commands only read from GitHub. Create the
directory `.tmp/` first if it does not exist; Git ignores it.

```text
python -I -m pip install ./tools/engineering-bootstrap
project-bootstrap audit --owner OWNER --format json > .tmp/audit.json
python -I dashboard/exporter/export.py --audit .tmp/audit.json --output .tmp/snapshots
```

The audit exits with `1` if a repository has findings; its report is complete nevertheless. The
exporter covers the repositories in `repositories` of the report, not the excluded ones. Its exit
code is `0` when all snapshots were written and `2` for invalid usage. It is `1` when the report
cannot be used, when the token is missing, invalid or out of requests, or when the snapshot of a
repository could not be created. In the last case the other snapshots are written. Existing files
of repositories without a new snapshot stay unchanged.

## Refresh

A snapshot is a copy of one point in time. Run both commands again to refresh it, for example once a
day; one repository needs about 15 requests in addition to the audit. `generated_at` is the time of
the export and `sources.audit.generated_at` the time of the audit, so show both. The exporter
replaces existing files but does not delete the snapshot of a repository that is gone; use an
empty directory to get rid of it.

## Unknown Values

`null` means unknown if `unavailable` lists the field or its parent. Otherwise there is nothing to
report, for example no release. Never show an unknown value as zero.

| Reason | Meaning |
|---|---|
| `not_configured` | The repository has no `.project/` configuration of the template |
| `invalid_configuration` | The configuration does not match its schema |
| `not_audited` | The audit has no result for the repository |
| `not_available` | GitHub has no such data, for example because the feature is off |
| `forbidden` | The token lacks the permission, or the feature is disabled |
| `request_failed` | The request failed or the reply was not understood |

## Privacy

Snapshots contain no titles or texts of issues, pull requests, commits or alerts and no messages of
GitHub or the audit. Secret findings appear only as a status. Mail addresses and GitHub tokens in the
remaining texts, such as the project description, are replaced with `***`. Snapshots of private
repositories still show private facts; do not commit or publish them.

## Fields and Sources

`config` is the `.project/` directory on the default branch, `audit` the report of `audit --owner`
and `api` the GitHub REST API. The schema has the same information in `x-source`.

| Field | Source | Content |
|---|---|---|
| `health.status` | audit | Result of the audit |
| `health.score` | audit | Health score. Never show it without security.critical_violations |
| `health.capped` | audit | A critical violation lowered the score |
| `health.indicators` | audit | Status per health indicator |
| `identity.project_name` | config | `project.name` of `project.yml` |
| `identity.purpose` | config | `project.description` of `project.yml` |
| `identity.project_status` | config | `project.status` of `project.yml` |
| `identity.stack` | config | `technology` of `project.yml` |
| `identity.visibility` | audit | Visibility on GitHub |
| `identity.archived` | audit | The repository is archived |
| `identity.version` | api | Tag of the latest release (`/releases/latest`) |
| `identity.default_branch` | api | Default branch on GitHub (`/repos/{repo}`) |
| `identity.url` | api | Web address (`/repos/{repo}`) |
| `identity.template` | audit | Template the repository was created from |
| `work_items` | api | Open issues, counted by label (`/issues`) |
| `delivery.open_pull_requests` | api | Open pull requests including drafts (`/pulls`) |
| `delivery.draft_pull_requests` | api | Open drafts (`/pulls`) |
| `delivery.review_requested` | api | Open pull requests that wait for a requested reviewer (`/pulls`) |
| `delivery.release_candidates` | api | Numbers of the open pull requests into the release branch of project.yml (`/pulls`) |
| `delivery.branch_protection` | audit | Indicator release_protection |
| `delivery.latest_release` | api | Latest full release (`/releases/latest`) |
| `ci_cd.branch` | api | Branch of the runs: the development branch of project.yml, else the default branch |
| `ci_cd.recent_runs` | api | Summary of the latest 50 workflow runs of the branch, without runs of forks (`/actions/runs`) |
| `ci_cd.workflows` | api | Newest of these runs per workflow (`/actions/runs`) |
| `ci_cd.artifacts` | api | Number of workflow artifacts that GitHub lists (`/actions/artifacts`) |
| `security.critical_violations` | audit | Failed critical indicators. Show them separately from the score |
| `security.dependabot_alerts` | api | Open alerts by severity (`/dependabot/alerts`) |
| `security.code_scanning_alerts` | api | Open alerts by security severity (`/code-scanning/alerts`) |
| `security.secret_findings` | audit | Indicator secret_findings; the findings are not exported |
| `security.security_configuration` | audit | Indicator security_configuration |
| `security.policy` | config | repository_settings.security of bootstrap.yml |
| `docs.readme` | audit | Indicator readme |
| `docs.index` | audit | Indicator docs_index |
| `docs.adrs` | api | Paths of the architecture decision records (`/contents/docs/architecture/adr`) |
| `docs.open_documentation_issues` | api | Open issues with the label type:documentation (`/issues`) |
| `agents.enabled` | config | `agents.enabled` of `project.yml` |
| `agents.instructions` | config | `agents.instructions` of `project.yml` |
| `agents.human_release_approval` | config | `agents.human_release_approval` of `project.yml` |
| `agents.issues` | api | Open issues per agent:* label (`/issues`) |
| `scripts` | config | Commands declared in scripts of workflow.yml, never inferred from files |

Two gaps are known:

- `scripts` is empty for now, because no version of `workflow.yml` can declare scripts yet. The
  exporter reads `id`, `command` and `approval` as soon as the schema allows them.
- There is no record of agent sessions, approvals and results yet, so `agents` shows only the
  configuration and the issues with `agent:*` labels.

## Versioning

Every change of the schema structure needs a new `snapshot_version`. A test compares the structure
with a fingerprint per version and fails if the version was not raised.

## Tests

```text
python -I -m pip install -r tools/engineering-bootstrap/requirements-dev.txt
python -I -m pytest dashboard/exporter
```
