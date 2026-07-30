"""Hive path algebra for the lake. Pathlib only, never string concatenation.

The layout is the *contract* between the write path and the read path. Nothing
else crosses that boundary: ``ingestion/`` writes these paths, ``dbt/`` and
``dashboard/`` read them, and neither imports the other. Because the contract is
a path shape rather than an API, it has to be computed in exactly one place.

Layout::

    data/lake/<layer>/service=<service>/year=<YYYY>/month=<MM>/part-0.parquet

``month`` is zero-padded in both the URL and the partition key so that a
lexicographic directory listing is also chronological.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from cfg.schema import ScopeConfig

Layer = Literal["bronze", "silver", "gold"]

PART_FILENAME = "part-0.parquet"
TMP_SUFFIX = ".tmp"


def layer_dir(lake_root: Path, layer: Layer) -> Path:
    """Directory for one medallion layer.

    Parameters
    ----------
    lake_root
        Lake root, e.g. ``data/lake``.
    layer
        ``bronze``, ``silver`` or ``gold``.

    Returns
    -------
    pathlib.Path
        ``<lake_root>/<layer>``.
    """
    return lake_root / layer


def partition_dir(lake_root: Path, layer: Layer, service: str, year: int, month: int) -> Path:
    """Directory for one hive partition.

    Parameters
    ----------
    lake_root
        Lake root.
    layer
        Medallion layer.
    service
        Service name; becomes the ``service=`` key.
    year
        Four-digit year.
    month
        Month 1–12; rendered zero-padded.

    Returns
    -------
    pathlib.Path
        ``<lake_root>/<layer>/service=<s>/year=<Y>/month=<MM>``.

    Raises
    ------
    ValueError
        If ``month`` is outside 1–12 or ``service`` contains a path separator.
    """
    if not 1 <= month <= 12:
        raise ValueError(f"month must be 1..12, got {month}")
    if "/" in service or "=" in service:
        raise ValueError(f"service must not contain '/' or '=': {service!r}")
    return (
        layer_dir(lake_root, layer) / f"service={service}" / f"year={year}" / f"month={month:02d}"
    )


def partition_file(lake_root: Path, layer: Layer, service: str, year: int, month: int) -> Path:
    """Return the final Parquet file path for one hive partition.

    Parameters
    ----------
    lake_root
        Lake root.
    layer
        Medallion layer.
    service, year, month
        Partition keys.

    Returns
    -------
    pathlib.Path
        The published file path.
    """
    return partition_dir(lake_root, layer, service, year, month) / PART_FILENAME


def partition_tmp_file(lake_root: Path, layer: Layer, service: str, year: int, month: int) -> Path:
    """Staging path a writer uses before publishing atomically.

    A writer always writes here and then calls :func:`os.replace`, so no reader
    ever observes a torn Parquet file. ``*.tmp`` is gitignored, and the landing
    verification asserts zero ``.tmp`` files survive a run.

    Parameters
    ----------
    lake_root
        Lake root.
    layer
        Medallion layer.
    service, year, month
        Partition keys.

    Returns
    -------
    pathlib.Path
        ``<final path>.tmp``.
    """
    final = partition_file(lake_root, layer, service, year, month)
    return final.with_name(final.name + TMP_SUFFIX)


def layer_glob(lake_root: Path, layer: Layer) -> str:
    """Local glob matching every partition file in a layer.

    Local globs are fine; the gotcha-G2 prohibition is specific to HTTPS,
    where CloudFront exposes no LIST operation. On a local filesystem DuckDB
    expands the pattern itself and reads the hive keys as columns.

    Parameters
    ----------
    lake_root
        Lake root.
    layer
        Medallion layer.

    Returns
    -------
    str
        A ``**`` glob suitable for ``read_parquet(..., hive_partitioning=true)``.
    """
    return str(layer_dir(lake_root, layer) / "**" / "*.parquet")


def missing_scope_partitions(
    lake_root: Path, layer: Layer, scope: ScopeConfig
) -> list[tuple[str, int, int]]:
    """Return configured partitions whose published file is absent."""
    return [
        key for key in scope.partitions() if not partition_file(lake_root, layer, *key).is_file()
    ]


def scope_layer_bytes(lake_root: Path, layer: Layer, scope: ScopeConfig) -> int:
    """Return all bytes inside the effective scope's partition directories.

    Silver source-digest sidecars are part of the layer footprint. Counting only
    ``part-0.parquet`` would understate storage whenever those integrity records
    exist.
    """
    return sum(
        path.stat().st_size
        for key in scope.partitions()
        for path in partition_dir(lake_root, layer, *key).glob("*")
        if path.is_file()
    )


def existing_partitions(lake_root: Path, layer: Layer) -> list[tuple[str, int, int]]:
    """Enumerate partitions that physically exist on disk.

    The manifest, not the filesystem, is the source of truth for *state*; this
    function exists to cross-check the two and to report lake size.

    Parameters
    ----------
    lake_root
        Lake root.
    layer
        Medallion layer.

    Returns
    -------
    list of (str, int, int)
        Sorted ``(service, year, month)`` triples with a published part file.
    """
    root = layer_dir(lake_root, layer)
    if not root.exists():
        return []
    found: list[tuple[str, int, int]] = []
    for path in sorted(root.glob(f"service=*/year=*/month=*/{PART_FILENAME}")):
        month_part, year_part, service_part = (
            path.parent.name,
            path.parent.parent.name,
            path.parent.parent.parent.name,
        )
        found.append(
            (
                service_part.split("=", 1)[1],
                int(year_part.split("=", 1)[1]),
                int(month_part.split("=", 1)[1]),
            )
        )
    return sorted(found)


def layer_bytes(lake_root: Path, layer: Layer) -> int:
    """Total on-disk bytes for a layer.

    Parameters
    ----------
    lake_root
        Lake root.
    layer
        Medallion layer.

    Returns
    -------
    int
        Sum of file sizes under the layer, 0 if the layer does not exist.
    """
    root = layer_dir(lake_root, layer)
    if not root.exists():
        return 0
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
