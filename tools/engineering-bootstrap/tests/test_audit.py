"""Tests for the read-only audit of a repository."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from conftest import FakeGitHub, FakeRepository

from engineering_bootstrap.cli import EXIT_FAILED, EXIT_OK, EXIT_USAGE, main
from engineering_bootstrap.github import GitHubClient, GitHubError

REPO = "octo/demo"


class Fake:
    """A repository with its labels, served by the two fakes."""

    def __init__(self) -> None:
        self.repository = FakeRepository(REPO)
        self.repository.settings["is_template"] = True
        self.labels = FakeGitHub(REPO)

    @property
    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            is_label = request.url.path.startswith(f"/repos/{REPO}/labels")
            return self.labels(request) if is_label else self.repository(request)

        return httpx.MockTransport(handle)

    def run(self, command: str, *options: str) -> int:
        return main([command, "--repo", REPO, *options], transport=self.transport)

    def writes(self) -> list[tuple[str, str]]:
        requests = self.repository.requests + self.labels.requests
        return [request for request in requests if request[0] != "GET"]


@pytest.fixture
def fake(
    template_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Fake:
    """Return a repository that matches the template's configuration, read by default."""
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.chdir(template_config_dir.parent)
    fake = Fake()
    for command in ("sync-labels", "configure-repo", "apply-rulesets"):
        assert fake.run(command, "--apply") == EXIT_OK
    fake.repository.requests.clear()
    fake.labels.requests.clear()
    capsys.readouterr()
    return fake


