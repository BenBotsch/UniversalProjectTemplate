"""Audit every repository of an owner that was created from the template.

Each repository is compared with its own ``.project/`` configuration, read from its default
branch and validated against the schemas of the local checkout. The audit of a repository is the
same as ``audit --repo``; a repository that cannot be audited is recorded and does not stop the
others. Everything is read with GET requests.

The JSON layout is versioned by ``AUDIT_REPORT_VERSION`` and described by
``schemas/audit-report-<version>.schema.json`` in this package.
"""

from __future__ import annotations

import base64
import logging
from collections import Counter
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from engineering_bootstrap import __version__
from engineering_bootstrap.audit import run_audit
from engineering_bootstrap.config import CONFIG_NAMES, ConfigError, parse_config
from engineering_bootstrap.github import (
    GitHubClient,
    GitHubError,
    NotFoundError,
    PermissionDeniedError,
)
from engineering_bootstrap.health import FAIL, evaluate_health
from engineering_bootstrap.report import TOOL_NAME, Report

logger = logging.getLogger(__name__)

AUDIT_REPORT_VERSION = "1.0"

PASSED = "passed"
FINDINGS = "findings"
FAILED = "failed"
UNCONFIGURED = "unconfigured"
STATUSES = (PASSED, FINDINGS, FAILED, UNCONFIGURED)

# Few parallel requests keep the run below GitHub's secondary rate limits.
MAX_WORKERS = 3
# Requests of the hourly limit left to other users of the token. It also covers the audits that
# are already running when the limit is checked; one audit needs about 40 requests.
REQUEST_RESERVE = 200


@dataclass(frozen=True)
class RepositoryAudit:
    """Result for one repository.

    Attributes:
        name: Repository as ``OWNER/NAME``.
        visibility: Visibility on GitHub.
        archived: The repository is archived.
        template_source: ``template.source`` of its configuration, if known.
        template_version: ``template.version`` of its configuration, if known.
        report: Report of the audit, or None if it could not run.
        error: Why it could not run or is incomplete.
        configured: The repository has a configuration of the template.
    """

    name: str
    visibility: str
    archived: bool
    template_source: str | None = None
    template_version: str | None = None
    report: Report | None = None
    error: str = ""
    configured: bool = True

    @property
    def status(self) -> str:
        """``passed``, ``findings``, ``failed`` (not or only partly checked) or ``unconfigured``."""
        if not self.configured:
            return UNCONFIGURED
        if self.error or self.report is None or self.report.failed:
            return FAILED
        return PASSED if self.report.passed else FINDINGS

    @property
    def score(self) -> int | None:
        """Health score, or None if there is none."""
        health = self.report.health if self.report else None
        return health["score"] if health else None

    def to_dict(self) -> dict[str, Any]:
        """Return the entry of the JSON report."""
        return {
            "name": self.name,
            "visibility": self.visibility,
            "archived": self.archived,
            "template_source": self.template_source,
            "template_version": self.template_version,
            "status": self.status,
            "score": self.score,
            "error": self.error,
            "audit": self.report.to_dict() if self.report else None,
        }


@dataclass(frozen=True)
class Excluded:
    """A repository that was not audited on purpose, and why."""

    name: str
    reason: str


