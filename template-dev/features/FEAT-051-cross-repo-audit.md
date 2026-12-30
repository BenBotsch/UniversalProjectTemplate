---
id: "FEAT-051"
title: "Audit All Repositories of an Owner"
epic: "EPIC-11"
phase: 5
status: "implemented"
priority: "medium"
effort: "m"
target_repo: "engineering-bootstrap"
spec_refs: ["§13.7", "§13.8", "§15.4"]
dependencies: ["FEAT-029"]
blocked_by_decisions: []
agent_ready: true
related_issues: []
created_at: "2026-11-10"
updated_at: "2026-12-29"
---

# FEAT-051: Audit All Repositories of an Owner

## Objective

`project-bootstrap audit --owner OWNER` runs the single-repo audit across all repositories derived
from the template and writes one aggregated report.

## Background

§13.7 proposes `audit --owner OWNER`. §13.8 Phase D: central management of all repositories and
dashboard connection. §15.4 health score per repository.

## Scope

- Discovery of derived repos (by `.project/project.yml` `template.source` or topic), aggregation,
  JSON output for the dashboard.

### Out of Scope

- Fixing drift automatically across repos.

## Deliverables

| Path | Description |
|---|---|
| `src/engineering_bootstrap/commands/audit_owner.py` | Discovery, parallel audit with rate-limit budget, aggregation |
| `schemas/audit-report.schema.json` | Versioned report schema consumed by `FEAT-052` |
| `tests/commands/test_audit_owner.py` | Mixed repos, archived repos skipped, permission errors per repo |

## Requirements

1. **R1:** Read-only; no write calls.
2. **R2:** Per-repo failures are recorded and do not abort the run.
3. **R3:** Archived and non-derived repos are excluded unless `--include-all`.
4. **R4:** Security-critical findings are listed separately (§15.4).

## Tasks

- [x] **T1:** Discovery and aggregation.
- [x] **T2:** Report schema and tests.

## Acceptance Criteria

- [x] An owner with three test repos yields one report with three entries and correct scores.

## Verification

```text
python -m pytest tools/engineering-bootstrap/tests/commands/test_audit_owner.py
project-bootstrap audit --owner <test-owner> --format json
```

## Implementation Notes

- **Layout:** the tool has no `commands/` package. The code is in
  `src/engineering_bootstrap/audit_owner.py`, the schema in
  `src/engineering_bootstrap/schemas/audit-report-1.0.schema.json` and the tests are in
  `tests/test_audit_owner.py`.
- Discovery uses `template.source` in `.project/project.yml` of the default branch, not a topic.
  GitHub templates are excluded like archived repositories.
- Each repository is compared with its own configuration. The schemas come from the local
  checkout, because a schema of an audited repository is untrusted input for the validator.
- A repository whose checks were interrupted by an API error is `failed`, not `passed`. YAML aliases
  and paths with dot segments are refused, because the audited configuration is untrusted input.
- With `--include-all`, repositories without a configuration are listed as `unconfigured` and do
  not affect the exit code; there is nothing to compare them with.
- The acceptance criterion is covered by a test with a mocked owner of three repositories, whose
  scores equal those of the single audits.
- Live runs on 2026-12-29 against the account of the maintainer (19 repositories, read-only): the
  template passed with 100 points under `--include-all`, and `upt-smoke-python` was recorded as
  failed, because its `bootstrap.yml` is older than schema 1.1.

## Agent Notes

- **Allowed paths:** command module, schema, tests, this feature file, backlog status.
- **Requires approval:** none (read-only).
- **Pitfalls:** Watch secondary rate limits when auditing many repos in parallel.
