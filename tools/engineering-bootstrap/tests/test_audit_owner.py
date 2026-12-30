"""Tests for the read-only audit of all repositories of an owner."""

from __future__ import annotations

import base64
import json
import re
from importlib import resources
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from conftest import FakeGitHub, FakeRepository
from jsonschema import Draft202012Validator

from engineering_bootstrap import audit_owner
from engineering_bootstrap.audit_owner import AUDIT_REPORT_VERSION, REQUEST_RESERVE
from engineering_bootstrap.cli import EXIT_FAILED, EXIT_OK, EXIT_USAGE, main
from engineering_bootstrap.report import REPORT_VERSION

OWNER = "octo"
SETUP = ("sync-labels", "configure-repo", "apply-rulesets")


def not_found() -> httpx.Response:
    return httpx.Response(404, json={"message": "Not Found"})


class FakeOwner:
    """An account with several repositories.

    Attributes:
        kind: ``User`` or ``Organization``.
        login: User of the token; None answers like the token of an app.
        remaining: Requests left in this hour; None answers like a server without a limit.
        denied: Repositories whose files the token may not read.
        broken: End of the paths that answer with a server error that is not retried.
        requests: ``(method, path)`` of every request.
    """

    def __init__(self, config_dir: Path) -> None:
        self.config = {
            path.relative_to(config_dir.parent).as_posix(): path.read_text(encoding="utf-8")
            for path in config_dir.glob("*.yml")
        }
        self.kind = "User"
        self.login: str | None = OWNER
        self.remaining: int | None = 5000
        self.denied: set[str] = set()
        self.broken: tuple[str, ...] = ()
        self.repositories: dict[str, tuple[FakeRepository, FakeGitHub]] = {}
        self.archived: set[str] = set()
        self.requests: list[tuple[str, str]] = []

    def add(self, name: str, *, configured: bool = True) -> FakeRepository:
        """Add a repository; a configured one matches its configuration."""
        repo = f"{OWNER}/{name}"
        fake = FakeRepository(repo)
        self.repositories[repo] = (fake, FakeGitHub(repo))
        if configured:
            fake.files = dict(self.config)
            project = yaml.safe_load(fake.files[".project/project.yml"])
            project["project"]["is_template"] = False
            project["template"] = {"source": "octo/template", "version": "0.1.0"}
            fake.files[".project/project.yml"] = yaml.safe_dump(project)
            for command in SETUP:
                assert self.main(command, "--repo", repo, "--apply") == EXIT_OK
        return fake

    def main(self, *arguments: str) -> int:
        return main(list(arguments), transport=httpx.MockTransport(self))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        if self.broken and path.endswith(self.broken):
            return httpx.Response(501, json={"message": "Server Error"})
        if path == f"/users/{OWNER}":
            return httpx.Response(200, json={"login": OWNER, "type": self.kind})
        if path == "/user":
            if self.login is None:
                return httpx.Response(403, json={"message": "Resource not accessible"})
            return httpx.Response(200, json={"login": self.login})
        if path == "/rate_limit":
            if self.remaining is None:
                return not_found()
            core = {"remaining": self.remaining}
            return httpx.Response(200, json={"resources": {"core": core}})
        if path in ("/user/repos", f"/users/{OWNER}/repos", f"/orgs/{OWNER}/repos"):
            listed = [
                {**fake.settings, "archived": repo in self.archived}
                for repo, (fake, _) in self.repositories.items()
                if not fake.settings["private"]
                or path == "/user/repos"
                or (path == f"/orgs/{OWNER}/repos" and self.login != "outsider")
            ]
            return httpx.Response(200, json=listed)
        repo = "/".join(path.split("/")[2:4])
        if repo not in self.repositories:
            return not_found()
        fake, labels = self.repositories[repo]
        contents = f"/repos/{repo}/contents/"
        if path.startswith(contents):
            if repo in self.denied:
                return httpx.Response(403, json={"message": "Resource not accessible"})
            text = fake.files.get(path.removeprefix(contents))
            if text is None:
                return not_found()
            encoded = base64.encodebytes(text.encode("utf-8")).decode("ascii")
            return httpx.Response(200, json={"content": encoded, "encoding": "base64"})
        return labels(request) if path.startswith(f"/repos/{repo}/labels") else fake(request)


