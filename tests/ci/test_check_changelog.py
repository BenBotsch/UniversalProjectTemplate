"""Tests for scripts/ci/check_changelog.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location(
    "check_changelog", ROOT / "scripts" / "ci" / "check_changelog.py"
)
check_changelog = importlib.util.module_from_spec(_spec)
sys.modules["check_changelog"] = check_changelog
_spec.loader.exec_module(check_changelog)

VALID = """# Changelog

## [Unreleased]

```text
## not a heading
```

## [0.2.0] - 2026-02-01

### Added

## [0.1.0-rc.1+build.5] - 2026-01-01 [YANKED]

````text
```
## not a heading either
````

```inline``` code opens no block.
"""


def test_valid_changelog_passes() -> None:
    assert check_changelog.check_text(VALID) == []


def test_shipped_changelog_passes() -> None:
    assert check_changelog.main(["check_changelog.py", str(ROOT / "CHANGELOG.md")]) == 0


def test_missing_unreleased_section_fails() -> None:
    errors = check_changelog.check_text("# Changelog\n\n## [0.1.0] - 2026-01-01\n")

    assert errors == ["expected one '## [Unreleased]' section, found 0"]


@pytest.mark.parametrize(
    ("heading", "message"),
    [
        ("## 0.3.0 - 2026-03-01", "malformed heading"),
        ("## [v0.3.0] - 2026-03-01", "malformed heading"),
        ("## [0.3] - 2026-03-01", "malformed heading"),
        ("## [0.3.0]", "malformed heading"),
        ("## 0.3.0 2026-03-01", "malformed heading"),
        ("## 0.3.0 (2026-02-30)", "is not a date"),
        (" ## 0.3.0", "malformed heading"),
        ("##\t0.3.0", "malformed heading"),
        ("## [0.3.0-01] - 2026-03-01", "malformed heading"),
        ("## [0.3.0-..] - 2026-03-01", "malformed heading"),
        ("## [0.3.0] - 2026-02-30", "is not a date"),
        ("## [0.2.0] - 2026-03-01", "listed twice"),
    ],
)
def test_bad_version_heading_fails(heading: str, message: str) -> None:
    errors = check_changelog.check_text(f"{VALID}\n{heading}\n")

    assert len(errors) == 1
    assert message in errors[0]


def test_release_please_headings_above_unreleased_pass() -> None:
    text = (
        "## [0.3.0](https://example.invalid/compare/v0.2.0...v0.3.0) (2026-03-01)\n"
        "## 0.2.0 (2026-02-01)\n## [0.1.0] - 2026-01-01\n## [Unreleased]\n"
    )

    assert check_changelog.check_text(text) == []


def test_version_in_both_heading_forms_fails() -> None:
    errors = check_changelog.check_text(f"{VALID}\n## 0.2.0 (2026-03-01)\n")

    assert len(errors) == 1
    assert "listed twice" in errors[0]


def test_unreleased_between_two_releases_fails() -> None:
    errors = check_changelog.check_text(
        "## [0.2.0] - 2026-02-01\n## [Unreleased]\n## [0.1.0] - 2026-01-01\n"
    )

    assert errors == ["'## [Unreleased]' must not be between two releases"]


def test_unclosed_code_block_fails() -> None:
    errors = check_changelog.check_text(f"{VALID}\n```\n## 0.3.0\n")

    assert errors == ["a fenced code block is not closed"]


def test_unreadable_file_fails(tmp_path: Path) -> None:
    assert check_changelog.main(["check_changelog.py", str(tmp_path / "missing.md")]) == 1