@dataclass(frozen=True)
class OwnerReport:
    """Aggregated result of ``audit --owner``.

    Attributes:
        owner: User or organization.
        private_included: At least one listed repository is not public. If False, there may be
            private ones that the token cannot see.
        repositories: One entry per covered repository, ordered by name.
        excluded: Repositories left out, ordered by name.
        generated_at: Time the report was created; injectable for tests.
    """

    owner: str
    private_included: bool
    repositories: Sequence[RepositoryAudit]
    excluded: Sequence[Excluded]
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def security_violations(self) -> list[dict[str, str]]:
        """The failed critical health indicators of all repositories."""
        return [
            {
                "repository": entry.name,
                "indicator": indicator["name"],
                "detail": indicator["detail"],
            }
            for entry in self.repositories
            if entry.report and entry.report.health
            for indicator in entry.report.health["indicators"]
            if indicator["critical"] and indicator["status"] == FAIL
        ]

    @property
    def summary(self) -> dict[str, int]:
        """Number of repositories per status and of the findings in them."""
        counts = Counter(entry.status for entry in self.repositories)
        return {
            "repositories": len(self.repositories),
            **{status: counts[status] for status in STATUSES},
            "excluded": len(self.excluded),
            "drift_items": sum(len(e.report.drift) for e in self.repositories if e.report),
            "security_violations": len(self.security_violations),
        }

    @property
    def passed(self) -> bool:
        """True if no repository has findings or could not be checked."""
        return all(entry.status in (PASSED, UNCONFIGURED) for entry in self.repositories)

    def to_dict(self) -> dict[str, Any]:
        """Return the report in the layout of the JSON schema."""
        return {
            "report_version": AUDIT_REPORT_VERSION,
            "tool": {"name": TOOL_NAME, "version": __version__},
            "owner": self.owner,
            "generated_at": self.generated_at.isoformat(timespec="seconds"),
            "private_included": self.private_included,
            "summary": self.summary,
            "security_violations": self.security_violations,
            "repositories": [entry.to_dict() for entry in self.repositories],
            "excluded": [{"name": e.name, "reason": e.reason} for e in self.excluded],
        }


def run_owner_audit(
    client: GitHubClient, owner: str, schema_dir: Path, *, include_all: bool = False
) -> OwnerReport:
    """Audit the repositories of an owner.

    Args:
        client: GitHub client; pass a read-only one.
        owner: Login of a user or organization.
        schema_dir: Local directory of the configuration schemas.
        include_all: Also cover archived repositories, templates and repositories without a
            configuration. The last ones are listed as ``unconfigured``.

    Returns:
        The aggregated report.

    Raises:
        GitHubError: If the repositories cannot be listed.
    """
    listed = sorted(_list_repositories(client, owner), key=lambda r: r["full_name"].lower())

    def audit(repository: dict[str, Any]) -> RepositoryAudit | Excluded:
        return _audit_repository(client, repository, schema_dir, include_all)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = list(pool.map(audit, listed))
    return OwnerReport(
        owner=owner,
        private_included=any(r["visibility"] != "public" for r in listed),
        repositories=[r for r in results if isinstance(r, RepositoryAudit)],
        excluded=[r for r in results if isinstance(r, Excluded)],
    )


def _list_repositories(client: GitHubClient, owner: str) -> Iterator[dict[str, Any]]:
    """Return the repositories of the owner that the token can see."""
    if client.get_json(f"/users/{owner}")["type"] == "Organization":
        return client.paginate(f"/orgs/{owner}/repos", params={"type": "all"})
    try:
        login = client.get_json("/user")["login"]
    except (NotFoundError, PermissionDeniedError):
        login = ""  # A token of an app has no user.
    if login.lower() != owner.lower():
        return client.paginate(f"/users/{owner}/repos", params={"type": "owner"})
    return client.paginate("/user/repos", params={"affiliation": "owner"})


