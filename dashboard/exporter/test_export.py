"""Tests for the dashboard exporter, its schema, the samples and the field table of the README."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from jsonschema import Draft202012Validator, ValidationError

from export import CONFIG_SCHEMAS, ROOT, SNAPSHOT_SCHEMA, SNAPSHOT_VERSION, main

SCHEMA = json.loads(SNAPSHOT_SCHEMA.read_text(encoding="utf-8"))
CATEGORIES = (
    "identity",
    "work_items",
    "delivery",
    "ci_cd",
    "security",
    "docs",
    "agents",
    "scripts",
)
# Fingerprint of the schema structure per published version. If the test below fails, raise
# snapshot_version and add an entry; never change an entry of a published version.
FINGERPRINTS = {"1.0": "97ea0d80cd930c8efa11f0b5673c66000805823901af1bb7797666d976d59bed"}
SECRET = "ghp_" + "a" * 36
PRIVATE_TEXT = "jane.doe@example.com"


def issue(number: int, *labels: str, **extra: Any) -> dict[str, Any]:
    return {
        "number": number,
        "title": f"Call {PRIVATE_TEXT}",
        "body": SECRET,
        "labels": [{"name": label} for label in labels],
        **extra,
    }


def pull(number: int, base: str, *, draft: bool = False, reviewers: int = 0) -> dict[str, Any]:
    return {
        "number": number,
        "title": PRIVATE_TEXT,
        "base": {"ref": base},
        "draft": draft,
        "requested_reviewers": [{"login": "octocat"}] * reviewers,
        "requested_teams": [],
    }


def run(workflow: int, status: str, conclusion: str | None, seconds: int) -> dict[str, Any]:
    return {
        "name": f"Workflow {workflow}",
        "display_title": PRIVATE_TEXT,
        "workflow_id": workflow,
        "status": status,
        "conclusion": conclusion,
        "run_started_at": "2026-12-29T10:00:00Z",
        "updated_at": f"2026-12-29T10:{seconds // 60:02}:{seconds % 60:02}Z",
        "html_url": f"https://github.com/octo/app/actions/runs/{workflow}",
        "head_repository": {"full_name": "octo/app"},
    }


def config_files() -> dict[str, str]:
    texts = {
        path.name: path.read_text(encoding="utf-8") for path in (ROOT / ".project").glob("*.yml")
    }
    project = yaml.safe_load(texts["project.yml"])
    project["project"].update(
        name="App", description="Example application", status="active", is_template=False
    )
    project["technology"]["languages"] = ["python"]
    return {**texts, "project.yml": yaml.safe_dump(project)}


class FakeApi:
    """GitHub API with the same content for every repository.

    Attributes:
        replies: Body or status code per path below ``/repos/OWNER/NAME``.
        config: Text per file of ``.project/``.
        requests: Every request.
    """

    def __init__(self) -> None:
        self.config = config_files()
        self.requests: list[httpx.Request] = []
        self.replies: dict[str, Any] = {
            "": {
                "default_branch": "main",
                "html_url": "https://github.com/octo/app",
                "has_issues": True,
            },
            "/releases/latest": {
                "tag_name": "v1.2.0",
                "published_at": "2026-12-01T08:00:00Z",
                "html_url": "https://github.com/octo/app/releases/tag/v1.2.0",
            },
            "/issues": [
                issue(1, "type:bug", "priority:high", "status:ready", "effort:s", "agent:ready"),
                issue(2, "type:documentation", "status:triage", "type:Not Valid", "other"),
                issue(3, "type:bug", pull_request={}),
            ],
            "/pulls": [
                pull(3, "develop", reviewers=1),
                pull(4, "main"),
                pull(5, "develop", draft=True),
            ],
            "/actions/runs": {
                "workflow_runs": [
                    run(1, "in_progress", None, 0),
                    run(2, "completed", "success", 60),
                    run(1, "completed", "failure", 120),
                    run(1, "completed", "cancelled", 30),
                ]
            },
            "/actions/artifacts": {"total_count": 7},
            "/dependabot/alerts": [{"security_vulnerability": {"severity": "high"}}],
            "/code-scanning/alerts": [
                {"rule": {"security_severity_level": "medium"}},
                {"rule": {"security_severity_level": None}},
            ],
            "/contents/docs/architecture/adr": [
                {"name": name, "path": f"docs/architecture/adr/{name}"}
                for name in ("README.md", "0000-adr-template.md", "0001-use-issues.md")
            ],
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = "/" + "/".join(request.url.path.split("/")[4:])
        path = "" if path == "/" else path
        if path.startswith("/contents/.project/"):
            text = self.config.get(path.rpartition("/")[2])
            if text is None:
                return httpx.Response(404, json={"message": "Not Found"})
            content = base64.encodebytes(text.encode("utf-8")).decode("ascii")
            return httpx.Response(200, json={"content": content})
        reply = self.replies.get(path, 404)
        if isinstance(reply, int):
            return httpx.Response(reply, json={"message": PRIVATE_TEXT})
        return httpx.Response(200, json=reply)


def audit_entry(name: str, status: str = "passed", *, leak: bool = False) -> dict[str, Any]:
    """Return an entry of the owner audit report."""
    audited = status in ("passed", "findings")
    names = (
        "readme",
        "docs_index",
        "security_configuration",
        "secret_findings",
        "release_protection",
    )
    critical = names[2:]
    failed = {"secret_findings"} if leak else set()
    score = 49 if leak else 100
    health = {
        "score": score,
        "capped": leak,
        "note": "",
        "critical_violations": sorted(failed),
        "indicators": [
            {
                "name": n,
                "status": "fail" if n in failed else "pass",
                "detail": "",
                "critical": n in critical,
                "weight": 10,
            }
            for n in names
        ],
        "template": {"status": "current", "configured": "0.2.0", "latest": "0.2.0", "detail": ""},
    }
    report = {
        "report_version": "1.1",
        "tool": {"name": "engineering-bootstrap", "version": "0.2.0"},
        "command": "audit",
        "mode": "dry-run",
        "target": name,
        "generated_at": "2026-12-29T09:00:00+00:00",
        "summary": dict.fromkeys(("create", "update", "delete", "noop", "skipped", "failed"), 0),
        "changes": [],
        "health": health,
    }
    return {
        "name": name,
        "visibility": "public",
        "archived": False,
        "template_source": "octo/template" if audited else None,
        "template_version": "0.2.0" if audited else None,
        "status": status,
        "score": score if audited else None,
        "error": f"message with {PRIVATE_TEXT}" if status == "failed" else "",
        "audit": report if audited else None,
    }


def owner_report(*entries: dict[str, Any]) -> dict[str, Any]:
    counts = dict.fromkeys(("passed", "findings", "failed", "unconfigured"), 0)
    for entry in entries:
        counts[entry["status"]] += 1
    return {
        "report_version": "1.0",
        "tool": {"name": "engineering-bootstrap", "version": "0.2.0"},
        "owner": "octo",
        "generated_at": "2026-12-29T09:00:00+00:00",
        "private_included": False,
        "summary": {
            "repositories": len(entries),
            **counts,
            "excluded": 0,
            "drift_items": 0,
            "security_violations": 0,
        },
        "security_violations": [],
        "repositories": list(entries),
        "excluded": [],
    }


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    return FakeApi()


def export(api: FakeApi, directory: Path, *entries: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Run the exporter and return the validated snapshots by repository."""
    audit = directory / "audit.json"
    audit.write_text(json.dumps(owner_report(*entries)), encoding="utf-8")
    output = directory / "snapshots"
    arguments = ["--audit", str(audit), "--output", str(output)]
    assert main(arguments, transport=httpx.MockTransport(api)) == 0
    snapshots = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(output.iterdir())]
    for snapshot in snapshots:
        Draft202012Validator(SCHEMA).validate(snapshot)
    return {snapshot["repository"]: snapshot for snapshot in snapshots}


