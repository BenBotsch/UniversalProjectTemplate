"""Tests for the health check of the audit."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from conftest import REPO, REPOSITORY_ROOT, Fake
from jsonschema import Draft202012Validator

from engineering_bootstrap.cli import EXIT_FAILED, EXIT_OK, main
from engineering_bootstrap.report import REPORT_VERSION

GITHUB_ACTIONS_APP = 15368
TEMPLATE = "octo/template"
ISSUE_FORMS = ("bug", "config", "documentation", "epic", "feature", "improvement", "task")


def healthy_files(config_dir: Path) -> dict[str, str]:
    gates = load(config_dir / "quality-gates.yml")["quality_gates"]
    workflows = {gate["workflow"] for gate in gates.values() if gate["status"] == "implemented"}
    return {
        "README.md": "# Demo\n",
        "AGENTS.md": "# Rules\n",
        "docs/INDEX.md": "- [Guide](guide.md#start)\n- [Rules](../AGENTS.md)\n",
        "docs/guide.md": "# Guide\n",
        "docs/README.md": "# Exempt\n",
        **{f".github/ISSUE_TEMPLATE/{name}.yml": "name: x\n" for name in ISSUE_FORMS},
        **{f".github/workflows/{name}": "on: push\n" for name in workflows},
    }


def load(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def change(path: Path, edit: Callable[[dict[str, Any]], object]) -> None:
    data = load(path)
    edit(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


@pytest.fixture
def healthy(fake: Fake, template_config_dir: Path, capsys: pytest.CaptureFixture[str]) -> Fake:
    """Return a repository without any finding: protected, scanned and complete."""
    fake.repository.check_runs = {
        (branch, "quality-gate"): GITHUB_ACTIONS_APP for branch in ("main", "develop")
    }
    assert fake.run("apply-rulesets", "--apply") == EXIT_OK
    fake.repository.files = healthy_files(template_config_dir)
    fake.repository.secret_alerts = []
    fake.repository.requests.clear()
    fake.labels.requests.clear()
    capsys.readouterr()
    return fake


class Result:
    """Exit code and report of one audit."""

    def __init__(self, code: int, report: dict[str, Any]) -> None:
        self.code = code
        self.report = report
        self.health = report["health"]
        self.indicators = {i["name"]: i for i in self.health["indicators"]}

    def status(self, name: str) -> str:
        return self.indicators[name]["status"]

    def detail(self, name: str) -> str:
        return self.indicators[name]["detail"]


def audit(fake: Fake, capsys: pytest.CaptureFixture[str]) -> Result:
    code = fake.run("audit", "--format", "json")
    return Result(code, json.loads(capsys.readouterr().out))


def remove_ruleset(fake: Fake, name: str) -> None:
    ids = {ruleset["name"]: key for key, ruleset in fake.repository.rulesets.items()}
    del fake.repository.rulesets[ids[name]]


def test_healthy_repository_scores_100(healthy: Fake, capsys: pytest.CaptureFixture[str]) -> None:
    result = audit(healthy, capsys)

    statuses = {name: i["status"] for name, i in result.indicators.items()}
    assert result.code == EXIT_OK
    assert statuses.pop("tests") == "unknown"
    assert set(statuses.values()) == {"pass"}, result.indicators
    assert (result.health["score"], result.health["capped"]) == (100, False)
    assert result.health["critical_violations"] == []
    assert result.health["template"]["detail"] == "this repository is the template"
    assert healthy.writes() == []


def test_json_report_with_health_matches_schema(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    path = resources.files("engineering_bootstrap") / f"schemas/report-{REPORT_VERSION}.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))

    Draft202012Validator(schema).validate(audit(healthy, capsys).report)


def test_score_is_the_passed_share_of_the_determined_weights(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    del healthy.repository.files["README.md"]

    result = audit(healthy, capsys)

    # "tests" (15) is unknown and left out; "readme" (5) fails: 80 of 85.
    assert result.status("readme") == "fail"
    assert (result.health["score"], result.health["capped"]) == (94, False)
    assert result.code == EXIT_OK


def test_weights_come_from_the_configuration(
    healthy: Fake, template_config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    del healthy.repository.files["README.md"]

    def only_readme_and_labels(data: dict[str, Any]) -> None:
        weights = data["health"]["weights"]
        weights.update(dict.fromkeys(weights, 0), readme=3, labels=1)

    change(template_config_dir / "bootstrap.yml", only_readme_and_labels)

    result = audit(healthy, capsys)

    assert result.health["score"] == 25
    assert result.indicators["readme"]["weight"] == 3


@pytest.mark.parametrize(
    ("break_it", "indicator"),
    [
        (lambda fake: remove_ruleset(fake, "bootstrap-release-tags"), "release_protection"),
        (
            lambda fake: fake.repository.workflow.update(default_workflow_permissions="write"),
            "security_configuration",
        ),
        (
            lambda fake: setattr(fake.repository, "secret_alerts", [{"number": 1}]),
            "secret_findings",
        ),
    ],
)
def test_security_violation_caps_the_score_and_fails_the_audit(
    healthy: Fake,
    capsys: pytest.CaptureFixture[str],
    break_it: Callable[[Fake], object],
    indicator: str,
) -> None:
    break_it(healthy)

    result = audit(healthy, capsys)

    assert result.code == EXIT_FAILED
    assert result.health["critical_violations"] == [indicator]
    assert (result.health["score"], result.health["capped"]) == (49, True)


def test_cap_never_raises_a_lower_score(
    healthy: Fake, template_config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    change(
        template_config_dir / "bootstrap.yml", lambda d: d["health"].update(critical_score_cap=99)
    )
    healthy.repository.secret_alerts = [{"number": 1}]

    result = audit(healthy, capsys)

    assert (result.health["score"], result.health["capped"]) == (88, False)


def test_open_secret_alerts_are_counted_but_never_shown(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    healthy.repository.secret_alerts = [
        {"number": 1, "secret": "do-not-print"},
        {"number": 2, "secret": "do-not-print"},
    ]

    code = healthy.run("audit", "--verbose")
    out, err = capsys.readouterr()

    assert code == EXIT_FAILED
    assert "secret_findings: 2 open secret scanning alert(s)" in out
    assert "do-not-print" not in out + err


def test_disabled_secret_scanning_is_unknown(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    healthy.repository.secret_alerts = None

    result = audit(healthy, capsys)

    assert result.status("secret_findings") == "unknown"
    assert result.health["score"] == 100
    assert result.code == EXIT_OK


def test_protection_the_plan_does_not_offer_is_unknown_not_a_violation(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    healthy.repository.make_private()
    healthy.repository.rulesets_available = False

    result = audit(healthy, capsys)

    assert result.status("release_protection") == "unknown"
    assert "UNPROTECTED" in result.detail("release_protection")
    assert result.health["critical_violations"] == []


def test_required_check_that_never_ran_leaves_protection_unknown(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    # The rulesets of "fake" were applied before any check ran, so they require none yet.
    result = audit(fake, capsys)

    assert result.status("release_protection") == "unknown"
    assert "never ran" in result.detail("release_protection")


def test_missing_branch_and_label_fail_their_indicators(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    del healthy.repository.refs["develop"]
    del healthy.labels.labels["type:bug"]

    result = audit(healthy, capsys)

    assert result.status("branches") == "fail"
    assert result.detail("labels") == "1 label(s) differ from labels.yml"
    assert result.health["critical_violations"] == []


def test_resources_that_cannot_be_read_are_unknown(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    healthy.repository.settings["permissions"] = {"admin": False}

    result = audit(healthy, capsys)

    assert result.status("security_configuration") == "unknown"
    assert result.status("release_protection") == "unknown"
    assert result.code == EXIT_FAILED


@pytest.mark.parametrize("output", ["text", "json"])
@pytest.mark.parametrize(
    ("path", "unchecked"),
    [
        ("/secret-scanning/alerts", "secret_findings"),
        (
            "/git/trees/main",
            "readme, agent_instructions, issue_templates, ci_workflows, docs_index",
        ),
    ],
)
def test_failed_request_does_not_pass_the_audit(
    healthy: Fake, capsys: pytest.CaptureFixture[str], path: str, unchecked: str, output: str
) -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(path):
            return httpx.Response(422, json={"message": "Unprocessable"})
        return healthy.transport.handle_request(request)

    arguments = ["audit", "--repo", REPO, "--format", output]
    code = main(arguments, transport=httpx.MockTransport(reply))

    captured = capsys.readouterr()
    assert code == EXIT_FAILED
    indicators = set(unchecked.split(", "))
    named = captured.err.partition("could not check: ")[2].strip()
    assert set(named.split(", ")) == indicators
    if output == "json":
        health = json.loads(captured.out)["health"]
        unknown = {i["name"] for i in health["indicators"] if i["status"] == "unknown"}
        assert indicators <= unknown


def test_missing_issue_form_and_workflow_are_named(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    del healthy.repository.files[".github/ISSUE_TEMPLATE/epic.yml"]
    del healthy.repository.files[".github/ISSUE_TEMPLATE/config.yml"]
    del healthy.repository.files[".github/workflows/security.yml"]

    result = audit(healthy, capsys)

    assert result.detail("issue_templates") == (
        "missing: .github/ISSUE_TEMPLATE/config.yml, .github/ISSUE_TEMPLATE/epic.yml"
    )
    assert result.detail("ci_workflows") == "missing: .github/workflows/security.yml"


def test_placeholder_in_agent_instructions_fails_in_a_derived_project(
    healthy: Fake, template_config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    healthy.repository.files["AGENTS.md"] = "Rules of PROJECT_NAME\n"
    assert audit(healthy, capsys).status("agent_instructions") == "pass"

    change(template_config_dir / "project.yml", lambda d: d["project"].update(is_template=False))
    result = audit(healthy, capsys)

    assert result.detail("agent_instructions") == (
        "AGENTS.md still contains the placeholder 'PROJECT_NAME'"
    )


def test_docs_index_reports_unlisted_documents_and_broken_links(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    healthy.repository.files["docs/new.md"] = "# New\n"
    healthy.repository.files["docs/INDEX.md"] += (
        "[gone]: missing.md\n[web](https://example.org) [top](#top) [out](../../x.md)\n"
        "~~~\n[example](not-there.md)\n~~~\n"
    )

    result = audit(healthy, capsys)

    assert result.detail("docs_index") == "not listed: docs/new.md; broken links: docs/missing.md"


@pytest.mark.parametrize("state", ["empty", "truncated"])
def test_files_that_cannot_be_listed_are_unknown(
    healthy: Fake, capsys: pytest.CaptureFixture[str], state: str
) -> None:
    setattr(healthy.repository, state, True)

    result = audit(healthy, capsys)

    for name in ("readme", "agent_instructions", "issue_templates", "ci_workflows", "docs_index"):
        assert result.status(name) == "unknown", name
    assert result.code == EXIT_FAILED


@pytest.mark.parametrize(
    ("gate", "status"),
    [(None, "fail"), ("implemented", "unknown"), ("not_implemented", "fail")],
)
def test_tests_need_an_implemented_gate_for_every_language(
    healthy: Fake,
    template_config_dir: Path,
    capsys: pytest.CaptureFixture[str],
    gate: str | None,
    status: str,
) -> None:
    change(
        template_config_dir / "project.yml",
        lambda d: d["technology"].update(languages=["python"]),
    )
    if gate:
        python_tests = {
            "required_for_code_changes": True,
            "covers": "tests",
            "applies_when": {"languages": ["python"]},
            "workflow": "python.yml",
            "job": "test",
            "status": gate,
        }
        change(
            template_config_dir / "quality-gates.yml",
            lambda d: d["quality_gates"].update(python_tests=python_tests),
        )

    assert audit(healthy, capsys).status("tests") == status


@pytest.mark.parametrize(
    ("source", "release", "status", "latest"),
    [
        (TEMPLATE, "v0.10.0", "outdated", "0.10.0"),
        (TEMPLATE, "v0.1.0", "current", "0.1.0"),
        (TEMPLATE, "nightly", "unknown", None),
        (TEMPLATE, None, "unknown", None),
        ("OWNER/UniversalProjectTemplate", "v0.2.0", "unknown", None),
        ("octo/..", "v0.2.0", "unknown", None),
    ],
)
def test_template_version_is_compared_but_never_fails_the_audit(
    healthy: Fake,
    template_config_dir: Path,
    capsys: pytest.CaptureFixture[str],
    source: str,
    release: str | None,
    status: str,
    latest: str | None,
) -> None:
    def derive(data: dict[str, Any]) -> None:
        data["project"]["is_template"] = False
        data["template"]["source"] = source

    change(template_config_dir / "project.yml", derive)
    healthy.repository.settings["is_template"] = False
    if release:
        healthy.repository.releases[source] = release

    result = audit(healthy, capsys)

    template = result.health["template"]
    assert (template["status"], template["latest"]) == (status, latest)
    assert result.code == EXIT_OK


def test_configuration_without_health_section_has_no_score(
    healthy: Fake, template_config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def downgrade(data: dict[str, Any]) -> None:
        data["schema_version"] = "1.3"
        del data["protection"]["direct_push_to_development"]
        del data["health"]

    change(template_config_dir / "bootstrap.yml", downgrade)
    # Without the field, the develop ruleset has to require pull requests again.
    assert healthy.run("apply-rulesets", "--apply") == EXIT_OK
    capsys.readouterr()
    healthy.repository.secret_alerts = [{"number": 1}]

    result = audit(healthy, capsys)

    assert result.health["score"] is None
    assert "schema_version 1.4" in result.health["note"]
    assert result.health["critical_violations"] == ["secret_findings"]
    assert result.code == EXIT_FAILED


def test_text_report_lists_violations_separately(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    remove_ruleset(healthy, "bootstrap-release-tags")

    healthy.run("audit")

    out = capsys.readouterr().out
    assert "Health score: 49/100 (capped by critical violations)" in out
    assert "Critical violations: release_protection" in out
    assert "  unknown  tests: " in out
    assert "Template version: unknown: this repository is the template" in out


def test_this_repository_passes_the_file_indicators(
    healthy: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    healthy.repository.files = {
        path: (REPOSITORY_ROOT / path).read_text(encoding="utf-8", errors="replace")
        for path in listed.split("\0")
        if path and (REPOSITORY_ROOT / path).is_file()
    }

    result = audit(healthy, capsys)

    for name in ("readme", "agent_instructions", "issue_templates", "ci_workflows", "docs_index"):
        assert result.status(name) == "pass", result.indicators[name]
    assert result.report["target"] == REPO
