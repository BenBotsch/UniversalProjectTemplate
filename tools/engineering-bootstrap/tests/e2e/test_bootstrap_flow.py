"""End-to-end flow of a derived project against a mocked GitHub.

A copy of the template's tracked files is initialized with the template's own validator, then
labels, settings and rulesets are applied and the repository is audited. A change to the
template or to a command that breaks a derived project fails here.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from conftest import REPO, REPOSITORY_ROOT, FakeGitHub, FakeRepository, copy_template

from engineering_bootstrap.cli import EXIT_FAILED, EXIT_OK, main

TEMPLATE = "BenBotsch/UniversalProjectTemplate"
ISSUE = "1"
SETUP = ("sync-labels", "configure-repo", "apply-rulesets")
WRITE_METHODS = ("POST", "PATCH", "PUT", "DELETE")
MIT_BODY = "MIT License\n\nCopyright (c) [year] [fullname]\n\nPermission.\n"
# The mock publishes the release of the template under test, so release pull requests stay green.
TEMPLATE_VERSION = yaml.safe_load(
    (REPOSITORY_ROOT / ".project" / "project.yml").read_text(encoding="utf-8")
)["template"]["version"]


class MockGitHub:
    """One repository created from the template, with everything the flow reads and writes.

    Attributes:
        repository: Settings, branches, rulesets and files.
        labels: Labels of the repository.
        deny: HTTP methods that answer 403, as for a token without the permission.
    """

    def __init__(self) -> None:
        self.repository = FakeRepository(REPO)
        self.repository.settings.update(
            name="demo",
            owner={"login": "octo", "type": "User"},
            description="A demo project",
            template_repository={"full_name": TEMPLATE},
        )
        # CI has reported once on both branches, so the rulesets can require it.
        self.repository.check_runs = {
            (branch, "quality-gate"): 15368 for branch in ("main", "develop")
        }
        self.repository.secret_alerts = []
        self.repository.releases = {TEMPLATE: f"v{TEMPLATE_VERSION}"}
        self.labels = FakeGitHub(REPO)
        self.deny: tuple[str, ...] = ()

    def make_private_on_github_free(self) -> None:
        self.repository.make_private()
        self.repository.rulesets_available = False
        self.repository.secret_alerts = None

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method in self.deny:
            message = "Resource not accessible by personal access token"
            return httpx.Response(403, json={"message": message})
        if path == "/users/octo":
            return httpx.Response(200, json={"login": "octo", "name": "Octo Cat"})
        if path == "/licenses/mit":
            body = {"spdx_id": "MIT", "name": "MIT License", "body": MIT_BODY}
            return httpx.Response(200, json=body)
        if path.startswith(f"/repos/{REPO}/labels"):
            return self.labels(request)
        return self.repository(request)

    def writes(self) -> list[tuple[str, str]]:
        requests = self.repository.requests + self.labels.requests
        return [request for request in requests if request[0] != "GET"]

    def forget_requests(self) -> None:
        self.repository.requests.clear()
        self.labels.requests.clear()


class Result:
    """Exit code and output of one command."""

    def __init__(self, code: int, out: str, err: str) -> None:
        self.code = code
        self.output = out + err
        self.report: dict[str, Any] = json.loads(out) if out.startswith("{") else {}

    @property
    def changes(self) -> list[dict[str, Any]]:
        return self.report["changes"]

    def actions(self, resource: str | None = None) -> set[str]:
        return {c["action"] for c in self.changes if resource in (None, c["resource"])}


class Project:
    """A local clone of the new repository and the GitHub it belongs to."""

    def __init__(
        self,
        root: Path,
        github: MockGitHub | None,
        capsys: pytest.CaptureFixture[str],
        repo: str = REPO,
    ) -> None:
        """``github`` is ``None`` for the live suite, which talks to the real API."""
        self.root = root
        self.github = github
        self.repo = repo
        self._capsys = capsys

    def run(self, command: str, *options: str) -> Result:
        target = {"init": ["--repo", self.repo, "--path", str(self.root)], "validate": []}
        argv = [command, *target.get(command, ["--repo", self.repo]), "--format", "json", *options]
        transport = self.github.transport if self.github else None
        code = main(argv, transport=transport)
        captured = self._capsys.readouterr()
        return Result(code, captured.out, captured.err)

    def init(self, *options: str) -> Result:
        return self.run("init", "--apply", "--issue", ISSUE, *options)

    def set_up(self, *ruleset_options: str) -> dict[str, Result]:
        """Apply labels, settings and rulesets, each of which must succeed."""
        results = {}
        for command in SETUP:
            options = ruleset_options if command == "apply-rulesets" else ()
            results[command] = self.run(command, "--apply", *options)
            assert results[command].code == EXIT_OK, results[command].output
        return results

    def audit(self) -> Result:
        """Audit the repository as if the initialized clone had been merged."""
        listed = git(self.root, "ls-files", "-z")
        self.github.repository.files = {
            path: (self.root / path).read_text(encoding="utf-8", errors="replace")
            for path in listed.split("\0")
            if path
        }
        return self.run("audit")

    def load(self, path: str) -> dict[str, Any]:
        return yaml.safe_load((self.root / path).read_text(encoding="utf-8"))


def git(root: Path, *args: str) -> str:
    completed = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=root,
        capture_output=True,
        check=True,
    )
    return completed.stdout.decode("utf-8")


@pytest.fixture
def project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Project:
    """Return a fresh clone of a repository created from the template."""
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    root = clone_template(tmp_path, REPO)
    monkeypatch.chdir(root)
    return Project(root, MockGitHub(), capsys)


def clone_template(tmp_path: Path, repo: str) -> Path:
    """Create a local repository with the template's files whose origin is ``repo``."""
    root = tmp_path / "clone"
    root.mkdir()
    copy_template(root)
    git(root, "init", "--quiet", "--initial-branch=main")
    for key, value in (
        ("user.name", "Test"),
        ("user.email", "test@example.invalid"),
        ("commit.gpgsign", "false"),
        ("core.autocrlf", "false"),
        ("core.hooksPath", str(tmp_path / "no-hooks")),
    ):
        git(root, "config", "--local", key, value)
    git(root, "remote", "add", "origin", f"https://github.com/{repo}.git")
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "--message", "chore: create from template")
    git(root, "branch", "develop")
    return root