@pytest.fixture
def owner(template_config_dir: Path, monkeypatch: pytest.MonkeyPatch) -> FakeOwner:
    """Return an account without repositories; the current directory has the schemas."""
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.chdir(template_config_dir.parent)
    return FakeOwner(template_config_dir)


def audit(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str], *options: str
) -> tuple[int, dict[str, Any]]:
    """Run the audit and check the report against the schemas."""
    capsys.readouterr()
    owner.requests.clear()
    code = owner.main("audit", "--owner", OWNER, "--format", "json", *options)
    report = json.loads(capsys.readouterr().out)
    validate(report, f"audit-report-{AUDIT_REPORT_VERSION}")
    for entry in report["repositories"]:
        if entry["audit"] is not None:
            validate(entry["audit"], f"report-{REPORT_VERSION}")
    assert {method for method, _ in owner.requests} == {"GET"}
    return code, report


def validate(document: dict[str, Any], schema: str) -> None:
    path = resources.files("engineering_bootstrap") / f"schemas/{schema}.schema.json"
    Draft202012Validator(json.loads(path.read_text(encoding="utf-8"))).validate(document)


def statuses(report: dict[str, Any]) -> dict[str, str]:
    return {entry["name"]: entry["status"] for entry in report["repositories"]}


def test_three_repositories_yield_one_report_with_the_scores_of_the_single_audits(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    owner.add("clean").files["README.md"] = "# Clean\n"
    owner.add("drifted").settings["has_wiki"] = True
    owner.add("leaky").secret_alerts = [{"number": 1}]

    code, report = audit(owner, capsys)

    assert code == EXIT_FAILED
    assert statuses(report) == {
        "octo/clean": "passed",
        "octo/drifted": "findings",
        "octo/leaky": "findings",
    }
    assert report["summary"]["drift_items"] == 1
    assert report["security_violations"] == [
        {
            "repository": "octo/leaky",
            "indicator": "secret_findings",
            "detail": "1 open secret scanning alert(s)",
        }
    ]
    scores = {}
    for entry in report["repositories"]:
        # The single audit reads the configuration of the checkout.
        config = tmp_path / entry["name"] / ".project"
        (config / "schemas").mkdir(parents=True)
        for schema in Path(".project/schemas").iterdir():
            (config / "schemas" / schema.name).write_bytes(schema.read_bytes())
        for path, text in owner.repositories[entry["name"]][0].files.items():
            (config.parent / path).write_text(text, encoding="utf-8")
        owner.main("audit", "--repo", entry["name"], "--config", str(config), "--format", "json")
        scores[entry["name"]] = json.loads(capsys.readouterr().out)["health"]["score"]
        assert entry["template_source"] == "octo/template"
    assert {entry["name"]: entry["score"] for entry in report["repositories"]} == scores
    assert scores["octo/clean"] > scores["octo/drifted"]


def test_repositories_are_compared_with_their_own_configuration(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = owner.add("custom")
    data = yaml.safe_load(fake.files[".project/bootstrap.yml"])
    data["repository_settings"]["has_wiki"] = True
    fake.files[".project/bootstrap.yml"] = yaml.safe_dump(data)
    fake.settings["has_wiki"] = True

    code, report = audit(owner, capsys)

    assert code == EXIT_OK
    assert statuses(report) == {"octo/custom": "passed"}


def test_archived_template_and_foreign_repositories_are_excluded_with_the_reason(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str]
) -> None:
    owner.add("old")
    owner.archived.add("octo/old")
    owner.add("template").settings["is_template"] = True
    owner.add("other", configured=False)
    owner.add("tool", configured=False).files[".project/project.yml"] = "name: tool\n"

    code, report = audit(owner, capsys)

    assert code == EXIT_OK
    assert report["repositories"] == []
    assert {entry["name"]: entry["reason"] for entry in report["excluded"]} == {
        "octo/old": "archived",
        "octo/template": "template repository",
        "octo/other": "no .project/project.yml with template.source",
        "octo/tool": "no .project/project.yml with template.source",
    }


def test_include_all_covers_the_excluded_repositories(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str]
) -> None:
    owner.add("old")
    owner.archived.add("octo/old")
    owner.add("other", configured=False)

    code, report = audit(owner, capsys, "--include-all")

    assert code == EXIT_OK
    assert statuses(report) == {"octo/old": "passed", "octo/other": "unconfigured"}
    assert report["excluded"] == []


