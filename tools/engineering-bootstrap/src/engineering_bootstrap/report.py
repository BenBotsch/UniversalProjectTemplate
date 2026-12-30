"""Human-readable and JSON reports of a run.

The JSON layout is versioned by ``report_version`` and described by
``schemas/report-<version>.schema.json`` in this package. A change that removes or renames a
field, or changes its meaning, needs a new major version.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from engineering_bootstrap import __version__
from engineering_bootstrap.engine import WRITE_ACTIONS, Action, Change

REPORT_VERSION = "1.1"
TOOL_NAME = "engineering-bootstrap"

Mode = Literal["dry-run", "apply"]


@dataclass(frozen=True)
class Report:
    """Result of one CLI run.

    Attributes:
        command: CLI subcommand, for example ``validate``.
        mode: ``dry-run`` or ``apply``.
        target: What the run worked on, for example a repository or a configuration directory.
        changes: All changes in execution order.
        generated_at: Time the report was created; injectable for tests.
        health: Health check of an audit, see :meth:`~engineering_bootstrap.health.Health.to_dict`.
        unchecked: Health indicators of an audit that a failed request left without an answer. The
            JSON report shows them only as ``unknown``.
    """

    command: str
    mode: Mode
    target: str
    changes: list[Change]
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    health: dict[str, Any] | None = None
    unchecked: Sequence[str] = ()

    @property
    def summary(self) -> dict[str, int]:
        """Number of changes per action, including actions with zero changes."""
        counts = Counter(change.action for change in self.changes)
        return {action.value: counts.get(action, 0) for action in Action}

    @property
    def drift(self) -> list[Change]:
        """The drift entries of an audit; empty for other commands."""
        return [change for change in self.changes if change.details.get("drift")]

    @property
    def violations(self) -> list[str]:
        """Names of the critical health indicators that failed."""
        return list(self.health["critical_violations"]) if self.health else []

    @property
    def failed(self) -> bool:
        """True if any change failed."""
        return any(change.action is Action.FAILED for change in self.changes)

    @property
    def passed(self) -> bool:
        """True if nothing failed and an audit was complete, without drift or a violation."""
        return not (self.failed or self.drift or self.violations or self.unchecked)

    def to_dict(self) -> dict[str, Any]:
        """Return the report in the layout of the JSON schema."""
        document = {
            "report_version": REPORT_VERSION,
            "tool": {"name": TOOL_NAME, "version": __version__},
            "command": self.command,
            "mode": self.mode,
            "target": self.target,
            "generated_at": self.generated_at.isoformat(timespec="seconds"),
            "summary": self.summary,
            "changes": [
                {
                    "resource": change.resource,
                    "key": change.key,
                    "action": change.action.value,
                    "reason": change.reason,
                    "details": dict(change.details),
                    "applied": change.applied,
                }
                for change in self.changes
            ],
        }
        if self.health is not None:
            document["health"] = self.health
        return document


class JsonReport(Protocol):
    """A report with a JSON layout."""

    def to_dict(self) -> dict[str, Any]:
        """Return the report in the layout of its JSON schema."""
        ...


def render_json(report: JsonReport) -> str:
    """Render the report as indented JSON with a trailing newline."""
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"


def render_text(report: Report) -> str:
    """Render the report for a terminal.

    Each change is one line; the footer states whether anything was written.
    """
    lines = [f"project-bootstrap {report.command} ({report.mode}): {report.target}"]
    width = max(len(action.value) for action in Action)
    for change in report.changes:
        marker = " (applied)" if change.applied else ""
        reason = f": {change.reason}" if change.reason else ""
        lines.append(
            f"  {change.action.value:<{width}}  {change.resource}/{change.key}{reason}{marker}"
        )
    summary = ", ".join(f"{count} {action}" for action, count in report.summary.items())
    lines.append(f"Summary: {summary}")
    if report.health is not None:
        lines.extend(_render_health(report.health))
    if report.command == "audit":
        lines.append(f"Audit: {len(report.drift)} drift item(s). Nothing was changed.")
        if report.failed:
            lines.append("Changes marked failed are broken or could not be checked.")
    elif report.mode == "dry-run":
        if any(change.action in WRITE_ACTIONS for change in report.changes):
            lines.append("Dry run: nothing was changed. Run again with --apply to apply.")
        else:
            lines.append("Dry run: nothing was changed.")
    else:
        applied = sum(change.applied for change in report.changes)
        lines.append(f"Applied {applied} change(s).")
        if report.failed:
            lines.append(
                "Some changes failed. Changes marked (applied) were written; review them before"
                " you retry or roll back."
            )
    return "\n".join(lines) + "\n"


def _render_health(health: dict[str, Any]) -> list[str]:
    """Return the lines of the health check, security violations first."""
    if health["score"] is None:
        lines = [f"Health score: not available: {health['note']}"]
    else:
        capped = " (capped by critical violations)" if health["capped"] else ""
        lines = [f"Health score: {health['score']}/100{capped}"]
    if health["critical_violations"]:
        lines.append(f"Critical violations: {', '.join(health['critical_violations'])}")
    for indicator in health["indicators"]:
        detail = f": {indicator['detail']}" if indicator["detail"] else ""
        lines.append(f"  {indicator['status']:<7}  {indicator['name']}{detail}")
    template = health["template"]
    if template["latest"] is None:
        lines.append(f"Template version: unknown: {template['detail']}")
    else:
        lines.append(
            f"Template version: {template['configured']}, latest release {template['latest']}"
            f" ({template['status']})"
        )
    return lines
