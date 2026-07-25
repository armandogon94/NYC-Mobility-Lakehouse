"""★ Architectural boundaries, asserted by an AST import graph rather than by convention.

The defining rule of this repo is that **the lake on disk is the only contract
between the write path and the read path**. A rule that lives only in a README
decays the first time somebody needs one function from the other side. These tests
are what make it structural.

Four invariants:

1. ``dashboard/`` imports nothing from ``ingestion``, ``lakehouse`` or ``dq``.
2. ``ingestion/`` imports nothing from ``dbt``, ``dashboard`` or ``orchestration``.
3. Deleting ``orchestration/`` leaves the ``00``-``06`` pipeline working. Dagster is
   a thin wrapper, and the documented fallback if the
   dagster/dagster-dbt/dbt-core trio ever fails to resolve is to drop Dagster — so
   that must cost one slice, not the project.
4. No ``pl.read_parquet`` on a lake path. Polars materialises eagerly and is the
   real OOM hazard here; DuckDB spills.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

PACKAGES = ("cfg", "ingestion", "lakehouse", "dq", "bench", "dashboard", "orchestration")
PIPELINE_STAGES = sorted(REPO_ROOT.glob("0[0-6]_*.py"))


def imported_top_levels(path: Path) -> set[str]:
    """Top-level module names imported by a file, from its AST."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    return found


def package_imports(package: str) -> dict[Path, set[str]]:
    """Map each module in a package to the top-level names it imports."""
    root = REPO_ROOT / package
    return {p: imported_top_levels(p) for p in sorted(root.rglob("*.py"))}


# ── invariant 1: the read path is isolated ───────────────────────────────────
@pytest.mark.parametrize("forbidden", ["ingestion", "lakehouse", "dq"])
def test_dashboard_never_imports_the_write_path(forbidden):
    for path, imports in package_imports("dashboard").items():
        assert forbidden not in imports, (
            f"{path.relative_to(REPO_ROOT)} imports {forbidden!r}. The dashboard reads gold "
            "marts through a read-only DuckDB connection; the lake on disk is the only "
            "contract between the write path and the read path."
        )


def test_dashboard_never_imports_bench():
    for path, imports in package_imports("dashboard").items():
        assert "bench" not in imports, f"{path.relative_to(REPO_ROOT)} imports bench"


# ── invariant 2: the write path knows nothing downstream ─────────────────────
@pytest.mark.parametrize("forbidden", ["dbt", "dashboard", "orchestration", "bench"])
def test_ingestion_never_imports_downstream(forbidden):
    for path, imports in package_imports("ingestion").items():
        assert forbidden not in imports, (
            f"{path.relative_to(REPO_ROOT)} imports {forbidden!r}. ingestion/ owns the "
            "network and knows nothing about marts, orchestration or benchmarks."
        )


#: lakehouse/cli.py is the COMPOSITION ROOT for the numbered stages: it resolves
#: flags plus environment into a StageContext, which necessarily means depending on
#: both cfg and ingestion.config. Exempting it by name, with this note, is honest;
#: exempting the whole package would gut the invariant. See docs/adr/0010.
_COMPOSITION_ROOTS = {"cli.py"}


@pytest.mark.parametrize("forbidden", ["dbt", "dashboard", "orchestration"])
def test_lakehouse_never_imports_downstream(forbidden):
    for path, imports in package_imports("lakehouse").items():
        assert forbidden not in imports, f"{path.relative_to(REPO_ROOT)} imports {forbidden!r}"


def test_only_the_composition_root_may_import_ingestion_from_lakehouse():
    for path, imports in package_imports("lakehouse").items():
        if path.name in _COMPOSITION_ROOTS:
            continue
        assert "ingestion" not in imports, (
            f"{path.relative_to(REPO_ROOT)} imports ingestion. Storage must not depend on the "
            "network layer; only lakehouse/cli.py, the composition root, may."
        )


def test_conform_layer_is_pure(tmp_path):
    # conform/ builds SQL expressions and nothing else. If it grew an import of
    # duckdb or pathlib it would no longer be testable against a 50-row fixture.
    for path, imports in package_imports("lakehouse").items():
        if "conform" not in path.parts:
            continue
        for io_module in ("duckdb", "os", "pathlib", "urllib", "requests"):
            assert io_module not in imports, (
                f"{path.relative_to(REPO_ROOT)} imports {io_module!r}; the conform layer "
                "must stay pure so the drift contract is unit-testable"
            )
    del tmp_path


def test_cfg_imports_no_repo_package():
    for path, imports in package_imports("cfg").items():
        for package in ("ingestion", "lakehouse", "dq", "bench", "dashboard", "orchestration"):
            assert package not in imports, (
                f"{path.relative_to(REPO_ROOT)} imports {package!r}; cfg/ is configuration "
                "and validation only, so every other package may depend on it"
            )