def test_failures_are_recorded_and_do_not_stop_the_run(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str]
) -> None:
    owner.add("a-denied")
    owner.denied.add("octo/a-denied")
    owner.add("b-broken").files[".project/project.yml"] = "project: [\n"
    del owner.add("c-incomplete").files[".project/labels.yml"]
    outdated = owner.add("d-outdated")
    data = yaml.safe_load(outdated.files[".project/labels.yml"])
    outdated.files[".project/labels.yml"] = yaml.safe_dump({**data, "schema_version": "9.9"})
    owner.add("e-limited").settings["permissions"] = {"admin": False}
    owner.add("f-clean")

    code, report = audit(owner, capsys)

    errors = {entry["name"]: entry["error"] for entry in report["repositories"]}
    assert code == EXIT_FAILED
    assert set(statuses(report).values()) == {"failed", "passed"}
    assert statuses(report)["octo/f-clean"] == "passed"
    assert report["summary"]["failed"] == 5
    assert "permission denied" in errors["octo/a-denied"]
    assert "invalid YAML syntax" in errors["octo/b-broken"]
    assert "labels.yml:(root): file not found" in errors["octo/c-incomplete"]
    assert "unsupported schema_version '9.9'" in errors["octo/d-outdated"]
    # Partly checked: the audit itself names what could not be read.
    assert errors["octo/e-limited"] == ""


@pytest.mark.parametrize(
    ("broken", "unchecked"),
    [("/secret-scanning/alerts", "secret_findings"), ("/git/trees/main", "ci_workflows")],
)
def test_repository_with_an_unanswered_check_does_not_pass(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str], broken: str, unchecked: str
) -> None:
    owner.add("demo")
    owner.broken = (broken,)

    code, report = audit(owner, capsys)

    entry = report["repositories"][0]
    assert code == EXIT_FAILED
    assert entry["status"] == "failed"
    assert unchecked in entry["error"]
    assert entry["audit"] is not None


def test_yaml_aliases_are_refused(owner: FakeOwner, capsys: pytest.CaptureFixture[str]) -> None:
    levels = "\n".join(f"l{n}: &l{n} [{', '.join([f'*l{n - 1}'] * 10)}]" for n in range(1, 12))
    bomb = f"template: {{source: a/b}}\nl0: &l0 [x]\n{levels}\nproject: *l11\n"
    owner.add("bomb").files[".project/project.yml"] = bomb

    code, report = audit(owner, capsys)

    assert code == EXIT_FAILED
    assert "YAML aliases are not supported" in report["repositories"][0]["error"]


def test_branch_name_cannot_select_another_endpoint(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = owner.add("demo")
    project = yaml.safe_load(fake.files[".project/project.yml"])
    project["repository"]["development_branch"] = "a/../../../../../user/emails"
    fake.files[".project/project.yml"] = yaml.safe_dump(project)

    code, report = audit(owner, capsys)

    assert code == EXIT_FAILED
    assert statuses(report) == {"octo/demo": "failed"}
    assert not any("emails" in path for _, path in owner.requests)


def test_unexpected_error_is_limited_to_its_repository(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    owner.add("bad")
    owner.add("good")
    original = audit_owner.run_audit

    def run_audit(client: Any, repo: str, config: Any) -> Any:
        if repo == "octo/bad":
            raise KeyError("surprise")
        return original(client, repo, config)

    monkeypatch.setattr(audit_owner, "run_audit", run_audit)

    code, report = audit(owner, capsys)

    assert code == EXIT_FAILED
    assert statuses(report) == {"octo/bad": "failed", "octo/good": "passed"}
    assert "unexpected KeyError" in report["repositories"][0]["error"]


def test_request_reserve_stops_further_audits(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str]
) -> None:
    owner.add("demo")
    owner.remaining = REQUEST_RESERVE - 1

    code, report = audit(owner, capsys)

    assert code == EXIT_FAILED
    assert f"only {REQUEST_RESERVE - 1} API requests are left" in report["repositories"][0]["error"]
    assert not any(path.endswith("/rulesets") for _, path in owner.requests)


def test_server_without_a_rate_limit_is_audited(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str]
) -> None:
    owner.add("demo")
    owner.remaining = None

    assert audit(owner, capsys)[0] == EXIT_OK


