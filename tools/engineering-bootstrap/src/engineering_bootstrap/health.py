"""Judge the health of a repository after an audit (specification section 15.4).

Each indicator is ``pass``, ``fail`` or ``unknown``. ``unknown`` means that the audit cannot
determine the answer, for example whether tests really ran, and leaves the indicator out of the
score. The score is the passed share of the weights of the determined indicators, rounded down.

A failed critical indicator is a security violation. It is listed separately and caps the score,
so that passed indicators cannot compensate it. Which indicators are critical is fixed here; the
weights and the cap come from ``health`` in ``bootstrap.yml``.

Files are read from the default branch of the repository. Everything is read with GET requests.
"""

from __future__ import annotations

import base64
import posixpath
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol
from urllib.parse import quote

from engineering_bootstrap.config import ProjectConfig
from engineering_bootstrap.engine import RESOURCE_KEY, Action, Change
from engineering_bootstrap.github import GitHubError, NotFoundError, PermissionDeniedError
from engineering_bootstrap.resources import branches, labels, repo_settings, rulesets

PASS = "pass"  # noqa: S105 - an indicator status, not a password
FAIL = "fail"
UNKNOWN = "unknown"
# Internal: the request failed. Reported as unknown and listed in Health.unchecked.
_ERROR = "error"

CRITICAL_INDICATORS = frozenset({"release_protection", "security_configuration", "secret_findings"})
SECURITY_SETTINGS = frozenset(
    {
        "actions_permissions",
        "actions_selected",
        "workflow_permissions",
        *repo_settings.DEPENDABOT_KEYS,
        *repo_settings.SECURITY_KEYS,
    }
)

DOCS_INDEX = "docs/INDEX.md"
INDEX_EXEMPT_NAMES = ("README.md", "_template.md")
ISSUE_TEMPLATE_DIR = ".github/ISSUE_TEMPLATE"
FORM_SUFFIXES = (".yml", ".yaml", ".md")
# The link syntax that repository validation (scripts/ci/validate_repository.py) recognizes.
_INLINE_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^)]*)?\)")
_REFERENCE_LINK = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)")
_EXTERNAL = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:|^//")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/(?!\.\.?$)[A-Za-z0-9._-]+")
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


class HealthClient(Protocol):
    """The part of :class:`~engineering_bootstrap.github.GitHubClient` this module uses."""

    def get_json(self, url: str, *, params: Mapping[str, Any] | None = None) -> Any:
        """Return the JSON body of a GET request."""
        ...

    def paginate(self, url: str, *, params: Mapping[str, Any] | None = None) -> Iterator[Any]:
        """Yield the items of a paginated list endpoint."""
        ...


@dataclass(frozen=True)
class Indicator:
    """One question of the health check.

    Attributes:
        name: Stable identifier, also the key of its weight.
        status: ``pass``, ``fail`` or ``unknown``.
        detail: Why, or what could not be checked.
        critical: A ``fail`` is a security violation.
        weight: Share in the score, or None without a ``health`` configuration.
    """

    name: str
    status: str
    detail: str = ""
    critical: bool = False
    weight: int | None = None


@dataclass(frozen=True)
class TemplateVersion:
    """Template version of the project compared with the latest template release.

    It is information only: upgrading is voluntary, so it is neither drift nor part of the score.
    """

    status: str
    configured: str | None = None
    latest: str | None = None
    detail: str = ""


@dataclass(frozen=True)
class Health:
    """Result of the health check.

    Attributes:
        indicators: All indicators.
        template: Template version comparison.
        score: 0 to 100, or None if it cannot be computed.
        capped: Critical violations lowered the score to the configured cap.
        note: Why there is no score.
        unchecked: Indicators that are unknown because a request failed, not by design. The JSON
            report shows them only as ``unknown``.
    """

    indicators: Sequence[Indicator]
    template: TemplateVersion
    score: int | None = None
    capped: bool = False
    note: str = ""
    critical_violations: Sequence[str] = field(default_factory=tuple)
    unchecked: Sequence[str] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        """Return the ``health`` object of the JSON report."""
        return {
            "score": self.score,
            "capped": self.capped,
            "note": self.note,
            "critical_violations": list(self.critical_violations),
            "indicators": [asdict(indicator) for indicator in self.indicators],
            "template": asdict(self.template),
        }


@dataclass(frozen=True)
class _Snapshot:
    """Files of one branch: blob SHA and size per path, and the directories."""

    client: HealthClient
    repo: str
    blobs: Mapping[str, tuple[str, int]]
    directories: frozenset[str]

    def read(self, path: str) -> str:
        sha = self.blobs[path][0]
        body = self.client.get_json(f"/repos/{self.repo}/git/blobs/{sha}")
        return base64.b64decode(body["content"]).decode("utf-8", "replace")