def _audit_repository(
    client: GitHubClient, repository: dict[str, Any], schema_dir: Path, include_all: bool
) -> RepositoryAudit | Excluded:
    name = repository["full_name"]
    archived = bool(repository["archived"])
    visibility = repository["visibility"]
    if not include_all:
        if archived:
            return Excluded(name, "archived")
        if repository.get("is_template"):
            return Excluded(name, "template repository")

    source = version = None

    def failed(error: str) -> RepositoryAudit:
        return RepositoryAudit(name, visibility, archived, source, version, error=error)

    try:
        project = _read_file(client, name, "project")
        if project is None or not _is_from_template(project):
            if not include_all:
                return Excluded(name, "no .project/project.yml with template.source")
            return RepositoryAudit(name, visibility, archived, configured=False)
        if (remaining := _remaining_requests(client)) is not None and remaining < REQUEST_RESERVE:
            return failed(
                f"not audited: only {remaining} API requests are left in this hour, and"
                f" {REQUEST_RESERVE} are kept in reserve"
            )
        texts = {"project": project}
        for config_name in CONFIG_NAMES:
            if config_name not in texts:
                text = _read_file(client, name, config_name)
                if text is not None:
                    texts[config_name] = text
        config = parse_config(texts, schema_dir)
        source = config.files["project"]["template"]["source"]
        version = config.files["project"]["template"]["version"]
        changes = run_audit(client, name, config)
        health = evaluate_health(client, name, config, changes)
    except (ConfigError, ValueError) as exc:
        return failed(f"invalid configuration: {exc}")
    except GitHubError as exc:
        return failed(str(exc))
    except Exception as exc:
        # One unexpected repository must not lose the results of all others.
        logger.exception("audit of %s failed", name)
        return failed(f"unexpected {type(exc).__name__}: {exc}")
    report = Report(
        "audit",
        "dry-run",
        name,
        changes,
        health=health.to_dict(),
        unchecked=health.unchecked,
    )
    error = f"could not check: {', '.join(health.unchecked)}" if health.unchecked else ""
    return RepositoryAudit(name, visibility, archived, source, version, report, error)


def _remaining_requests(client: GitHubClient) -> int | None:
    """Return the requests left in this hour, or None if the server has no limit."""
    try:
        # This request does not count against the limit.
        return int(client.get_json("/rate_limit")["resources"]["core"]["remaining"])
    except NotFoundError:
        return None


def _read_file(client: GitHubClient, repo: str, config_name: str) -> str | None:
    """Return a configuration file of the default branch, or None if it does not exist."""
    try:
        body = client.get_json(f"/repos/{repo}/contents/.project/{config_name}.yml")
    except NotFoundError:
        return None
    return base64.b64decode(body["content"]).decode("utf-8")


def _is_from_template(project: str) -> bool:
    """Whether ``project.yml`` names a template; an unreadable file counts, so it is reported."""
    try:
        data = yaml.safe_load(project)
    except yaml.YAMLError:
        return True
    template = data.get("template") if isinstance(data, dict) else None
    return isinstance(template, dict) and bool(template.get("source"))


def render_owner_text(report: OwnerReport) -> str:
    """Render the report for a terminal: security violations first, then one line per repository."""
    lines = [f"project-bootstrap audit --owner {report.owner}"]
    if not report.private_included:
        lines.append("Only public repositories were found; the token may not see private ones.")
    if violations := report.security_violations:
        lines.append("Security violations:")
        lines += [f"  {v['repository']}  {v['indicator']}: {v['detail']}" for v in violations]
    lines.append("Repositories:")
    width = max(map(len, STATUSES))
    for entry in report.repositories:
        score = "score -" if entry.score is None else f"score {entry.score}/100"
        parts = [score]
        if entry.report:
            parts.append(f"{len(entry.report.drift)} drift item(s)")
            if unchecked := entry.report.summary["failed"]:
                parts.append(f"{unchecked} failed")
        if entry.error:
            parts.append(entry.error)
        lines.append(f"  {entry.status:<{width}}  {entry.name}: {', '.join(parts)}")
    if not report.repositories:
        lines.append("  none")
    if report.excluded:
        lines.append("Excluded (--include-all covers them):")
        lines += [f"  {entry.name}: {entry.reason}" for entry in report.excluded]
    summary = ", ".join(f"{n} {key.replace('_', ' ')}" for key, n in report.summary.items())
    lines.append(f"Summary: {summary}")
    lines.append(
        "Nothing was changed. For the drift items use --format json, or audit --repo in a checkout"
        " of the repository; run the fix commands only there."
    )
    return "\n".join(lines) + "\n"
