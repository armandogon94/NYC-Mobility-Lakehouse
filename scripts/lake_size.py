#!/usr/bin/env python
"""Report the per-layer on-disk footprint of the lake.

Writes ``reports/lake_size.json`` so Table 1's ``On-disk (GB)`` column is
rendered from a measurement rather than typed. Nothing here estimates: every
number is a ``stat()`` sum.

Usage
-----
::

    make lake-size
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lakehouse.cli import add_common_args, build_context
from lakehouse.layout import partition_file, scope_layer_bytes
from lakehouse.runmeta import run_meta, write_json

REPO_ROOT = Path(__file__).resolve().parent.parent
LAYERS = ("bronze", "silver", "gold")
GB = 1024**3


def repository_relative_path(path: Path) -> Path:
    """Return ``path`` relative to the repository root.

    The report is committed, so recording a developer-specific absolute path would
    leak local machine state into a public artifact.
    """
    return path.resolve().relative_to(REPO_ROOT)


def catalogue_relation_rows(db_path: Path) -> list[dict[str, object]]:
    """Read exact per-table row counts from an existing DuckDB catalogue.

    ``count(*)`` is metadata-backed for these DuckDB tables and does not create a
    per-relation byte estimate. The rows support interpretation of the catalogue
    file size without pretending DuckDB exposes a byte breakdown by relation.
    """
    if not db_path.exists():
        return []

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        relations = con.execute(
            """
            SELECT schema_name, table_name
            FROM duckdb_tables()
            ORDER BY schema_name, table_name
            """
        ).fetchall()
        return [
            {
                "schema": str(schema),
                "relation": str(relation),
                "rows": int(
                    con.execute(
                        "SELECT count(*) FROM query_table(?)",
                        [f"{schema}.{relation}"],
                    ).fetchone()[0]
                ),
            }
            for schema, relation in relations
        ]
    finally:
        con.close()


def main(args: argparse.Namespace) -> int:
    """Measure and print the lake footprint.

    Returns
    -------
    int
        Always 0.
    """
    ctx = build_context(args)
    settings = ctx.settings
    root = ctx.lake_root
    payload: dict[str, object] = {
        "run_meta": run_meta(
            ctx.scope.name,
            "lake_size",
            services=list(ctx.scope.services),
            months=list(ctx.scope.months),
        ),
        "lake_path": str(repository_relative_path(root)),
    }
    layers: dict[str, dict[str, object]] = {}

    print(f"{'layer':<10} {'partitions':>11} {'bytes':>16} {'GB':>9}")
    total = 0
    for layer in LAYERS:
        size = scope_layer_bytes(root, layer, ctx.scope)  # type: ignore[arg-type]
        parts = [
            key
            for key in ctx.scope.partitions()
            if partition_file(root, layer, *key).is_file()  # type: ignore[arg-type]
        ]
        total += size
        layers[layer] = {"bytes": size, "gb": round(size / GB, 4), "partitions": len(parts)}
        print(f"{layer:<10} {len(parts):>11} {size:>16,} {size / GB:>9.3f}")

    catalogue = settings.db_path.stat().st_size if settings.db_path.exists() else 0
    layers["catalogue"] = {"bytes": catalogue, "gb": round(catalogue / GB, 4), "partitions": 0}
    print(f"{'nyc.duckdb':<10} {'-':>11} {catalogue:>16,} {catalogue / GB:>9.3f}")
    total += catalogue
    print(f"{'TOTAL':<10} {'':>11} {total:>16,} {total / GB:>9.3f}")

    payload["layers"] = layers
    payload["catalogue_relations"] = catalogue_relation_rows(settings.db_path)
    payload["total_bytes"] = total
    payload["total_gb"] = round(total / GB, 4)
    write_json(settings.reports_dir / "lake_size.json", payload)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    raise SystemExit(main(parser.parse_args()))