def evaluate_health(
    client: HealthClient, repo: str, config: ProjectConfig, changes: Sequence[Change]
) -> Health:
    """Judge a repository.

    Args:
        client: GitHub client; pass a read-only one.
        repo: Repository as ``OWNER/NAME``.
        config: The configuration the repository should match.
        changes: Result of :func:`~engineering_bootstrap.audit.run_audit` for the repository.

    Returns:
        The indicators, the score and the template version comparison. Without a ``health``
        section in ``bootstrap.yml`` there are indicators, but no score.
    """
    checks = {
        "labels": _labels(changes),
        "branches": _branches(changes),
        "tests": _tests(config),
        "security_configuration": _security_configuration(changes),
        "secret_findings": _secret_findings(client, repo),
        "release_protection": _release_protection(changes),
        **_file_checks(client, repo, config),
    }
    settings = config.files["bootstrap"].get("health")
    weights = settings["weights"] if settings else {}
    names = weights or checks
    unchecked = [name for name in names if checks[name][0] == _ERROR]
    indicators = [
        Indicator(
            name,
            UNKNOWN if name in unchecked else checks[name][0],
            checks[name][1],
            name in CRITICAL_INDICATORS,
            weights.get(name),
        )
        for name in names
    ]
    violations = [i.name for i in indicators if i.critical and i.status == FAIL]
    template = _template_version(client, config)
    if settings is None:
        note = "bootstrap.yml has no health section; migrate it to schema_version 1.4"
        return Health(
            indicators, template, note=note, critical_violations=violations, unchecked=unchecked
        )

    total = sum(i.weight or 0 for i in indicators if i.status != UNKNOWN)
    if not total:
        note = "no weighted indicator could be determined"
        return Health(
            indicators, template, note=note, critical_violations=violations, unchecked=unchecked
        )
    score = 100 * sum(i.weight or 0 for i in indicators if i.status == PASS) // total
    cap = settings["critical_score_cap"]
    capped = bool(violations) and score > cap
    return Health(
        indicators,
        template,
        score=cap if capped else score,
        capped=capped,
        critical_violations=violations,
        unchecked=unchecked,
    )


def _of(changes: Sequence[Change], resource: str) -> list[Change]:
    return [change for change in changes if change.resource == resource]


def _drifted(changes: Sequence[Change]) -> list[str]:
    return [change.key for change in changes if change.details.get("drift")]


def _unreadable(changes: Sequence[Change]) -> str | None:
    """Return the reason of the first change that failed without being drift."""
    return next(
        (
            change.reason
            for change in changes
            if change.action is Action.FAILED and not change.details.get("drift")
        ),
        None,
    )


def _labels(changes: Sequence[Change]) -> tuple[str, str]:
    checked = _of(changes, labels.RESOURCE_NAME)
    if drifted := _drifted(checked):
        return FAIL, f"{len(drifted)} label(s) differ from labels.yml"
    if reason := _unreadable(checked):
        return UNKNOWN, reason
    if not any(change.action is Action.NOOP for change in checked):
        return UNKNOWN, "; ".join(sorted({change.reason for change in checked}))
    return PASS, ""


def _branches(changes: Sequence[Change]) -> tuple[str, str]:
    settings = _of(changes, repo_settings.RESOURCE_NAME)
    checked = _of(changes, branches.RESOURCE_NAME)
    checked += [change for change in settings if change.key in ("default_branch", RESOURCE_KEY)]
    if drifted := _drifted(checked):
        return FAIL, f"differs: {', '.join(drifted)}"
    if reason := _unreadable(checked):
        return UNKNOWN, reason
    # The resource as a whole was skipped, for example because another one failed.
    if skipped := [change for change in checked if change.key == RESOURCE_KEY]:
        return UNKNOWN, skipped[0].reason
    return PASS, ""


def _security_configuration(changes: Sequence[Change]) -> tuple[str, str]:
    settings = _of(changes, repo_settings.RESOURCE_NAME)
    checked = [change for change in settings if change.key in SECURITY_SETTINGS]
    if drifted := _drifted(checked):
        return FAIL, f"differs: {', '.join(drifted)}"
    if reason := _unreadable(settings):
        return UNKNOWN, reason
    skipped = [change.key for change in checked if change.action is Action.SKIPPED]
    if len(skipped) == len(checked):
        return UNKNOWN, "no security setting could be checked"
    return PASS, f"not checked: {', '.join(skipped)}" if skipped else ""


