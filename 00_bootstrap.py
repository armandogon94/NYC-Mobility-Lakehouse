#!/usr/bin/env python
"""Stage 00 — bootstrap: create the lake, the schemas, and the zone dimension.

Idempotent by construction: the schemas use ``CREATE ... IF NOT EXISTS`` and the
zone fetch is guarded by a sha256 comparison, so a second run performs no network
I/O and no writes.

Output
------
``data/lake/nyc.duckdb``
    Catalogue with schemas ``meta``, ``bronze``, ``silver``, ``gold`` and the
    tables ``meta._ingest_manifest``, ``meta._run_log``,
    ``gold.fct_data_quality``, ``gold.quarantine_trip``.
``dbt/seeds/taxi_zones.csv``
    265 zones, 12,331 bytes, sha256-asserted.

Usage
-----
::

    uv run python 00_bootstrap.py --scope smoke
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ingestion.zones import fetch_zone_lookup
from lakehouse.cli import add_common_args, build_context
from lakehouse.session import session

REPO_ROOT = Path(__file__).resolve().parent
DDL_DIR = REPO_ROOT / "sql" / "ddl"
SEED_PATH = REPO_ROOT / "dbt" / "seeds" / "taxi_zones.csv"


def apply_ddl(db_path: Path, memory_limit: str) -> list[str]:
    """Execute every file in ``sql/ddl/`` in lexicographic order.

    Parameters
    ----------
    db_path
        DuckDB catalogue path.
    memory_limit
        DuckDB memory limit for the session.

    Returns
    -------
    list of str
        Names of the DDL files applied.
    """
    applied: list[str] = []
    with session(db_path, profile="local", memory_limit=memory_limit, threads=2) as con:
        for path in sorted(DDL_DIR.glob("*.sql")):
            con.execute(path.read_text(encoding="utf-8"))
            applied.append(path.name)
    return applied


def main(args: argparse.Namespace) -> int:
    """Run the bootstrap stage.

    Parameters
    ----------
    args
        Parsed CLI arguments.

    Returns
    -------
    int
        Process exit code.
    """
    ctx = build_context(args)
    ctx.lake_root.mkdir(parents=True, exist_ok=True)

    if ctx.dry_run:
        print(
            f"[dry-run] would apply {len(list(DDL_DIR.glob('*.sql')))} DDL files "
            f"to {ctx.settings.db_path}"
        )
        print(f"[dry-run] would ensure {SEED_PATH} matches the pinned sha256")
        return 0

    applied = apply_ddl(ctx.settings.db_path, ctx.settings.duckdb_memory_limit)
    print(f"schemas + meta tables ready ({', '.join(applied)}) in {ctx.settings.db_path}")

    if ctx.scope.source == "sample" and SEED_PATH.exists():
        print(f"zone dimension present at {SEED_PATH.relative_to(REPO_ROOT)} (offline scope)")
    else:
        fetch_zone_lookup(ctx.sources, SEED_PATH)
        print(f"zone dimension ready at {SEED_PATH.relative_to(REPO_ROOT)} (sha256 asserted)")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    raise SystemExit(main(parser.parse_args()))
