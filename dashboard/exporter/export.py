"""Export one dashboard snapshot per repository of an owner audit.

The input is the JSON report of ``project-bootstrap audit --owner``. Each snapshot combines it with
the ``.project/`` files of the repository and the GitHub API; everything is read with GET requests.
The layout is described by ``dashboard/schemas/repository-snapshot.schema.json``.

A value that could not be read is null and listed in ``unavailable`` with a reason code. Messages of
GitHub, titles and texts of issues are never copied, because they may contain personal data.

Exit codes: ``0`` all snapshots were written, ``1`` a snapshot is missing, the audit report is
unusable, or the token is missing, invalid or out of requests, ``2`` invalid usage.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from engineering_bootstrap.config import CONFIG_NAMES, ConfigError, ProjectConfig, parse_config
from engineering_bootstrap.github import (
    AuthenticationError,
    GitHubClient,
    GitHubError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    RedactingFilter,
    resolve_token,
)
from jsonschema import Draft202012Validator

SNAPSHOT_VERSION = "1.0"
AUDIT_REPORT_VERSION = "1.0"

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_SCHEMA = ROOT / "dashboard/schemas/repository-snapshot.schema.json"
CONFIG_SCHEMAS = ROOT / ".project/schemas"

RUN_WINDOW = 50
SEVERITIES = ("critical", "high", "medium", "low")
ADR_DIRECTORY = "docs/architecture/adr"
ADR_FILE = re.compile(r"(?!0000-)\d{4}-.+\.md")
REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
LABEL_VALUE = re.compile(r"[a-z0-9-]+")
# Matches only from the start of a word and without backtracking, so a long word stays cheap.
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]++@(?:[\w-]+\.)+[A-Za-z]{2,}")

NOT_CONFIGURED = "not_configured"
INVALID_CONFIGURATION = "invalid_configuration"
NOT_AUDITED = "not_audited"
NOT_AVAILABLE = "not_available"
FORBIDDEN = "forbidden"
REQUEST_FAILED = "request_failed"


class _Unavailable:
    """Collects the fields without a value and the reason for each."""

    def __init__(self) -> None:
        self.entries: list[dict[str, str]] = []

    def add(self, reason: str, *fields: str) -> None:
        self.entries += [{"field": field, "reason": reason} for field in fields]

    def read[T](self, fetch: Callable[[], T], *fields: str) -> T | None:
        """Return the result of an API read, or None after recording why it is missing.

        Raises:
            AuthenticationError: If the token is invalid; every other read would fail as well.
            RateLimitError: If no requests are left.
        """
        try:
            return fetch()
        except (AuthenticationError, RateLimitError):
            raise
        except NotFoundError:
            reason = NOT_AVAILABLE
        except PermissionDeniedError:
            reason = FORBIDDEN
        except (GitHubError, httpx.HTTPError, LookupError, TypeError, ValueError, AttributeError):
            # Also a reply with an unexpected layout: it must not stop the other repositories.
            reason = REQUEST_FAILED
        self.add(reason, *fields)
        return None


def build_snapshot(
    client: GitHubClient, entry: dict[str, Any], audited_at: str, now: datetime
) -> dict[str, Any]:
    """Build the snapshot of one repository.

    Args:
        client: GitHub client; pass a read-only one.
        entry: Entry of ``repositories`` in the owner audit report.
        audited_at: ``generated_at`` of the audit report.
        now: Time of the snapshot.

    Returns:
        A document that matches the snapshot schema.

    Raises:
        AuthenticationError: If the token is invalid.
        RateLimitError: If no requests are left.
    """
    name = entry["name"]
    api = f"/repos/{name}"
    missing = _Unavailable()
    config = _read_config(client, entry, missing)
    settings = missing.read(
        lambda: _pick(client.get_json(api), "default_branch", "html_url", "has_issues"),
        "identity.default_branch",
        "identity.url",
    )
    # GitHub also answers 404 for a repository that the token cannot see.
    visible = settings is not None
    default_branch = settings["default_branch"] if settings else None
    release = missing.read(
        lambda: _latest_release(client, api, visible), "identity.version", "delivery.latest_release"
    )
    issue_fields = ("work_items", "docs.open_documentation_issues", "agents.issues")
    issues = None
    if settings and not settings["has_issues"]:
        # The API would return an empty list, which reads as "no open issues".
        missing.add(NOT_AVAILABLE, *issue_fields)
    else:
        issues = missing.read(lambda: _open_issue_labels(client, api), *issue_fields)
    if entry["status"] == "failed" and entry["template_source"] is None:
        missing.add(NOT_AUDITED, "identity.template.source", "identity.template.version")
    health = (entry["audit"] or {}).get("health")
    if health is None:
        missing.add(
            NOT_AUDITED,
            "health.score",
            "health.capped",
            "health.indicators",
            "identity.template.status",
            "delivery.branch_protection",
            "security.critical_violations",
            "security.secret_findings",
            "security.security_configuration",
            "docs.index",
            "docs.readme",
        )
    indicators = {i["name"]: i["status"] for i in health["indicators"]} if health else {}
    project = config.files["project"] if config else None
    snapshot = {
        "snapshot_version": SNAPSHOT_VERSION,
        "generated_at": now.isoformat(timespec="seconds"),
        "repository": name,
        "sources": {
            "audit": {"report_version": AUDIT_REPORT_VERSION, "generated_at": audited_at},
            "config": f"{name}/.project/",
            "api": api,
        },
        "health": {
            "status": entry["status"],
            "score": entry["score"],
            "capped": health["capped"] if health else None,
            "indicators": indicators if health else None,
        },
        "identity": _identity(entry, project, settings, release, health),
        "work_items": _work_items(issues),
        "delivery": {
            **_pull_requests(client, api, project, missing),
            "branch_protection": indicators.get("release_protection"),
            "latest_release": release,
        },
        "ci_cd": _ci_cd(client, name, project, default_branch, missing),
        "security": {
            "critical_violations": health["critical_violations"] if health else None,
            "dependabot_alerts": missing.read(
                lambda: _severities(
                    alert["security_vulnerability"]["severity"]
                    for alert in client.paginate(
                        f"{api}/dependabot/alerts", params={"state": "open"}
                    )
                ),
                "security.dependabot_alerts",
            ),
            "code_scanning_alerts": missing.read(
                lambda: _severities(
                    alert["rule"].get("security_severity_level")
                    for alert in client.paginate(
                        f"{api}/code-scanning/alerts", params={"state": "open"}
                    )
                ),
                "security.code_scanning_alerts",
            ),
            "secret_findings": indicators.get("secret_findings"),
            "security_configuration": indicators.get("security_configuration"),
            "policy": _security_policy(config),
        },
        "docs": {
            "readme": indicators.get("readme"),
            "index": indicators.get("docs_index"),
            "adrs": missing.read(lambda: _adrs(client, api, visible), "docs.adrs"),
            "open_documentation_issues": None
            if issues is None
            else sum("type:documentation" in labels for labels in issues),
        },
        "agents": {
            "enabled": project["agents"]["enabled"] if project else None,
            "instructions": project["agents"]["instructions"] if project else None,
            "human_release_approval": project["agents"]["human_release_approval"]
            if project
            else None,
            "issues": None if issues is None else _label_counts(issues, "agent"),
        },
        "scripts": None if config is None else _scripts(config.files["workflow"]),
        "unavailable": missing.entries,
    }
    return _redact(snapshot)


def _read_config(
    client: GitHubClient, entry: dict[str, Any], missing: _Unavailable
) -> ProjectConfig | None:
    """Return the validated ``.project/`` files of the default branch."""
    fields = (
        "identity.project_name",
        "identity.purpose",
        "identity.project_status",
        "identity.stack",
        "delivery.release_candidates",
        "security.policy",
        "agents.enabled",
        "agents.instructions",
        "agents.human_release_approval",
        "scripts",
    )
    if entry["status"] == "unconfigured":
        missing.add(NOT_CONFIGURED, *fields)
        return None

    def fetch() -> ProjectConfig | None:
        texts = {}
        for name in CONFIG_NAMES:
            try:
                body = client.get_json(f"/repos/{entry['name']}/contents/.project/{name}.yml")
            except NotFoundError:
                continue
            texts[name] = base64.b64decode(body["content"]).decode("utf-8")
        try:
            return parse_config(texts, CONFIG_SCHEMAS)
        except ConfigError:
            missing.add(INVALID_CONFIGURATION, *fields)
            return None

    return missing.read(fetch, *fields)


def _identity(
    entry: dict[str, Any],
    project: dict[str, Any] | None,
    settings: dict[str, Any] | None,
    release: dict[str, Any] | None,
    health: dict[str, Any] | None,
) -> dict[str, Any]:
    technology = ("languages", "frameworks", "platforms", "package_managers")
    return {
        "project_name": project["project"]["name"] if project else None,
        "purpose": project["project"]["description"] if project else None,
        "project_status": project["project"]["status"] if project else None,
        "stack": _pick(project["technology"], *technology) if project else None,
        "visibility": entry["visibility"],
        "archived": entry["archived"],
        "version": release["tag"] if release else None,
        "default_branch": settings["default_branch"] if settings else None,
        "url": settings["html_url"] if settings else None,
        "template": {
            "source": entry["template_source"],
            "version": entry["template_version"],
            "status": health["template"]["status"] if health else None,
        },
    }


def _latest_release(client: GitHubClient, api: str, visible: bool) -> dict[str, Any] | None:
    try:
        release = client.get_json(f"{api}/releases/latest")
    except NotFoundError:
        if not visible:
            raise
        return None  # The repository has no release.
    return {
        "tag": release["tag_name"],
        "published_at": release["published_at"],
        "url": release["html_url"],
    }


def _open_issue_labels(client: GitHubClient, api: str) -> list[set[str]]:
    """Return the label names of every open issue; the API lists pull requests as issues too."""
    issues = client.paginate(f"{api}/issues", params={"state": "open"})
    return [
        {label["name"] for label in issue["labels"]}
        for issue in issues
        if "pull_request" not in issue
    ]


def _label_counts(issues: Iterable[set[str]], group: str) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for labels in issues:
        for label in labels:
            prefix, _, value = label.partition(":")
            if prefix == group and LABEL_VALUE.fullmatch(value):
                counts[value] += 1
    return dict(sorted(counts.items()))


def _work_items(issues: list[set[str]] | None) -> dict[str, Any] | None:
    if issues is None:
        return None
    return {
        "open": len(issues),
        "by_type": _label_counts(issues, "type"),
        "by_priority": _label_counts(issues, "priority"),
        "by_status": _label_counts(issues, "status"),
        "by_effort": _label_counts(issues, "effort"),
        "agent_ready": sum("agent:ready" in labels for labels in issues),
    }


def _pull_requests(
    client: GitHubClient, api: str, project: dict[str, Any] | None, missing: _Unavailable
) -> dict[str, Any]:
    names = ("open_pull_requests", "draft_pull_requests", "review_requested")
    fields = [f"delivery.{name}" for name in names]
    if project:
        fields.append("delivery.release_candidates")

    def fetch() -> dict[str, Any]:
        pulls = list(client.paginate(f"{api}/pulls", params={"state": "open"}))
        candidates = None
        if project:
            release_branch = project["repository"]["default_branch"]
            candidates = sorted(p["number"] for p in pulls if p["base"]["ref"] == release_branch)
        return {
            "open_pull_requests": len(pulls),
            "draft_pull_requests": sum(bool(p["draft"]) for p in pulls),
            "review_requested": sum(
                bool(p["requested_reviewers"] or p["requested_teams"]) for p in pulls
            ),
            "release_candidates": candidates,
        }

    return missing.read(fetch, *fields) or dict.fromkeys((*names, "release_candidates"))


def _ci_cd(
    client: GitHubClient,
    name: str,
    project: dict[str, Any] | None,
    default_branch: str | None,
    missing: _Unavailable,
) -> dict[str, Any]:
    api = f"/repos/{name}"
    branch = project["repository"]["development_branch"] if project else default_branch
    fields = ("ci_cd.recent_runs", "ci_cd.workflows")
    runs = None
    if branch is None:
        missing.add(REQUEST_FAILED, "ci_cd.branch", *fields)
    else:
        runs = missing.read(
            lambda: [
                _run(run)
                for run in client.get_json(
                    f"{api}/actions/runs", params={"branch": branch, "per_page": RUN_WINDOW}
                )["workflow_runs"]
                # The branch filter also matches a branch with the same name in a fork.
                if (run["head_repository"] or {}).get("full_name", "").lower() == name.lower()
            ],
            *fields,
        )
    return {
        "branch": branch,
        "recent_runs": None if runs is None else _run_summary(runs),
        "workflows": None if runs is None else _latest_runs(runs),
        "artifacts": missing.read(
            lambda: client.get_json(f"{api}/actions/artifacts", params={"per_page": 1})[
                "total_count"
            ],
            "ci_cd.artifacts",
        ),
    }


def _run(run: dict[str, Any]) -> dict[str, Any]:
    duration = None
    if run["status"] == "completed":
        started, ended = (
            datetime.fromisoformat(run[key]) for key in ("run_started_at", "updated_at")
        )
        duration = max(0, round((ended - started).total_seconds()))
    return {
        "name": run["name"],
        "status": run["status"],
        "conclusion": run["conclusion"],
        "started_at": run["run_started_at"],
        "duration_seconds": duration,
        "url": run["html_url"],
        "workflow_id": run["workflow_id"],
    }


def _run_summary(runs: list[dict[str, Any]]) -> dict[str, Any]:
    completed = [run for run in runs if run["status"] == "completed"]
    success = sum(run["conclusion"] == "success" for run in completed)
    failure = sum(
        run["conclusion"] in ("failure", "timed_out", "startup_failure") for run in completed
    )
    durations = [run["duration_seconds"] for run in completed]
    return {
        "total": len(runs),
        "success": success,
        "failure": failure,
        "other": len(completed) - success - failure,
        "in_progress": len(runs) - len(completed),
        "average_duration_seconds": round(sum(durations) / len(durations)) if durations else None,
    }


def _latest_runs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the newest run of each workflow; the API lists the newest run first."""
    latest: dict[int, dict[str, Any]] = {}
    for run in runs:
        latest.setdefault(run["workflow_id"], run)
    entries = [{k: v for k, v in run.items() if k != "workflow_id"} for run in latest.values()]
    return sorted(entries, key=lambda run: run["name"] or "")