def audit(fake: Fake, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    code = fake.run("audit", "--format", "json")
    return code, json.loads(capsys.readouterr().out)


def drift(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        f"{change['resource']}/{change['key']}": change["details"]
        for change in report["changes"]
        if change["details"].get("drift")
    }


def test_matching_repository_has_no_drift(fake: Fake, capsys: pytest.CaptureFixture[str]) -> None:
    code, report = audit(fake, capsys)

    assert code == EXIT_OK
    assert drift(report) == {}
    assert report["summary"]["failed"] == 0
    assert fake.writes() == []


def test_removed_label_is_drift_with_the_fix_command(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    del fake.labels.labels["type:bug"]

    code, report = audit(fake, capsys)

    assert code == EXIT_FAILED
    assert drift(report) == {
        "labels/type:bug": {
            "drift": True,
            "expected": "present",
            "actual": "missing",
            "fix": f"project-bootstrap sync-labels --repo {REPO} --apply",
        }
    }


def test_text_report_names_expected_actual_and_fix(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.labels.labels["type:bug"]["color"] = "000000"

    fake.run("audit")

    out = capsys.readouterr().out
    assert 'actual {"color": "000000"}; fix: project-bootstrap sync-labels' in out
    assert "Audit: 1 drift item(s). Nothing was changed." in out
    assert "--apply to apply" not in out


def test_fix_command_repeats_a_given_configuration(
    fake: Fake, template_config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    del fake.labels.labels["type:bug"]

    fake.run("audit", "--config", str(template_config_dir), "--format", "json")

    report = json.loads(capsys.readouterr().out)
    assert f"--config {template_config_dir.as_posix()}" in drift(report)["labels/type:bug"][
        "fix"
    ].replace("'", "")


def test_changed_settings_branches_and_rulesets_are_drift_without_writes(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.repository.settings["has_wiki"] = True
    del fake.repository.refs["develop"]
    ids = {ruleset["name"]: key for key, ruleset in fake.repository.rulesets.items()}
    del fake.repository.rulesets[ids["bootstrap-release-tags"]]
    fake.repository.rulesets[ids["bootstrap-default-branch"]]["enforcement"] = "disabled"

    code, report = audit(fake, capsys)

    found = drift(report)
    assert code == EXIT_FAILED
    assert found["repository-settings/has_wiki"]["expected"] is False
    assert found["repository-settings/has_wiki"]["actual"] is True
    assert "configure-repo" in found["branches/develop"]["fix"]
    assert found["rulesets/bootstrap-release-tags"]["actual"] == "missing"
    assert found["rulesets/bootstrap-default-branch"] == {
        "drift": True,
        "expected": {"enforcement": "active"},
        "actual": {"enforcement": "disabled"},
        "fix": f"project-bootstrap apply-rulesets --repo {REPO} --apply",
    }
    assert len(found) == 4
    assert fake.writes() == []


def test_ruleset_drift_names_only_the_rules_that_differ(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    ids = {ruleset["name"]: key for key, ruleset in fake.repository.rulesets.items()}
    ruleset = fake.repository.rulesets[ids["bootstrap-default-branch"]]
    ruleset["rules"] = [rule for rule in ruleset["rules"] if rule["type"] != "deletion"]

    code, report = audit(fake, capsys)

    found = drift(report)["rulesets/bootstrap-default-branch"]
    assert code == EXIT_FAILED
    assert found["expected"] == {"rules": {"deletion": {}}}
    assert found["actual"] == {"rules": {"deletion": None}}


def test_setting_that_no_command_writes_is_drift_with_a_manual_fix(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.repository.settings["is_template"] = False

    code, report = audit(fake, capsys)

    assert code == EXIT_FAILED
    assert (
        drift(report)["repository-settings/is_template"]["fix"]
        == "change it in the repository settings"
    )


def test_missing_default_branch_is_drift(fake: Fake, capsys: pytest.CaptureFixture[str]) -> None:
    del fake.repository.refs["main"]

    code, report = audit(fake, capsys)

    assert code == EXIT_FAILED
    assert drift(report)["branches/main"]["actual"] == "missing"
    assert "default_branch" in drift(report)["branches/main"]["fix"]


def test_unconfigured_label_is_not_drift(fake: Fake, capsys: pytest.CaptureFixture[str]) -> None:
    fake.labels.labels["extra"] = {"name": "extra", "color": "ffffff", "description": ""}

    code, report = audit(fake, capsys)

    assert code == EXIT_OK
    assert drift(report) == {}


def test_unavailable_protection_is_reported_but_not_drift(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.repository.make_private()
    fake.repository.rulesets_available = False

    code, report = audit(fake, capsys)

    reasons = [c["reason"] for c in report["changes"] if c["resource"] == "rulesets"]
    assert code == EXIT_OK
    assert drift(report) == {}
    assert all(reason.startswith("UNPROTECTED") for reason in reasons)
    assert not any("accepted" in reason for reason in reasons)


def test_disabled_label_synchronization_is_not_audited(
    fake: Fake, template_config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = template_config_dir / "bootstrap.yml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["bootstrap"]["synchronize_labels"] = False
    path.write_text(yaml.safe_dump(data), encoding="utf-8")

    code, report = audit(fake, capsys)

    assert code == EXIT_OK
    assert fake.labels.requests == []
    assert report["changes"][0]["reason"] == "disabled by bootstrap.synchronize_labels"


def test_resource_that_cannot_be_read_fails_the_audit(
    fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.repository.settings["permissions"] = {"admin": False}

    code, report = audit(fake, capsys)

    assert code == EXIT_FAILED
    assert report["summary"]["failed"] == 2
    assert drift(report) == {}


def test_audit_refuses_apply(fake: Fake, capsys: pytest.CaptureFixture[str]) -> None:
    assert fake.run("audit", "--apply") == EXIT_USAGE

    assert "audit never writes" in capsys.readouterr().err
    assert fake.repository.requests == []


@pytest.mark.parametrize("method", ["POST", "PATCH", "PUT", "DELETE"])
def test_read_only_client_refuses_writes(method: str) -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={})

    with (
        GitHubClient("test-token", transport=httpx.MockTransport(handle), read_only=True) as client,
        pytest.raises(GitHubError, match="read-only"),
    ):
        client.request(method, f"/repos/{REPO}/labels")

    assert requests == []