def assert_clean(audit: Result) -> None:
    assert audit.code == EXIT_OK, audit.output
    assert [c for c in audit.changes if c["details"].get("drift")] == []
    health = audit.report["health"]
    assert health["critical_violations"] == []
    failed = [i for i in health["indicators"] if i["status"] == "fail"]
    assert failed == []


def test_first_run_creates_everything_and_audits_clean(project: Project) -> None:
    init = project.init()
    assert init.code == EXIT_OK, init.output
    assert git(project.root, "branch", "--show-current").strip() == f"chore/{ISSUE}-project-init"
    assert not (project.root / "template-dev").exists()
    assert project.run("validate").code == EXIT_OK
    # The release automation and the release history of the template stay in the template.
    assert not (project.root / ".github" / "workflows" / "release-please.yml").exists()
    changelog = (project.root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.findall(r"^## .*$", changelog, re.MULTILINE) == ["## [Unreleased]"]
    for script in ("check_changelog.py", "check_labels.py"):
        check = [sys.executable, "-I", f"scripts/ci/{script}"]
        subprocess.run(check, cwd=project.root, check=True, capture_output=True)  # noqa: S603

    results = project.set_up()

    assert results["sync-labels"].actions() == {"create"}
    assert results["apply-rulesets"].actions() == {"create"}
    assert set(project.github.repository.refs) == {"main", "develop"}
    audit = project.audit()
    assert_clean(audit)
    assert audit.report["health"]["score"] == 100
    assert audit.report["health"]["template"]["status"] == "current"


def test_second_run_changes_nothing(project: Project) -> None:
    assert project.init().code == EXIT_OK
    project.set_up()
    head = git(project.root, "rev-parse", "HEAD")
    project.github.forget_requests()

    again = project.init()
    results = project.set_up()

    # The template-only paths are already gone, which is not an error.
    assert again.code == EXIT_OK, again.output
    assert again.actions() <= {"noop", "skipped"}
    assert git(project.root, "rev-parse", "HEAD") == head
    for command, result in results.items():
        assert result.actions() <= {"noop", "skipped"}, command
    assert project.github.writes() == []


def test_existing_labels_are_only_updated(project: Project) -> None:
    assert project.init().code == EXIT_OK
    project.github.labels.labels = {
        label["name"]: {"name": label["name"], "color": "000000", "description": ""}
        for label in project.load(".project/labels.yml")["labels"]
    }

    result = project.run("sync-labels", "--apply")

    assert result.code == EXIT_OK, result.output
    assert result.actions() == {"update"}


@pytest.mark.parametrize("command", SETUP)
def test_missing_permission_fails_without_claiming_success(project: Project, command: str) -> None:
    assert project.init().code == EXIT_OK
    project.github.deny = WRITE_METHODS

    result = project.run(command, "--apply")

    assert result.code == EXIT_FAILED
    failed = [c for c in result.changes if c["action"] == "failed"]
    assert failed
    assert all("permission denied" in c["reason"] for c in failed), failed
    assert not any(c["applied"] for c in result.changes)
    project.github.deny = ()
    assert project.audit().code == EXIT_FAILED


@pytest.mark.parametrize("command", ["init", *SETUP, "audit"])
def test_missing_read_access_is_a_clear_error(project: Project, command: str) -> None:
    project.github.deny = ("GET",)
    head = git(project.root, "rev-parse", "HEAD")

    result = project.init() if command == "init" else project.run(command)

    assert result.code == EXIT_FAILED
    assert "permission denied" in result.output
    assert "Traceback" not in result.output
    assert project.github.writes() == []
    assert git(project.root, "rev-parse", "HEAD") == head
    assert git(project.root, "status", "--porcelain") == ""


def test_template_only_content_in_a_derived_project_fails_validation(project: Project) -> None:
    assert project.init().code == EXIT_OK
    leftover = project.root / "template-dev" / "notes.md"
    leftover.parent.mkdir()
    leftover.write_text("# Notes\n", encoding="utf-8")
    git(project.root, "add", "--all")

    result = project.run("validate")

    assert result.code == EXIT_FAILED
    assert "REPO-TEMPLATE-ONLY" in result.output


def test_private_repository_on_github_free_is_reported_as_unprotected(project: Project) -> None:
    project.github.make_private_on_github_free()
    assert project.init().code == EXIT_OK
    assert project.run("sync-labels", "--apply").code == EXIT_OK
    assert project.run("configure-repo", "--apply").code == EXIT_OK

    refused = project.run("apply-rulesets", "--apply")
    accepted = project.run("apply-rulesets", "--apply", "--allow-unprotected")

    assert (refused.code, refused.actions()) == (EXIT_FAILED, {"failed"})
    assert (accepted.code, accepted.actions()) == (EXIT_OK, {"skipped"})
    for result in (refused, accepted):
        assert all(c["reason"].startswith("UNPROTECTED") for c in result.changes)
    audit = project.audit()
    assert_clean(audit)
    indicators = {i["name"]: i for i in audit.report["health"]["indicators"]}
    assert indicators["release_protection"]["status"] == "unknown"
    assert "UNPROTECTED" in indicators["release_protection"]["detail"]


def test_initialization_with_the_python_profile(project: Project) -> None:
    init = project.init("--profile", "python")
    assert init.code == EXIT_OK, init.output
    assert (project.root / ".github" / "workflows" / "python.yml").is_file()
    assert project.run("validate").code == EXIT_OK

    project.set_up()

    assert_clean(project.audit())
