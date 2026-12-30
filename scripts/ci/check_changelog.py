"""Check the headings of CHANGELOG.md against Keep a Changelog.

The file needs one ``## [Unreleased]`` section, above or below all releases. Every other second-level
heading must be a release such as ``## [1.2.3] - 2026-01-31``, optionally followed by ``[YANKED]``, or
the form that release-please writes: ``## [1.2.3](url) (2026-01-31)`` or ``## 1.2.3 (2026-01-31)``.
Fenced code blocks are ignored.

Usage: python -I scripts/ci/check_changelog.py [path]   (default: CHANGELOG.md)
Exit codes: 0 valid, 1 invalid or unreadable file.
"""

from __future__ import annotations

import datetime
import re
import sys
from pathlib import Path

UNRELEASED = "## [Unreleased]"
# Semantic Versioning 2.0.0: no leading zeros in numbers, optional pre-release and build metadata.
NUMBER = r"(?:0|[1-9]\d*)"
PRERELEASE_PART = rf"(?:{NUMBER}|\d*[A-Za-z-][0-9A-Za-z-]*)"
VERSION = (
    rf"{NUMBER}\.{NUMBER}\.{NUMBER}"
    rf"(?:-{PRERELEASE_PART}(?:\.{PRERELEASE_PART})*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
DATE = r"(?P<date>\d{4}-\d{2}-\d{2})"
RELEASES = (
    re.compile(rf"^## \[(?P<version>{VERSION})\] - {DATE}( \[YANKED\])?$"),
    re.compile(rf"^## \[(?P<version>{VERSION})\]\([^)\s]+\) \({DATE}\)$"),
    re.compile(rf"^## (?P<version>{VERSION}) \({DATE}\)$"),
)
# Any line that Markdown reads as a second-level heading.
HEADING = re.compile(r"^ {0,3}##(?!#)(\s|$)")
# A backtick fence cannot have a backtick after it; such a line is inline code.
FENCE = re.compile(r"^ {0,3}(?P<marker>`{3,}(?=[^`]*$)|~{3,})(?P<info>.*)$")


def check_text(text: str) -> list[str]:
    """Check the content of a changelog.

    Args:
        text: Content of the file.

    Returns:
        All problems found, one message per problem; empty if the changelog is valid.
    """
    errors: list[str] = []
    versions: set[str] = set()
    unreleased = 0
    above_unreleased = 0
    fence = ""
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        marker = FENCE.match(line)
        if fence:
            # Closed by at least as many of the same character and nothing else.
            if marker and marker["marker"].startswith(fence) and not marker["info"]:
                fence = ""
            continue
        if marker:
            fence = marker["marker"]
            continue
        if not HEADING.match(line):
            continue
        if line == UNRELEASED:
            unreleased += 1
            above_unreleased = len(versions)
            continue
        release = next((m for pattern in RELEASES if (m := pattern.match(line))), None)
        if not release:
            errors.append(f"line {number}: malformed heading {line!r}")
            continue
        version, date = release["version"], release["date"]
        if version in versions:
            errors.append(f"line {number}: version {version} is listed twice")
        versions.add(version)
        try:
            datetime.date.fromisoformat(date)
        except ValueError:
            errors.append(f"line {number}: {date} is not a date")
    if fence:
        errors.append("a fenced code block is not closed")
    if unreleased != 1:
        errors.append(f"expected one '{UNRELEASED}' section, found {unreleased}")
    elif 0 < above_unreleased < len(versions):
        errors.append(f"'{UNRELEASED}' must not be between two releases")
    return errors


def main(argv: list[str]) -> int:
    """Check the changelog named in ``argv[1]`` and print the result.

    Args:
        argv: Command line; ``argv[1]`` is the optional path to the changelog.

    Returns:
        Process exit code: 0 if the file is valid, 1 otherwise.
    """
    path = Path(argv[1]) if len(argv) > 1 else Path("CHANGELOG.md")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"error: {path}: cannot read: {exc}", file=sys.stderr)
        return 1

    errors = check_text(text)
    for message in errors:
        print(f"error: {path}: {message}", file=sys.stderr)
    if errors:
        print(f"{len(errors)} error(s) in {path}", file=sys.stderr)
        return 1

    print(f"{path}: changelog OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
