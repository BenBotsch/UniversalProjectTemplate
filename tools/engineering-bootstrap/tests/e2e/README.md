# Bootstrap End-to-End Tests

| Suite | File | Runs | Needs |
|---|---|---|---|
| Mock | `test_bootstrap_flow.py` | On every pull request (job `bootstrap-tool` in `ci.yml`) and locally | Nothing |
| Live | `test_live.py` | On demand (workflow `bootstrap-e2e.yml`) or locally | Two test repositories and a token |

Run both from `tools/engineering-bootstrap`. Without the repository variables the live tests are
skipped:

```text
python -I -m pytest tests/e2e
```

## What the Live Suite Does

For each test repository it copies the current template into a temporary directory, runs `init`
and `validate` there and applies `sync-labels`, `configure-repo` and `apply-rulesets`. A second
run of the three commands must change nothing, and `audit` must report no drift.

It does not push, so it does not cover the merge of the initialization. The files on GitHub stay
those of the test repository, so the audit's exit code and health score are not checked.

## Test Repositories

| Variable | Repository | Visibility |
|---|---|---|
| `UPT_E2E_PUBLIC_REPOSITORY` | `upt-smoke-public` | Public |
| `UPT_E2E_PRIVATE_REPOSITORY` | `upt-smoke-python` | Private; rulesets are reported as `UNPROTECTED` on GitHub Free |

Both belong to a user account, not to an organization. Create them from the template, so that
GitHub records the template as their source, and give each a description; `init` fails without
one. The suite
refuses a repository whose name does not start with `upt-smoke-` or whose visibility differs.

The `quality-gate` ruleset check is only required after CI has reported once on the branch.

## Setup of the Workflow

A maintainer does this; it creates a credential.

1. Create a fine-grained personal access token with an expiry of 7 days and access to the two
   test repositories only. Repository permissions:

   | Permission | Access | Used for |
   |---|---|---|
   | Administration | Read and write | Settings, Actions permissions, rulesets, Dependabot |
   | Issues | Read and write | Labels |
   | Contents | Read and write | Development branch |
   | Secret scanning alerts | Read | `audit` |

2. Create the environment `e2e-live` in the template repository. Restrict its deployment branches
   to `main` and `develop` and add yourself as a required reviewer. `develop` accepts direct
   pushes, so without a reviewer everyone with write access can use the token.
3. Store the token as the environment secret `E2E_TOKEN`, never as a repository secret.

Renew the token before a run once it has expired. A token of a GitHub App does not work:
`configure-repo`, `apply-rulesets` and `audit` require `permissions.admin` on the repository,
which GitHub reports for users.

## Run

GitHub offers a manual run only once the workflow file is on the default branch.

```text
gh workflow run bootstrap-e2e.yml --ref develop
```

To run locally, set the two variables to `OWNER/NAME`. The token is taken from `GITHUB_TOKEN`,
`GH_TOKEN` or `gh auth token`, and it needs the permissions above.

```text
python -I -m pytest tests/e2e/test_live.py -v
```

## Cleanup

The repositories have fixed names and are reused, so there is nothing to delete after a run. The
settings, labels and rulesets stay as the template configures them. pytest keeps the temporary
clones of its last three runs in the system's temporary directory.

To withdraw access, revoke the token.
