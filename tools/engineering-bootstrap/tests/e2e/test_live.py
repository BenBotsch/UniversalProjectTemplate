"""Live flow against one public and one private test repository on GitHub.

Skipped unless the repositories are named in the environment; see README.md in this directory.
The suite initializes a local copy of the current template and applies its configuration to the
test repository. It changes labels, settings, branches and rulesets there, but pushes nothing.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from test_bootstrap_flow import SETUP, Project, Result, clone_template

from engineering_bootstrap.cli import EXIT_OK
from engineering_bootstrap.github import GitHubClient, resolve_token

# Guard against a mistyped variable: the suite never writes to a repository with another name.
NAME_PREFIX = "upt-smoke-"


def assert_succeeded(result: Result) -> None:
    assert result.code == EXIT_OK, result.output
    assert "failed" not in result.actions(), result.output


@pytest.mark.parametrize("visibility", ["public", "private"])
def test_live_bootstrap(
    visibility: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    variable = f"UPT_E2E_{visibility.upper()}_REPOSITORY"
    repo = os.environ.get(variable)
    if not repo:
        pytest.skip(f"{variable} is not set")
    assert repo.partition("/")[2].startswith(NAME_PREFIX), f"{variable} must name a test repository"
    with GitHubClient(resolve_token()) as client:
        assert client.get_json(f"/repos/{repo}")["private"] is (visibility == "private"), repo

    root = clone_template(tmp_path, repo)
    monkeypatch.chdir(root)
    project = Project(root, None, capsys, repo)
    # A private repository on GitHub Free offers no rulesets.
    options = ("--allow-unprotected",) if visibility == "private" else ()

    assert_succeeded(project.init())
    assert_succeeded(project.run("validate"))
    project.set_up(*options)

    for command in SETUP:
        again = project.run(command, "--apply", *(options if command == "apply-rulesets" else ()))
        assert_succeeded(again)
        assert again.actions() <= {"noop", "skipped"}, again.output

    # The exit code and the health score also judge the files on GitHub, which nothing pushed.
    audit = project.run("audit")
    assert "failed" not in audit.actions(), audit.output
    assert [c for c in audit.changes if c["details"].get("drift")] == [], audit.output