def _release_protection(changes: Sequence[Change]) -> tuple[str, str]:
    checked = [
        change
        for change in _of(changes, rulesets.RESOURCE_NAME)
        if not change.key.startswith("other:")
    ]
    if drifted := _drifted(checked):
        return FAIL, f"differs: {', '.join(drifted)}"
    if reason := _unreadable(checked):
        return UNKNOWN, reason
    # Not offered by the plan, switched off, or a required check that never ran.
    unmanaged = [change for change in checked if change.action is Action.SKIPPED]
    if unmanaged or not checked:
        keys = ", ".join(change.key for change in unmanaged)
        reason = unmanaged[0].reason if unmanaged else "no ruleset is managed"
        return UNKNOWN, f"not protected or not checked ({keys}): {reason}"
    return PASS, ""


def _secret_findings(client: HealthClient, repo: str) -> tuple[str, str]:
    """Count the open secret scanning alerts; the secrets themselves are never read out."""
    params = {"state": "open", "hide_secret": "true"}
    try:
        found = sum(
            1 for _ in client.paginate(f"/repos/{repo}/secret-scanning/alerts", params=params)
        )
    except NotFoundError:
        return UNKNOWN, "secret scanning is disabled or not available"
    except PermissionDeniedError:
        return UNKNOWN, "the token may not read secret scanning alerts"
    except GitHubError as exc:
        return _ERROR, str(exc)
    if found:
        return FAIL, f"{found} open secret scanning alert(s)"
    return PASS, ""


def _tests(config: ProjectConfig) -> tuple[str, str]:
    project = config.files["project"]
    languages = project["technology"]["languages"]
    if not project["quality"]["require_tests"]:
        return UNKNOWN, "quality.require_tests is false"
    if not languages:
        return UNKNOWN, "no language in technology.languages"
    covered: set[str] = set()
    for name, gate in config.files["quality-gates"]["quality_gates"].items():
        if gate["status"] == "implemented" and "tests" in (name, gate.get("covers")):
            covered.update(gate.get("applies_when", {}).get("languages", ["*"]))
    missing = [language for language in languages if not covered & {language, "*"}]
    if missing:
        return FAIL, f"no implemented test gate for {', '.join(missing)}"
    return UNKNOWN, "a test gate is configured; a green check does not prove that tests ran"


def _file_checks(
    client: HealthClient, repo: str, config: ProjectConfig
) -> dict[str, tuple[str, str]]:
    """Return the indicators that need the files of the default branch."""
    checks = {
        "readme": _readme,
        "agent_instructions": _agent_instructions,
        "issue_templates": _issue_templates,
        "ci_workflows": _ci_workflows,
        "docs_index": _docs_index,
    }
    branch = config.files["project"]["repository"]["default_branch"]
    try:
        body = client.get_json(
            f"/repos/{repo}/git/trees/{quote(branch, safe='')}", params={"recursive": "1"}
        )
    except GitHubError as exc:
        return {name: (_ERROR, f"cannot read the files of {branch!r}: {exc}") for name in checks}
    if body.get("truncated"):
        reason = "GitHub truncated the file list of the repository"
        return {name: (_ERROR, reason) for name in checks}
    entries = body["tree"]
    snapshot = _Snapshot(
        client,
        repo,
        {e["path"]: (e["sha"], e.get("size", 0)) for e in entries if e["type"] == "blob"},
        frozenset(e["path"] for e in entries if e["type"] == "tree"),
    )
    results = {}
    for name, check in checks.items():
        try:
            results[name] = check(snapshot, config)
        except GitHubError as exc:
            results[name] = (_ERROR, str(exc))
    return results


def _readme(files: _Snapshot, config: ProjectConfig) -> tuple[str, str]:
    if files.blobs.get("README.md", ("", 0))[1]:
        return PASS, ""
    return FAIL, "README.md is missing or empty"


def _agent_instructions(files: _Snapshot, config: ProjectConfig) -> tuple[str, str]:
    project = config.files["project"]
    if not project["agents"]["enabled"]:
        return UNKNOWN, "agents.enabled is false"
    path = project["agents"]["instructions"]
    if not files.blobs.get(path, ("", 0))[1]:
        return FAIL, f"{path} is missing or empty"
    tokens = config.files["workflow"].get("repository_validation", {}).get("placeholder_tokens")
    if not project["project"]["is_template"] and tokens:
        alternatives = "|".join(map(re.escape, sorted(tokens, key=len, reverse=True)))
        # A token must not continue a longer identifier, as in repository validation.
        found = re.search(rf"(?<![A-Za-z0-9_])(?:{alternatives})", files.read(path))
        if found:
            return FAIL, f"{path} still contains the placeholder {found.group()!r}"
    return PASS, ""


