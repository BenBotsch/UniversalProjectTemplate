"""Command line interface ``project-bootstrap``.

Every command runs as a dry run unless ``--apply`` is given. Exit codes:

- ``0``: the run succeeded.
- ``1``: a change failed, ``audit`` found drift or a security violation or could not check
  everything, the configuration is invalid, no token is available, or ``apply-rulesets`` found an
  unprotected repository without ``--allow-unprotected``.
- ``2``: invalid usage or an unconfirmed prune.

``init`` refuses to run against a template repository with exit code ``1``, and so does
``apply-profile`` in the template checkout itself.
"""

from __future__ import annotations

import argparse
import datetime
import logging
import re
import sys
from collections.abc import Sequence
from pathlib import Path

import httpx

from engineering_bootstrap import __version__
from engineering_bootstrap.audit import run_audit
from engineering_bootstrap.audit_owner import OwnerReport, render_owner_text, run_owner_audit
from engineering_bootstrap.config import (
    CONFIG_NAMES,
    SCHEMA_DIR_NAME,
    ConfigError,
    ProjectConfig,
    load_config,
    resolve_config_dir,
    validate_config,
)
from engineering_bootstrap.engine import Action, Change, Engine
from engineering_bootstrap.git import Git, GitError
from engineering_bootstrap.github import (
    AuthenticationError,
    GitHubClient,
    GitHubError,
    RedactingFilter,
    install_redaction,
    resolve_token,
)
from engineering_bootstrap.health import evaluate_health
from engineering_bootstrap.report import Report, render_json, render_text
from engineering_bootstrap.resources import init as project_init
from engineering_bootstrap.resources import profiles
from engineering_bootstrap.resources.branches import BranchResource, spec_from_config
from engineering_bootstrap.resources.labels import LabelResource, specs_from_config
from engineering_bootstrap.resources.repo_settings import (
    RepoSettingsResource,
    settings_from_config,
)
from engineering_bootstrap.resources.rulesets import RulesetResource, rulesets_from_config

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
DEFAULT_CONFIG = Path(".project/bootstrap.yml")
CONFIG_RESOURCE = "config"
# OWNER/NAME as GitHub allows them; also keeps the value from changing the API path.
REPO_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
OWNER_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
PROFILES_DIR = "profiles"
# The template checkout that contains this tool: tools/engineering-bootstrap/src/<package>/.
TEMPLATE_ROOT = Path(__file__).resolve().parents[4]