def fields(schema: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield the path and schema of every field below health and the categories."""
    for name in ("health", *CATEGORIES):
        part = schema["properties"][name]
        if "x-source" in part:
            yield name, part
        else:
            yield from ((f"{name}.{key}", value) for key, value in part["properties"].items())


def structure(node: Any) -> Any:
    if isinstance(node, dict):
        return {
            k: structure(v) for k, v in node.items() if not isinstance(v, str) or k != "description"
        }
    return [structure(item) for item in node] if isinstance(node, list) else node


def test_owner_with_several_repositories_yields_one_valid_snapshot_each(
    api: FakeApi, tmp_path: Path
) -> None:
    snapshots = export(
        api,
        tmp_path,
        audit_entry("octo/app"),
        audit_entry("octo/leaky", "findings", leak=True),
        audit_entry("octo/broken", "failed"),
        audit_entry("octo/plain", "unconfigured"),
    )

    assert set(snapshots) == {"octo/app", "octo/leaky", "octo/broken", "octo/plain"}
    assert {request.method for request in api.requests} == {"GET"}
    assert snapshots["octo/leaky"]["health"]["score"] == 49
    assert snapshots["octo/leaky"]["security"]["critical_violations"] == ["secret_findings"]


def test_snapshot_combines_configuration_audit_and_api(api: FakeApi, tmp_path: Path) -> None:
    snapshot = export(api, tmp_path, audit_entry("octo/app"))["octo/app"]

    assert snapshot["unavailable"] == []
    assert snapshot["identity"]["purpose"] == "Example application"
    assert snapshot["identity"]["stack"]["languages"] == ["python"]
    assert snapshot["identity"]["version"] == "v1.2.0"
    assert snapshot["work_items"] == {
        "open": 2,
        "by_type": {"bug": 1, "documentation": 1},
        "by_priority": {"high": 1},
        "by_status": {"ready": 1, "triage": 1},
        "by_effort": {"s": 1},
        "agent_ready": 1,
    }
    delivery = snapshot["delivery"]
    assert (delivery["open_pull_requests"], delivery["draft_pull_requests"]) == (3, 1)
    assert (delivery["review_requested"], delivery["release_candidates"]) == (1, [4])
    assert snapshot["ci_cd"]["branch"] == "develop"
    assert snapshot["ci_cd"]["artifacts"] == 7
    assert snapshot["ci_cd"]["recent_runs"] == {
        "total": 4,
        "success": 1,
        "failure": 1,
        "other": 1,
        "in_progress": 1,
        "average_duration_seconds": 70,
    }
    latest = {
        w["name"]: (w["status"], w["duration_seconds"]) for w in snapshot["ci_cd"]["workflows"]
    }
    assert latest == {"Workflow 1": ("in_progress", None), "Workflow 2": ("completed", 60)}
    none = dict.fromkeys(("critical", "high", "medium", "low", "other"), 0)
    assert snapshot["security"]["dependabot_alerts"] == {**none, "high": 1}
    assert snapshot["security"]["code_scanning_alerts"] == {**none, "medium": 1, "other": 1}
    assert snapshot["security"]["policy"]["secret_scanning"] is True
    assert snapshot["docs"]["adrs"] == ["docs/architecture/adr/0001-use-issues.md"]
    assert snapshot["docs"]["open_documentation_issues"] == 1
    assert snapshot["agents"]["issues"] == {"ready": 1}


@pytest.mark.parametrize(
    ("status", "reason"),
    [(404, "not_available"), (403, "forbidden"), (501, "request_failed")],
)
def test_unreadable_data_is_unknown_and_not_zero(
    api: FakeApi, tmp_path: Path, status: int, reason: str
) -> None:
    api.replies["/dependabot/alerts"] = status
    api.replies["/issues"] = status

    snapshot = export(api, tmp_path, audit_entry("octo/app"))["octo/app"]

    assert snapshot["security"]["dependabot_alerts"] is None
    assert snapshot["work_items"] is None
    assert {(entry["field"], entry["reason"]) for entry in snapshot["unavailable"]} == {
        ("security.dependabot_alerts", reason),
        ("work_items", reason),
        ("docs.open_documentation_issues", reason),
        ("agents.issues", reason),
    }


def test_unexpected_reply_does_not_stop_the_export(api: FakeApi, tmp_path: Path) -> None:
    api.replies["/actions/runs"] = {"unexpected": []}
    api.replies["/pulls"] = [{"number": 1}]

    snapshot = export(api, tmp_path, audit_entry("octo/app"))["octo/app"]

    reasons = {entry["field"]: entry["reason"] for entry in snapshot["unavailable"]}
    assert reasons["ci_cd.recent_runs"] == "request_failed"
    assert reasons["delivery.open_pull_requests"] == "request_failed"
    assert snapshot["work_items"]["open"] == 2


def test_defective_repository_does_not_stop_the_others(
    api: FakeApi, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = api.config
    audit = tmp_path / "audit.json"
    entries = [audit_entry("octo/deep", "failed"), audit_entry("octo/app")]
    audit.write_text(json.dumps(owner_report(*entries)), encoding="utf-8")

    def reply(request: httpx.Request) -> httpx.Response:
        deep = "/octo/deep/" in request.url.path
        api.config = {**good, "project.yml": "[" * 5000} if deep else good
        return api(request)

    arguments = ["--audit", str(audit), "--output", str(tmp_path / "out")]
    assert main(arguments, transport=httpx.MockTransport(reply)) == 1
    assert "no snapshot of octo/deep: RecursionError" in capsys.readouterr().err
    assert [path.name for path in (tmp_path / "out").iterdir()] == ["app.json"]


def test_invalid_token_keeps_the_existing_snapshots(
    api: FakeApi, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export(api, tmp_path, audit_entry("octo/app"))
    before = (tmp_path / "snapshots/app.json").read_bytes()
    arguments = ["--audit", str(tmp_path / "audit.json"), "--output", str(tmp_path / "snapshots")]
    denied = httpx.MockTransport(lambda _: httpx.Response(401, json={"message": "Bad credentials"}))

    assert main(arguments, transport=denied) == 1
    assert "export stopped at octo/app" in capsys.readouterr().err
    assert (tmp_path / "snapshots/app.json").read_bytes() == before


def test_hidden_repository_has_unknown_and_not_absent_values(api: FakeApi, tmp_path: Path) -> None:
    api.replies.clear()

    snapshot = export(api, tmp_path, audit_entry("octo/app", "failed"))["octo/app"]

    reasons = {entry["field"]: entry["reason"] for entry in snapshot["unavailable"]}
    assert reasons["delivery.latest_release"] == "not_available"
    assert reasons["docs.adrs"] == "not_available"
    assert reasons["identity.template.source"] == "not_audited"
    assert snapshot["docs"]["adrs"] is None


def test_disabled_issues_are_not_zero_issues(api: FakeApi, tmp_path: Path) -> None:
    api.replies[""]["has_issues"] = False
    api.replies["/issues"] = []

    snapshot = export(api, tmp_path, audit_entry("octo/app"))["octo/app"]

    assert snapshot["work_items"] is None
    assert {"field": "work_items", "reason": "not_available"} in snapshot["unavailable"]


def test_runs_of_forks_are_not_counted(api: FakeApi, tmp_path: Path) -> None:
    runs = api.replies["/actions/runs"]["workflow_runs"]
    fork = run(9, "completed", "failure", 10)
    runs[:0] = [
        {**fork, "head_repository": {"full_name": "someone/app"}},
        {**fork, "head_repository": None},
    ]

    snapshot = export(api, tmp_path, audit_entry("octo/app"))["octo/app"]

    assert snapshot["ci_cd"]["recent_runs"]["total"] == 4
    assert "Workflow 9" not in {w["name"] for w in snapshot["ci_cd"]["workflows"]}


def test_hostile_description_is_exported_safely(api: FakeApi, tmp_path: Path) -> None:
    project = yaml.safe_load(api.config["project.yml"])
    project["project"]["description"] = "x\ud800" + "a" * 200_000
    api.config["project.yml"] = json.dumps(project)

    started = time.perf_counter()
    snapshot = export(api, tmp_path, audit_entry("octo/app"))["octo/app"]

    assert snapshot["identity"]["purpose"].startswith("x?aaa")
    # A pattern with quadratic run time needs minutes for this length.
    assert time.perf_counter() - started < 30


def test_missing_release_and_adrs_are_known_to_be_absent(api: FakeApi, tmp_path: Path) -> None:
    del api.replies["/releases/latest"], api.replies["/contents/docs/architecture/adr"]

    snapshot = export(api, tmp_path, audit_entry("octo/app"))["octo/app"]

    assert snapshot["delivery"]["latest_release"] is None
    assert snapshot["docs"]["adrs"] == []
    assert snapshot["unavailable"] == []


def test_repository_without_configuration_uses_the_default_branch(
    api: FakeApi, tmp_path: Path
) -> None:
    snapshot = export(api, tmp_path, audit_entry("octo/plain", "unconfigured"))["octo/plain"]

    reasons = {entry["field"]: entry["reason"] for entry in snapshot["unavailable"]}
    assert snapshot["ci_cd"]["branch"] == "main"
    assert snapshot["scripts"] is None
    assert reasons["scripts"] == "not_configured"
    assert reasons["health.score"] == "not_audited"
    assert not any("/contents/.project/" in request.url.path for request in api.requests)


def test_invalid_configuration_is_reported(api: FakeApi, tmp_path: Path) -> None:
    api.config["workflow.yml"] = "schema_version: '1.2'\n"

    snapshot = export(api, tmp_path, audit_entry("octo/app", "failed"))["octo/app"]

    reasons = {entry["field"]: entry["reason"] for entry in snapshot["unavailable"]}
    assert snapshot["identity"]["purpose"] is None
    assert reasons["identity.purpose"] == "invalid_configuration"


def test_snapshots_contain_no_secrets_or_personal_data(api: FakeApi, tmp_path: Path) -> None:
    project = yaml.safe_load(api.config["project.yml"])
    project["project"]["description"] = f"Ask {PRIVATE_TEXT}, token {SECRET}"
    api.config["project.yml"] = yaml.safe_dump(project)
    api.replies["/code-scanning/alerts"] = 403

    snapshots = export(api, tmp_path, audit_entry("octo/app"), audit_entry("octo/broken", "failed"))

    text = json.dumps(snapshots)
    assert PRIVATE_TEXT not in text
    assert SECRET not in text
    assert "test-token" not in text
    assert snapshots["octo/app"]["identity"]["purpose"] == "Ask ***, token ***"


def test_scripts_are_never_inferred_from_files(api: FakeApi, tmp_path: Path) -> None:
    api.replies["/contents/scripts"] = [{"name": "deploy.cmd", "path": "scripts/deploy.cmd"}]

    assert export(api, tmp_path, audit_entry("octo/app"))["octo/app"]["scripts"] == []


def test_declared_scripts_have_their_approval_level(
    api: FakeApi, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No published schema of workflow.yml allows scripts yet (FEAT-054).
    schemas = tmp_path / "schemas"
    schemas.mkdir()
    for path in CONFIG_SCHEMAS.glob("*.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        if path.name.startswith("workflow-"):
            schema["properties"]["scripts"] = {"type": "array"}
        (schemas / path.name).write_text(json.dumps(schema), encoding="utf-8")
    monkeypatch.setattr("export.CONFIG_SCHEMAS", schemas)
    script = {"id": "build", "command": "make build", "approval": "environment"}
    api.config["workflow.yml"] += yaml.safe_dump({"scripts": [{**script, "secrets": ["KEY"]}]})

    assert export(api, tmp_path, audit_entry("octo/app"))["octo/app"]["scripts"] == [script]


@pytest.mark.parametrize("name", ["octo/..\\..\\evil", "octo/a?b"])
def test_unsafe_repository_name_is_refused(
    api: FakeApi, tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    audit = tmp_path / "audit.json"
    audit.write_text(json.dumps(owner_report(audit_entry(name))), encoding="utf-8")

    assert main(["--audit", str(audit), "--output", str(tmp_path / "out")]) == 1
    assert "invalid repository name" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("content", ["", "{}", '{"report_version": "9.0"}'])
def test_unusable_audit_report_is_refused(
    api: FakeApi, tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str
) -> None:
    audit = tmp_path / "audit.json"
    audit.write_text(content, encoding="utf-8")

    assert main(["--audit", str(audit), "--output", str(tmp_path / "out")]) == 1
    assert "cannot export" in capsys.readouterr().err


def test_schema_covers_all_categories_and_names_the_source_of_every_field() -> None:
    Draft202012Validator.check_schema(SCHEMA)
    assert set(CATEGORIES) <= set(SCHEMA["required"])
    for path, part in fields(SCHEMA):
        assert part.get("x-source") in ("config", "audit", "api"), path


def test_schema_change_needs_a_new_snapshot_version() -> None:
    canonical = json.dumps(structure(SCHEMA), sort_keys=True).encode("utf-8")

    assert SCHEMA["properties"]["snapshot_version"]["const"] == SNAPSHOT_VERSION
    assert hashlib.sha256(canonical).hexdigest() == FINGERPRINTS[SNAPSHOT_VERSION]


def test_readme_lists_every_field_with_its_source() -> None:
    readme = (ROOT / "dashboard/README.md").read_text(encoding="utf-8")
    listed = dict(re.findall(r"^\| `([a-z_.]+)` \| (config|audit|api) \|", readme, re.MULTILINE))

    assert listed == {path: part["x-source"] for path, part in fields(SCHEMA)}


def test_samples_match_the_schema() -> None:
    samples = {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in (ROOT / "dashboard/samples").glob("*.json")
    }

    assert {sample["health"]["status"] for sample in samples.values()} == {
        "passed",
        "findings",
        "failed",
        "unconfigured",
    }
    for name, sample in samples.items():
        Draft202012Validator(SCHEMA).validate(sample)
        assert sample["repository"].endswith(f"/{name}")


def test_schema_refuses_undeclared_fields() -> None:
    sample = json.loads((ROOT / "dashboard/samples/healthy-app.json").read_text(encoding="utf-8"))
    changed = copy.deepcopy(sample)
    changed["identity"]["owner_mail"] = PRIVATE_TEXT

    with pytest.raises(ValidationError):
        Draft202012Validator(SCHEMA).validate(changed)