def _issue_templates(files: _Snapshot, config: ProjectConfig) -> tuple[str, str]:
    if not config.bootstrap.get("configure_issue_templates", True):
        return UNKNOWN, "disabled by bootstrap.configure_issue_templates"
    workflow = config.files["workflow"]
    required = workflow.get("repository_validation", {}).get("required_files", [])
    missing = [
        path
        for path in required
        if path.startswith(f"{ISSUE_TEMPLATE_DIR}/") and path not in files.blobs
    ]
    # One form per issue type, named after the type.
    missing += [
        f"{ISSUE_TEMPLATE_DIR}/{kind}.yml"
        for kind in workflow.get("issue_policy", {}).get("supported_types", [])
        if not any(
            f"{ISSUE_TEMPLATE_DIR}/{kind}{suffix}" in files.blobs for suffix in FORM_SUFFIXES
        )
    ]
    if missing:
        return FAIL, f"missing: {', '.join(missing)}"
    return PASS, ""


def _ci_workflows(files: _Snapshot, config: ProjectConfig) -> tuple[str, str]:
    wanted = sorted(
        {
            f".github/workflows/{gate['workflow']}"
            for gate in config.files["quality-gates"]["quality_gates"].values()
            if gate["status"] == "implemented"
        }
    )
    if not wanted:
        return UNKNOWN, "no quality gate is implemented"
    if missing := [path for path in wanted if path not in files.blobs]:
        return FAIL, f"missing: {', '.join(missing)}"
    return PASS, ""


def _docs_index(files: _Snapshot, config: ProjectConfig) -> tuple[str, str]:
    documents = sorted(
        path
        for path in files.blobs
        if path.startswith("docs/")
        and path.endswith(".md")
        and path != DOCS_INDEX
        and posixpath.basename(path) not in INDEX_EXEMPT_NAMES
    )
    if DOCS_INDEX not in files.blobs:
        return (FAIL, f"{DOCS_INDEX} is missing") if documents else (PASS, "no documents")
    linked = set(_links(files.read(DOCS_INDEX)))
    broken = sorted(linked - files.blobs.keys() - files.directories - {"."})
    unlisted = [path for path in documents if path not in linked]
    problems = []
    if unlisted:
        problems.append(f"not listed: {', '.join(unlisted)}")
    if broken:
        problems.append(f"broken links: {', '.join(broken)}")
    return (FAIL, "; ".join(problems)) if problems else (PASS, "")


def _links(text: str) -> Iterator[str]:
    """Yield the repository paths that the index links, outside fenced code blocks."""
    fence = ""
    for line in text.splitlines():
        marker = line.lstrip()[:3]
        if marker in ("```", "~~~"):
            fence = "" if marker == fence else fence or marker
            continue
        if fence:
            continue
        for raw in _INLINE_LINK.findall(line) + _REFERENCE_LINK.findall(line):
            target = raw.split("#", 1)[0].split("?", 1)[0]
            if not target or _EXTERNAL.match(target):
                continue
            base = "" if target.startswith("/") else posixpath.dirname(DOCS_INDEX)
            resolved = posixpath.normpath(posixpath.join(base, target.lstrip("/")))
            if resolved != ".." and not resolved.startswith("../"):
                yield resolved


def _template_version(client: HealthClient, config: ProjectConfig) -> TemplateVersion:
    project = config.files["project"]
    template = project.get("template", {})
    configured = template.get("version")
    source = str(template.get("source", ""))

    def unknown(detail: str) -> TemplateVersion:
        return TemplateVersion(UNKNOWN, configured, detail=detail)

    if project["project"]["is_template"]:
        return unknown("this repository is the template")
    if source.startswith("OWNER/") or not _REPOSITORY.fullmatch(source):
        return unknown("template.source is not set")
    try:
        release = client.get_json(f"/repos/{source}/releases/latest")
    except GitHubError:
        return unknown(f"no release of {source} is reachable")
    latest = str(release.get("tag_name", ""))
    versions = [_VERSION.fullmatch(value) for value in (str(configured), latest)]
    if not all(versions):
        return unknown(f"cannot compare {configured!r} with the release {latest!r}")
    mine, newest = (tuple(map(int, match.groups())) for match in versions if match)
    status = "outdated" if mine < newest else "current"
    return TemplateVersion(status, configured, latest.removeprefix("v"))