def _common_options() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="bootstrap.yml or the .project directory (default: %(default)s)",
    )
    mode = common.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        dest="apply",
        action="store_false",
        help="only report planned changes (default)",
    )
    mode.add_argument("--apply", dest="apply", action="store_true", help="write the changes")
    common.set_defaults(apply=False)
    common.add_argument(
        "--format", choices=("text", "json"), default="text", help="output format of the report"
    )
    common.add_argument("--report-file", type=Path, help="also write the JSON report to this file")
    common.add_argument("-v", "--verbose", action="store_true", help="log debug messages")
    return common


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser with all subcommands."""
    common = _common_options()
    parser = argparse.ArgumentParser(
        prog="project-bootstrap",
        description="Plan and apply the GitHub setup of a project created from the template.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    init = commands.add_parser(
        "init",
        parents=[common],
        help="turn a local clone of a repository created from the template into the project",
    )
    init.add_argument("--repo", required=True, metavar="OWNER/NAME")
    init.add_argument(
        "--path", type=Path, default=Path("."), help="root of the clone (default: %(default)s)"
    )
    init.add_argument(
        "--issue", type=int, metavar="N", help="issue of the initialization; required by --apply"
    )
    init.add_argument("--name", help="project name (default: the repository name)")
    init.add_argument("--description", help="description (default: the repository description)")
    init.add_argument("--code-owner", metavar="USER|ORG/TEAM", help="code owner without '@'")
    init.add_argument("--license", metavar="SPDX_ID", help="license id or 'none'")
    init.add_argument("--copyright-holder", metavar="NAME", help="copyright holder")
    init.add_argument(
        "--template-source",
        metavar="OWNER/NAME",
        help="template repository, if GitHub does not report it",
    )
    init.add_argument(
        "--profile",
        metavar="PROFILE",
        help="also apply this technology profile from profiles/ of the clone, e.g. python",
    )

    apply_profile = commands.add_parser(
        "apply-profile",
        parents=[common],
        help="apply a technology profile to the working tree of a project",
    )
    apply_profile.add_argument("--profile", required=True, metavar="PROFILE")
    apply_profile.add_argument(
        "--path", type=Path, default=Path("."), help="root of the project (default: %(default)s)"
    )
    apply_profile.add_argument(
        "--source",
        type=Path,
        help=f"directory of the profiles (default: {PROFILES_DIR}/ of the template with this tool)",
    )
    apply_profile.add_argument(
        "--force",
        action="store_true",
        help="overwrite files and blocks that differ from the profile instead of skipping them",
    )

    validate = commands.add_parser(
        "validate",
        parents=[common],
        help="validate the configuration and the repository rules of a checkout, offline",
        # Without this, the removed --repo would be read as --report-file and write a file.
        allow_abbrev=False,
    )
    validate.add_argument(
        "--path",
        type=Path,
        default=Path("."),
        help="root of a trusted checkout; its validator is run (default: %(default)s)",
    )

    sync = commands.add_parser(
        "sync-labels", parents=[common], help="make the repository labels match labels.yml"
    )
    sync.add_argument("--repo", required=True, metavar="OWNER/NAME")
    sync.add_argument(
        "--prune",
        action="store_true",
        help="delete labels that are not in labels.yml; requires --apply and confirmation",
    )
    sync.add_argument(
        "--yes", action="store_true", help="confirm --prune without asking, e.g. in CI"
    )

    configure = commands.add_parser(
        "configure-repo",
        parents=[common],
        help="create the development branch and apply the repository settings",
    )
    configure.add_argument("--repo", required=True, metavar="OWNER/NAME")

    rulesets = commands.add_parser(
        "apply-rulesets",
        parents=[common],
        help="protect the default and development branch and the release tags with rulesets",
    )
    rulesets.add_argument("--repo", required=True, metavar="OWNER/NAME")
    rulesets.add_argument(
        "--allow-unprotected",
        action="store_true",
        help="exit with 0 even if GitHub offers no rulesets for the repository",
    )

    audit = commands.add_parser(
        "audit",
        parents=[common],
        help="report how one or all repositories differ from their configuration (read-only)",
    )
    target = audit.add_mutually_exclusive_group(required=True)
    target.add_argument("--repo", metavar="OWNER/NAME")
    target.add_argument(
        "--owner",
        metavar="OWNER",
        help="all repositories of a user or organization that were created from the template",
    )
    audit.add_argument(
        "--include-all",
        action="store_true",
        help="with --owner, also cover archived, template and other repositories",
    )
    return parser


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )
    # Removes credential-like values even before a token is known.
    redacting = RedactingFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(redacting)


def validate_local(config_dir: Path) -> list[Change]:
    """Return one change per configuration file: ``noop`` if valid, else ``failed``."""
    _, problems = validate_config(config_dir)
    changes = []
    for name in CONFIG_NAMES:
        file_problems = problems[name]
        key = f"{name}.yml"
        if not file_problems:
            changes.append(Change(CONFIG_RESOURCE, key, Action.NOOP, "valid"))
            continue
        messages = [f"{problem.path}: {problem.message}" for problem in file_problems]
        changes.append(
            Change(
                CONFIG_RESOURCE,
                key,
                Action.FAILED,
                "; ".join(messages),
                details={"problems": messages},
            )
        )
    return changes


def _validate(args: argparse.Namespace) -> Report:
    """Check the configuration and the repository rules of a checkout without network access."""
    root = args.path.resolve()
    if args.config == DEFAULT_CONFIG:
        args.config = root / DEFAULT_CONFIG
    changes = validate_local(resolve_config_dir(args.config))
    changes.append(project_init.run_validation(root))
    return Report(
        command=args.command,
        mode="apply" if args.apply else "dry-run",
        target=root.as_posix(),
        changes=changes,
    )


def _confirm_prune(deletions: list[Change], args: argparse.Namespace) -> bool:
    """List the labels that prune deletes and ask for confirmation."""
    print(f"--prune deletes {len(deletions)} label(s) from {args.repo}:", file=sys.stderr)
    for change in deletions:
        print(f"  {change.key}: {change.reason}", file=sys.stderr)
    if args.yes:
        return True
    if args.format != "text" or not sys.stdin.isatty():
        print("confirm the deletion with --yes", file=sys.stderr)
        return False
    answer = input(f"Delete {len(deletions)} label(s)? [y/N] ")
    return answer.strip().lower() in {"y", "yes"}


def _prepare_remote(args: argparse.Namespace) -> tuple[ProjectConfig, str] | int:
    """Check ``--repo``, load the configuration and resolve the token, or return an exit code."""
    if not REPO_PATTERN.fullmatch(args.repo):
        print(f"invalid --repo {args.repo!r}; expected OWNER/NAME", file=sys.stderr)
        return EXIT_USAGE
    try:
        config = load_config(resolve_config_dir(args.config))
    except ConfigError as exc:
        for problem in exc.problems:
            print(f"invalid configuration: {problem}", file=sys.stderr)
        return EXIT_FAILED
    try:
        token = resolve_token()
    except AuthenticationError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_FAILED
    install_redaction(token)
    return config, token


def _sync_labels(args: argparse.Namespace, transport: httpx.BaseTransport | None) -> Report | int:
    if args.prune and not args.apply:
        print("--prune requires --apply", file=sys.stderr)
        return EXIT_USAGE
    prepared = _prepare_remote(args)
    if isinstance(prepared, int):
        return prepared
    config, token = prepared

    with GitHubClient(token, transport=transport) as client:
        resource = LabelResource(
            client, args.repo, specs_from_config(config.files["labels"]), prune=args.prune
        )
        engine = Engine([resource], allow_destructive=args.prune)
        if args.prune:
            deletions = [c for c in engine.run(apply=False) if c.action is Action.DELETE]
            if deletions and not _confirm_prune(deletions, args):
                print("prune not confirmed; nothing was changed", file=sys.stderr)
                return EXIT_USAGE
        changes = engine.run(apply=args.apply)
    return Report(
        command=args.command,
        mode="apply" if args.apply else "dry-run",
        target=args.repo,
        changes=changes,
    )


def _configure_repo(
    args: argparse.Namespace, transport: httpx.BaseTransport | None
) -> Report | int:
    prepared = _prepare_remote(args)
    if isinstance(prepared, int):
        return prepared
    config, token = prepared
    try:
        settings = settings_from_config(config.files)
    except ValueError as exc:
        print(f"invalid configuration: {exc}", file=sys.stderr)
        return EXIT_FAILED

    with GitHubClient(token, transport=transport) as client:
        resources = [
            BranchResource(
                client,
                args.repo,
                spec_from_config(config.files["project"]),
                create_development_branch=config.bootstrap["create_develop_branch"],
            ),
            RepoSettingsResource(client, args.repo, settings),
        ]
        changes = Engine(resources).run(apply=args.apply)
    return Report(
        command=args.command,
        mode="apply" if args.apply else "dry-run",
        target=args.repo,
        changes=changes,
    )


def _apply_rulesets(
    args: argparse.Namespace, transport: httpx.BaseTransport | None
) -> Report | int:
    prepared = _prepare_remote(args)
    if isinstance(prepared, int):
        return prepared
    config, token = prepared
    try:
        specs = rulesets_from_config(config.files)
    except ValueError as exc:
        print(f"invalid configuration: {exc}", file=sys.stderr)
        return EXIT_FAILED

    with GitHubClient(token, transport=transport) as client:
        resource = RulesetResource(
            client, args.repo, specs, allow_unprotected=args.allow_unprotected
        )
        changes = Engine([resource]).run(apply=args.apply)
    return Report(
        command=args.command,
        mode="apply" if args.apply else "dry-run",
        target=args.repo,
        changes=changes,
    )


def _audit_owner(
    args: argparse.Namespace, transport: httpx.BaseTransport | None
) -> OwnerReport | int:
    if not OWNER_PATTERN.fullmatch(args.owner):
        print(f"invalid --owner {args.owner!r}", file=sys.stderr)
        return EXIT_USAGE
    schema_dir = resolve_config_dir(args.config) / SCHEMA_DIR_NAME
    if not schema_dir.is_dir():
        print(
            f"no schemas in {schema_dir.as_posix()}; run in a checkout of the template or pass"
            " --config",
            file=sys.stderr,
        )
        return EXIT_FAILED
    try:
        token = resolve_token()
    except AuthenticationError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_FAILED
    install_redaction(token)
    with GitHubClient(token, transport=transport, read_only=True) as client:
        try:
            return run_owner_audit(client, args.owner, schema_dir, include_all=args.include_all)
        except GitHubError as exc:
            print(f"cannot list the repositories of {args.owner}: {exc}", file=sys.stderr)
            return EXIT_FAILED


def _audit(
    args: argparse.Namespace, transport: httpx.BaseTransport | None
) -> Report | OwnerReport | int:
    if args.apply:
        print("audit never writes; run the fix commands of its report", file=sys.stderr)
        return EXIT_USAGE
    if args.owner is not None:
        return _audit_owner(args, transport)
    if args.include_all:
        print("--include-all requires --owner", file=sys.stderr)
        return EXIT_USAGE
    prepared = _prepare_remote(args)
    if isinstance(prepared, int):
        return prepared
    config, token = prepared

    config_path = None if args.config == DEFAULT_CONFIG else args.config
    with GitHubClient(token, transport=transport, read_only=True) as client:
        try:
            changes = run_audit(client, args.repo, config, config_path)
        except ValueError as exc:
            print(f"invalid configuration: {exc}", file=sys.stderr)
            return EXIT_FAILED
        health = evaluate_health(client, args.repo, config, changes)
    if health.unchecked:
        # On stderr, because the JSON report does not tell these from indicators unknown by design.
        print(f"could not check: {', '.join(health.unchecked)}", file=sys.stderr)
    return Report(
        command=args.command,
        mode="dry-run",
        target=args.repo,
        changes=changes,
        health=health.to_dict(),
        unchecked=health.unchecked,
    )


def _load_profile(source: Path, profile_id: str) -> profiles.Profile | int:
    try:
        return profiles.load_profile(source, profile_id)
    except profiles.ProfileError as exc:
        print(f"invalid profile: {exc}", file=sys.stderr)
        return EXIT_FAILED


def _apply_profile(args: argparse.Namespace) -> Report | int:
    root = args.path.resolve()
    if args.config == DEFAULT_CONFIG:
        args.config = root / DEFAULT_CONFIG
    try:
        config = load_config(resolve_config_dir(args.config))
    except ConfigError as exc:
        for problem in exc.problems:
            print(f"invalid configuration: {problem}", file=sys.stderr)
        return EXIT_FAILED
    project = config.files["project"]["project"]
    if project["is_template"]:
        print(
            "apply-profile refused: project.yml marks this checkout as the template; apply "
            "profiles to a derived project, or with init --profile",
            file=sys.stderr,
        )
        return EXIT_FAILED
    profile = _load_profile(args.source or TEMPLATE_ROOT / PROFILES_DIR, args.profile)
    if isinstance(profile, int):
        return profile
    try:
        replacements = profiles.replacements_for(project["name"], project["description"])
    except ValueError as exc:
        print(f"apply-profile: {exc}", file=sys.stderr)
        return EXIT_USAGE
    resource = profiles.ProfileResource(root, profile, replacements, force=args.force)
    return Report(
        command=args.command,
        mode="apply" if args.apply else "dry-run",
        target=root.as_posix(),
        changes=Engine([resource]).run(apply=args.apply),
    )


def _init(args: argparse.Namespace, transport: httpx.BaseTransport | None) -> Report | int:
    if args.issue is not None and args.issue < 1:
        print("--issue must be a positive issue number", file=sys.stderr)
        return EXIT_USAGE
    if args.template_source is not None and not REPO_PATTERN.fullmatch(args.template_source):
        print(f"invalid --template-source {args.template_source!r}", file=sys.stderr)
        return EXIT_USAGE
    root = args.path.resolve()
    if args.config == DEFAULT_CONFIG:
        args.config = root / DEFAULT_CONFIG
    try:
        git = Git.in_directory(root)
    except GitError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_FAILED
    prepared = _prepare_remote(args)
    if isinstance(prepared, int):
        return prepared
    config, token = prepared
    profile: profiles.Profile | None = None
    if args.profile is not None:
        # Loaded now: init deletes profiles/ as a template-only path before the profile runs.
        loaded = _load_profile(root / PROFILES_DIR, args.profile)
        if isinstance(loaded, int):
            return loaded
        profile = loaded
    try:
        settings = project_init.settings_from_config(config.files)
    except (KeyError, TypeError) as exc:
        print(f"invalid configuration: {exc}", file=sys.stderr)
        return EXIT_FAILED
    options = project_init.InitOptions(
        name=args.name,
        description=args.description,
        code_owner=args.code_owner,
        license=args.license,
        copyright_holder=args.copyright_holder,
        template_source=args.template_source,
    )

    with GitHubClient(token, transport=transport) as client:
        try:
            repository = client.get_json(f"/repos/{args.repo}")
            project_init.check_target(git, args.repo, repository, config.files["project"])
            values = project_init.values_from_github(
                client,
                args.repo,
                repository,
                config.files["bootstrap"].get("init", {}),
                options,
                datetime.datetime.now(datetime.UTC).year,
            )
        except project_init.InitRefusedError as exc:
            print(f"init refused: {exc}", file=sys.stderr)
            return EXIT_FAILED
        except ValueError as exc:
            print(f"init: {exc}", file=sys.stderr)
            return EXIT_USAGE
        except GitHubError as exc:
            print(f"init failed, nothing was changed: {exc}", file=sys.stderr)
            return EXIT_FAILED

    try:
        replacements = profiles.replacements_for(values.name, values.description)
    except ValueError as exc:
        if profile is not None:
            print(f"init: {exc}; pass --name", file=sys.stderr)
            return EXIT_USAGE
        replacements = {}

    def resource() -> project_init.InitResource:
        return project_init.InitResource(root, values, settings, git.tracked_files)

    def profile_resources() -> list[profiles.ProfileResource]:
        if profile is None:
            return []
        return [profiles.ProfileResource(root, profile, replacements, depends_on=["init"])]

    changes = project_init.run_init(
        git,
        resource,
        apply=args.apply,
        issue=args.issue,
        development_branch=config.files["project"]["repository"]["development_branch"],
        validate=project_init.run_validation,
        extra_resources=profile_resources,
    )
    for change in changes:
        for step in change.details.get("next_steps", ()):
            print(f"next: {step}", file=sys.stderr)
    return Report(
        command=args.command,
        mode="apply" if args.apply else "dry-run",
        target=args.repo,
        changes=changes,
    )


def _emit(report: Report | OwnerReport, args: argparse.Namespace) -> int:
    if args.format == "json":
        sys.stdout.write(render_json(report))
    elif isinstance(report, OwnerReport):
        sys.stdout.write(render_owner_text(report))
    else:
        sys.stdout.write(render_text(report))
    if args.report_file is not None:
        try:
            args.report_file.write_text(render_json(report), encoding="utf-8")
        except OSError as exc:
            print(f"cannot write report file {args.report_file}: {exc.strerror}", file=sys.stderr)
            return EXIT_FAILED
    return EXIT_OK if report.passed else EXIT_FAILED


def main(argv: Sequence[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    """Run the CLI and return the exit code.

    Args:
        argv: Command line arguments; defaults to ``sys.argv[1:]``.
        transport: httpx transport for the GitHub client; tests pass a mock.
    """
    args = build_parser().parse_args(argv)
    _configure_logging(args.verbose)

    remote_commands = {
        "init": _init,
        "sync-labels": _sync_labels,
        "configure-repo": _configure_repo,
        "apply-rulesets": _apply_rulesets,
        "audit": _audit,
    }
    if args.command in remote_commands:
        result = remote_commands[args.command](args, transport)
        return result if isinstance(result, int) else _emit(result, args)
    if args.command == "apply-profile":
        result = _apply_profile(args)
        return result if isinstance(result, int) else _emit(result, args)

    return _emit(_validate(args), args)


if __name__ == "__main__":
    sys.exit(main())
