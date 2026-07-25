"""Regression tests for the repository-wide Markdown number gate."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_check_numbers() -> ModuleType:
    """Load ``scripts/check_numbers.py`` as an importable module."""
    path = REPO_ROOT / "scripts" / "check_numbers.py"
    spec = importlib.util.spec_from_file_location("check_numbers", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_numeric_tokens_cover_grouped_decimals_percentages_and_money(tmp_path):
    check_numbers = load_check_numbers()
    document = tmp_path / "published.md"
    document.write_text(
        "rows 12,345; latency 4.2 ms; rate 7.5%; money $1,234.56; RSS 0.13 GB\n",
        encoding="utf-8",
    )

    offenders, _used_literals = check_numbers.check_document(
        document,
        allowed=set(),
        allowed_literals={},
    )

    assert [token for _line, token in offenders] == [
        "12,345",
        "4.2",
        "7.5%",
        "1,234.56",
        "0.13",
    ]


def test_markdown_inventory_is_every_tracked_markdown_document():
    check_numbers = load_check_numbers()
    if (REPO_ROOT / ".git").exists():
        git_executable = shutil.which("git")
        assert git_executable is not None
        expected = subprocess.run(
            [git_executable, "ls-files", "*.md"],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
    else:
        expected = list(check_numbers.PUBLISHED_MARKDOWN_PATHS)

    assert check_numbers.markdown_documents() == expected
    assert all((REPO_ROOT / path).is_file() for path in expected)
    assert "CHANGELOG.md" in expected
    assert "data/README.md" in expected
    assert "docs/PROGRESS.md" in expected


def test_allowed_literal_registry_rejects_empty_justification():
    check_numbers = load_check_numbers()

    errors = check_numbers.allowed_literal_errors(
        {"4.2": "   "},
        used_literals={"4.2"},
    )

    assert errors == ["ALLOWED_LITERALS['4.2'] has no justification"]


def test_allowed_literal_registry_rejects_unused_entries():
    check_numbers = load_check_numbers()

    errors = check_numbers.allowed_literal_errors(
        {"4.2": "a documented non-measurement"},
        used_literals=set(),
    )

    assert errors == ["ALLOWED_LITERALS['4.2'] is unused"]