def _severities(levels: Iterable[str | None]) -> dict[str, int]:
    counts = Counter(level if level in SEVERITIES else "other" for level in levels)
    return {level: counts[level] for level in (*SEVERITIES, "other")}


def _security_policy(config: ProjectConfig | None) -> dict[str, bool] | None:
    """Return the declared security features; an older configuration declares none."""
    if config is None:
        return None
    return dict(config.files["bootstrap"].get("repository_settings", {}).get("security", {}))


def _adrs(client: GitHubClient, api: str, visible: bool) -> list[str]:
    try:
        listing = client.get_json(f"{api}/contents/{quote(ADR_DIRECTORY)}")
    except NotFoundError:
        if not visible:
            raise
        return []
    return sorted(item["path"] for item in listing if ADR_FILE.fullmatch(item["name"]))


def _scripts(workflow: dict[str, Any]) -> list[dict[str, str]]:
    """Return the commands declared in ``workflow.yml``; nothing is inferred from other files."""
    return [_pick(script, "id", "command", "approval") for script in workflow.get("scripts", [])]


def _pick(data: dict[str, Any], *names: str) -> dict[str, Any]:
    return {name: data[name] for name in names}


def _redact(value: Any) -> Any:
    """Remove mail addresses, credential-like values and invalid characters from every text."""
    if isinstance(value, dict):
        return {key: _redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        # YAML can contain lone surrogates, which cannot be written as UTF-8.
        text = value.encode("utf-8", "replace").decode("utf-8")
        return EMAIL.sub("***", RedactingFilter().redact(text))
    return value


def load_audit(path: Path) -> dict[str, Any]:
    """Read and validate the owner audit report.

    Raises:
        ValueError: If the file is no valid report of the supported version.
        OSError: If the file cannot be read.
    """
    # utf-8-sig: Windows PowerShell writes a byte order mark when it redirects output.
    report = json.loads(path.read_text(encoding="utf-8-sig"))
    schema_file = f"schemas/audit-report-{AUDIT_REPORT_VERSION}.schema.json"
    schema = (resources.files("engineering_bootstrap") / schema_file).read_text(encoding="utf-8")
    error = next(Draft202012Validator(json.loads(schema)).iter_errors(report), None)
    if error is not None:
        raise ValueError(f"no owner audit report {AUDIT_REPORT_VERSION}: {error.json_path}")
    for entry in report["repositories"]:
        # The name becomes a file name and a part of API paths.
        if not REPOSITORY.fullmatch(entry["name"]):
            raise ValueError(f"invalid repository name {entry['name']!r}")
    return report


def write_snapshot(directory: Path, snapshot: dict[str, Any]) -> Path:
    """Validate a snapshot and replace its file in one step."""
    schema = json.loads(SNAPSHOT_SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(snapshot)
    path = directory / f"{snapshot['repository'].partition('/')[2]}.json"
    temporary = path.with_name(f"{path.name}.tmp")
    text = json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
    temporary.write_text(text, encoding="utf-8", newline="\n")
    temporary.replace(path)
    return path


def main(argv: Sequence[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    """Run the exporter and return the exit code; tests pass a mock transport."""
    parser = argparse.ArgumentParser(description="Export dashboard snapshots. Reads GitHub only.")
    parser.add_argument(
        "--audit",
        type=Path,
        required=True,
        help="JSON report of 'project-bootstrap audit --owner OWNER --format json'",
    )
    parser.add_argument("--output", type=Path, required=True, help="directory of the snapshots")
    args = parser.parse_args(argv)
    try:
        report = load_audit(args.audit)
        token = resolve_token()
    except (OSError, ValueError, AuthenticationError) as exc:
        print(f"cannot export: {exc}", file=sys.stderr)
        return 1
    args.output.mkdir(parents=True, exist_ok=True)
    failed = 0
    with GitHubClient(token, transport=transport, read_only=True) as client:
        for entry in report["repositories"]:
            try:
                snapshot = build_snapshot(client, entry, report["generated_at"], datetime.now(UTC))
                path = write_snapshot(args.output, snapshot)
            except (AuthenticationError, RateLimitError) as exc:
                print(f"export stopped at {entry['name']}: {exc}", file=sys.stderr)
                return 1
            except Exception as exc:
                # The content of one repository must not stop the export of the others.
                print(f"no snapshot of {entry['name']}: {type(exc).__name__}", file=sys.stderr)
                failed += 1
                continue
            print(f"{path.as_posix()}: {len(snapshot['unavailable'])} field(s) unavailable")
    print(f"{len(report['repositories']) - failed} snapshot(s) written, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
