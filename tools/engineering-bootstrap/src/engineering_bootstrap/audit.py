"""Report how a repository differs from its configuration, without writing anything.

The audit plans every resource as a dry run. A change is drift if the resource would create or
update something, or if its details name an expected and an actual value, as for a setting that
no command can write. Other ``skipped`` changes, such as features the plan does not offer or
labels that are not configured, are not drift.

The details of a drift entry are ``drift``, ``expected``, ``actual`` and ``fix``.
"""

from __future__ import annotations

import json
import shlex
from dataclasses import replace
from pathlib import Path
from typing import Any

from engineering_bootstrap.config import ProjectConfig
from engineering_bootstrap.engine import RESOURCE_KEY, Action, Change, Engine, Resource
from engineering_bootstrap.github import GitHubClient
from engineering_bootstrap.resources import branches, labels, repo_settings, rulesets

# The command that writes the changes of each resource.
FIX_COMMANDS = {
    labels.RESOURCE_NAME: "sync-labels",
    branches.RESOURCE_NAME: "configure-repo",
    repo_settings.RESOURCE_NAME: "configure-repo",
    rulesets.RESOURCE_NAME: "apply-rulesets",
}


def run_audit(
    client: GitHubClient, repo: str, config: ProjectConfig, config_path: Path | None = None
) -> list[Change]:
    """Compare a repository with its configuration.

    Args:
        client: GitHub client; pass a read-only one.
        repo: Repository as ``OWNER/NAME``.
        config: The configuration the repository should match.
        config_path: Value of ``--config`` to repeat in the fix commands, or None for the default.

    Returns:
        One change per checked item. Drift entries carry the details described above.

    Raises:
        ValueError: If the configuration lacks a section that a resource needs.
    """
    resources: list[Resource] = [
        branches.BranchResource(
            client,
            repo,
            branches.spec_from_config(config.files["project"]),
            create_development_branch=config.bootstrap["create_develop_branch"],
        ),
        repo_settings.RepoSettingsResource(
            client, repo, repo_settings.settings_from_config(config.files)
        ),
        rulesets.RulesetResource(
            client, repo, rulesets.rulesets_from_config(config.files), allow_unprotected=True
        ),
    ]
    changes = []
    if config.bootstrap.get("synchronize_labels", True):
        specs = labels.specs_from_config(config.files["labels"])
        resources.insert(0, labels.LabelResource(client, repo, specs))
    else:
        reason = "disabled by bootstrap.synchronize_labels"
        changes.append(Change(labels.RESOURCE_NAME, RESOURCE_KEY, Action.SKIPPED, reason))
    changes.extend(Engine(resources).run(apply=False))
    return [_describe(change, repo, config_path) for change in changes]


def _describe(change: Change, repo: str, config_path: Path | None) -> Change:
    """Turn a planned change into a drift entry, or return it unchanged if it is none."""
    if change.action is Action.CREATE:
        expected, actual = "present", "missing"
    elif "expected" in change.details:
        expected, actual = change.details["expected"], change.details["actual"]
    else:
        # An audit reports the missing protection; it does not accept it.
        return replace(change, reason=change.reason.removesuffix(rulesets.ACCEPTED_SUFFIX))
    fix = change.details.get("fix") or _fix_command(change.resource, repo, config_path)
    reason = f"expected {_show(expected)}, actual {_show(actual)}; fix: {fix}"
    details = {"drift": True, "expected": expected, "actual": actual, "fix": fix}
    return replace(change, reason=reason, details=details)


def _fix_command(resource: str, repo: str, config_path: Path | None) -> str:
    config = "" if config_path is None else f" --config {shlex.quote(config_path.as_posix())}"
    return f"project-bootstrap {FIX_COMMANDS[resource]} --repo {repo}{config} --apply"


def _show(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
