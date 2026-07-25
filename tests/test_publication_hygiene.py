"""Publication blockers that are cheap enough to prevent mechanically."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_script(name: str) -> ModuleType:
    """Load one repository-root or ``scripts/`` Python file as a module."""
    path = REPO_ROOT / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_lake_size_records_a_repository_relative_path():
    lake_size = load_script("scripts/lake_size.py")
    lake = REPO_ROOT / "data" / "lake"

    assert lake_size.repository_relative_path(lake) == Path("data/lake")


def test_table1_labels_catalogue_bytes_as_an_upper_bound():
    report = load_script("06_report.py")
    rendered = report.table1(
        scale=None,
        lake={"layers": {"catalogue": {"bytes": 1024}}},
        silver=None,
        marts={
            "wall_seconds": 1.0,
            "mart_rows": {"fct_trip": 1},
            "peak_rss_gb": 0.1,
        },
        dq=None,
    )

    assert "gold (DuckDB catalog file)" in rendered


def test_data_notice_reproduces_the_committed_sample_manifest():
    manifest = json.loads((REPO_ROOT / "data/sample/MANIFEST.json").read_text(encoding="utf-8"))
    notice = (REPO_ROOT / "DATA_NOTICE.md").read_text(encoding="utf-8")

    assert manifest["run_meta"]["generated_at"][:10] in notice
    for file_record in manifest["files"]:
        for field in ("source_partition", "source_url", "sha256"):
            assert str(file_record[field]) in notice
        assert f"{file_record['rows']:,}" in notice
        assert f"{file_record['bytes']:,}" in notice


def test_unverifiable_publication_claims_do_not_return():
    checked = "\n".join(
        (REPO_ROOT / path).read_text(encoding="utf-8")
        for path in (
            "06_report.py",
            "CHANGELOG.md",
            "dbt/models/marts/fct_trip.sql",
        )
    )

    assert "residual distribution is identical pre- and post-conform" not in checked
    assert "over 15 minutes" not in checked
    assert ">15 minutes" not in checked
    assert "16.6 s" not in checked
