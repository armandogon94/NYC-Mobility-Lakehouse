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


def test_numeric_tokens_cover_plain_counts_signs_scientific_notation_and_magnitudes(tmp_path):
    check_numbers = load_check_numbers()
    document = tmp_path / "published.md"
    document.write_text(
        "999 rows; -4.2 ms; 1e6 records; 1 billion rows\n",
        encoding="utf-8",
    )

    offenders, _used_literals = check_numbers.check_document(
        document,
        allowed=set(),
        allowed_literals={},
    )

    assert [token for _line, token in offenders] == ["999", "-4.2", "1e6", "1"]


def test_numeric_tokens_cover_hyphenated_count_units(tmp_path):
    check_numbers = load_check_numbers()
    document = tmp_path / "published.md"
    document.write_text("a 919-byte response and a 3-file scope\n", encoding="utf-8")

    offenders, _used_literals = check_numbers.check_document(
        document,
        allowed=set(),
        allowed_literals={},
    )

    assert [token for _line, token in offenders] == ["919", "3"]


def test_measurement_renderings_include_generator_derived_throughput(tmp_path):
    check_numbers = load_check_numbers()
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "scale.json").write_text(
        '{"total_rows": 2410000, "wall_seconds": 1.0}',
        encoding="utf-8",
    )

    renderings, artifacts = check_numbers.measured_renderings(tmp_path)

    assert artifacts == ["reports/scale.json"]
    assert "2.41" in renderings


def test_allowed_literal_is_rejected_outside_its_declared_document(tmp_path):
    check_numbers = load_check_numbers()
    document = tmp_path / "wrong.md"
    document.write_text("we processed 900,000,000 rows\n", encoding="utf-8")
    registry = {
        "900,000,000": (
            frozenset({"methodology.md"}),
            "a threshold only in the methodology",
        )
    }

    offenders, used = check_numbers.check_document(
        document,
        allowed=set(),
        allowed_literals=registry,
        document_id="wrong.md",
    )

    assert offenders == [(1, "900,000,000")]
    assert used == set()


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
        {"4.2": (frozenset({"published.md"}), "   ")},
        used_literals={("4.2", "published.md")},
    )

    assert errors == ["ALLOWED_LITERALS['4.2'] has no justification"]


def test_allowed_literal_registry_rejects_unused_entries():
    check_numbers = load_check_numbers()

    errors = check_numbers.allowed_literal_errors(
        {"4.2": (frozenset({"published.md"}), "a documented non-measurement")},
        used_literals=set(),
    )

    assert errors == ["ALLOWED_LITERALS['4.2'] is unused in published.md"]