@pytest.mark.parametrize(
    ("kind", "login", "endpoint", "visible"),
    [
        ("User", "Octo", "/user/repos", True),
        ("User", "someone", "/users/octo/repos", False),
        ("User", None, "/users/octo/repos", False),
        ("Organization", "someone", "/orgs/octo/repos", True),
        ("Organization", "outsider", "/orgs/octo/repos", False),
    ],
)
def test_repositories_are_listed_as_far_as_the_token_allows(
    owner: FakeOwner,
    capsys: pytest.CaptureFixture[str],
    kind: str,
    login: str | None,
    endpoint: str,
    visible: bool,
) -> None:
    owner.add("secret", configured=False).make_private()
    owner.kind, owner.login = kind, login

    _, report = audit(owner, capsys)

    assert ("GET", endpoint) in owner.requests
    assert report["private_included"] is visible
    assert len(report["excluded"]) == int(visible)


def test_text_report_lists_violations_first_and_every_repository(
    owner: FakeOwner, capsys: pytest.CaptureFixture[str]
) -> None:
    owner.add("leaky").secret_alerts = [{"number": 1}]
    owner.add("other", configured=False)
    owner.login = None

    code = owner.main("audit", "--owner", OWNER)

    out = capsys.readouterr().out
    assert code == EXIT_FAILED
    assert "Only public repositories" in out
    assert out.index("secret_findings: 1 open") < out.index("Repositories:")
    assert re.search(r"^  findings +octo/leaky: score \d+/100, 0 drift item\(s\)$", out, re.M)
    assert "octo/other: no .project/project.yml" in out
    assert "1 repositories, 0 passed, 1 findings" in out


def test_report_file_contains_the_owner_report(
    owner: FakeOwner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "audit.json"

    assert owner.main("audit", "--owner", OWNER, "--report-file", str(target)) == EXIT_OK

    assert "none" in capsys.readouterr().out
    validate(json.loads(target.read_text(encoding="utf-8")), f"audit-report-{AUDIT_REPORT_VERSION}")


@pytest.mark.parametrize(
    "arguments",
    [
        ("--owner", "octo/demo"),
        ("--owner", "../x"),
        ("--owner", OWNER, "--apply"),
        ("--repo", "octo/demo", "--include-all"),
    ],
)
def test_invalid_usage_sends_no_request(owner: FakeOwner, arguments: tuple[str, ...]) -> None:
    assert owner.main("audit", *arguments) == EXIT_USAGE
    assert owner.requests == []


def test_missing_schemas_fail_before_any_request(
    owner: FakeOwner, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = owner.main("audit", "--owner", OWNER, "--config", str(tmp_path / "x" / "bootstrap.yml"))

    assert code == EXIT_FAILED
    assert "no schemas in" in capsys.readouterr().err
    assert owner.requests == []


def test_missing_token_fails(
    owner: FakeOwner, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GITHUB_TOKEN")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr("shutil.which", lambda _: None)
    monkeypatch.setenv("PATH", "")

    assert owner.main("audit", "--owner", OWNER) == EXIT_FAILED
    assert owner.requests == []


def test_unknown_owner_fails(owner: FakeOwner, capsys: pytest.CaptureFixture[str]) -> None:
    assert owner.main("audit", "--owner", "nobody") == EXIT_FAILED
    assert "cannot list the repositories of nobody" in capsys.readouterr().err