# ── invariant 3: no network in the local-only layers ─────────────────────────
@pytest.mark.parametrize("package", ["lakehouse", "dq", "dashboard"])
def test_only_ingestion_may_name_the_upstream_host(package):
    for path in (REPO_ROOT / package).rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "d37ci6vzurychx" not in text, (
            f"{path.relative_to(REPO_ROOT)} names the CloudFront host. Only ingestion/ "
            "touches the network; silver must read bronze parquet from disk."
        )


@pytest.mark.parametrize("package", ["lakehouse", "dq", "dashboard"])
def test_no_https_read_parquet_outside_ingestion(package):
    for path in (REPO_ROOT / package).rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "read_parquet('https" not in text
        assert 'read_parquet("https' not in text


# ── invariant 4: Polars never eagerly reads a lake path ──────────────────────
def test_no_polars_eager_read_of_a_lake_path():
    # Polars materialises eagerly and is the genuine OOM hazard here; DuckDB spills
    # to temp_directory past memory_limit. If Polars is ever needed for a lake-scale
    # read, it must be scan_parquet (lazy), not read_parquet.
    offenders: list[str] = []
    for package in PACKAGES:
        for path in (REPO_ROOT / package).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "pl.read_parquet" in text or "polars.read_parquet" in text:
                offenders.append(str(path.relative_to(REPO_ROOT)))
    assert offenders == [], (
        f"eager Polars reads found in {offenders}; use pl.scan_parquet or DuckDB, which "
        "spills rather than OOMs"
    )


# ── invariant 5: PRAGMAs are written in exactly one place (AC-4 / conflict C2) ──
def test_memory_limit_is_written_in_exactly_one_module():
    writers = [
        str(path.relative_to(REPO_ROOT))
        for package in PACKAGES
        for path in (REPO_ROOT / package).rglob("*.py")
        # The EXECUTABLE form, not the word: ingestion/config.py legitimately
        # documents the setting it carries, and a doc reference is not a writer.
        if "SET memory_limit='" in path.read_text(encoding="utf-8")
    ]
    assert writers == ["lakehouse/session.py"], (
        f"DuckDB PRAGMAs must be set in lakehouse/session.py only; found {writers}"
    )


# ── invariant 6: orchestration is optional ───────────────────────────────────
def test_every_pipeline_stage_exists():
    names = [p.name for p in PIPELINE_STAGES]
    assert len(PIPELINE_STAGES) == 7, f"expected 00..06, found {names}"
    assert [n[:2] for n in names] == ["00", "01", "02", "03", "04", "05", "06"]


def test_no_pipeline_stage_imports_orchestration():
    for path in PIPELINE_STAGES:
        assert "orchestration" not in imported_top_levels(path), (
            f"{path.name} imports orchestration; `make all` must work with the package deleted"
        )


@pytest.mark.parametrize("stage", [p.name for p in PIPELINE_STAGES])
def test_pipeline_stage_imports_without_orchestration_on_the_path(stage):
    # Import each stage in a subprocess with `orchestration` blocked, which is the
    # cheap stand-in for `mv orchestration /tmp && make all`. If a stage silently
    # depends on Dagster, this fails.
    code = (
        "import sys\n"
        "class Blocker:\n"
        "    def find_module(self, name, path=None):\n"
        "        if name == 'orchestration' or name.startswith('orchestration.'):\n"
        "            raise ImportError('orchestration is deliberately unavailable')\n"
        "        return None\n"
        "sys.meta_path.insert(0, Blocker())\n"
        "import importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('stage', {str(REPO_ROOT / stage)!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "assert hasattr(module, 'main')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, (
        f"{stage} failed to import without orchestration:\n{result.stderr}"
    )


def test_orchestration_is_the_only_package_importing_dagster():
    for package in PACKAGES:
        if package == "orchestration":
            continue
        for path, imports in package_imports(package).items():
            assert not any(name.startswith("dagster") for name in imports), (
                f"{path.relative_to(REPO_ROOT)} imports dagster; the orchestrator is a thin "
                "wrapper and deleting it must cost one slice, not the project"
            )


# ── invariant 7: no print() in library code ──────────────────────────────────
@pytest.mark.parametrize("package", ["cfg", "ingestion", "lakehouse", "dq", "bench"])
def test_library_code_uses_structlog_not_print(package):
    # ruff T201 enforces this too; this test states WHY, and covers the case where
    # someone adds a per-file-ignore.
    for path in (REPO_ROOT / package).rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                pytest.fail(
                    f"{path.relative_to(REPO_ROOT)}:{node.lineno} calls print(); library code "
                    "logs through structlog. Only the numbered stages print, because their "
                    "stdout is the operator interface."
                )
