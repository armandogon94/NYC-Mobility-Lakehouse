"""Six ablations, each with a mechanically-assigned verdict.

Every ablation is a **control** and one or more **variants** of the same query over
the same rows. The verdict comes from :func:`bench.stats.verdict`, which reads only
the bootstrap CI of the delta, so the word attached to each row is not a choice.

Five of the six are genuinely expected to return NULL, and each is publishable if
measured correctly:

* **A4 sort-within-partition on ``pu_location_id``** may add ~0 %, because min/max
  statistics on a 265-value integer column already prune effectively.
* **A2 zstd vs snappy** may be a wash on wall time despite a real size difference,
  because the workload is I/O-bound on fast NVMe, not decode-bound.
* **duckdb_native vs hive Parquet** may show no meaningful gap, and *"the columnar
  file IS the database"* is the more interesting result.
* **A3 row-group size** may matter only for the needle query and be irrelevant
  elsewhere.
* **A6 threads** is expected to scale to about 4 and then flatten, because the
  reference machine has 4 performance and 6 efficiency cores and DuckDB's scheduler
  treats all ten as equivalent. That expectation is written down so a flat curve
  reads as physics rather than as a bug: **it is not a result until measured.**

The variants that need extra copies (A2, A3, A4) copy **one partition only** and
clean up in a ``finally`` block: disk is the binding constraint, and a benchmark
that fills the disk it is measuring is not a benchmark.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import duckdb
import structlog

from bench.backends import Backend
from lakehouse.layout import partition_file

log = structlog.get_logger(__name__)

ABLATION_DIR = "bench_ablation"


@dataclass(frozen=True, slots=True)
class Variant:
    """One arm of an ablation.

    Attributes
    ----------
    label
        Human-readable variant name, printed in Table 3.
    backend
        The backend the query runs against for this arm.
    query
        Query id this arm is measured with.
    threads
        Thread override, for A6.
    is_control
        Whether this arm is the baseline the deltas are measured from.
    on_disk_bytes
        Footprint of this arm's storage, where it differs from the control's.
    note
        Anything a reader needs to interpret the row.
    """

    label: str
    backend: Backend
    query: str
    threads: int | None = None
    is_control: bool = False
    on_disk_bytes: int | None = None
    note: str = ""


@dataclass(frozen=True, slots=True)
class Ablation:
    """A control plus its variants, with the hypothesis stated up front.

    Stating the hypothesis before the measurement is what makes a NULL result a
    finding rather than an absence.
    """

    ablation_id: str
    question: str
    hypothesis: str
    variants: tuple[Variant, ...]
    lower_is_better: bool = True


def a1_partition_pruning(hive: Backend, flat: Backend) -> Ablation:
    """Build A1: hive partition pruning, measured in bytes read as well as wall time.

    Parameters
    ----------
    hive, flat
        The two local backends. Same rows, same codec, same row-group size; only
        the directory layout differs, which isolates pruning as the variable.

    Returns
    -------
    Ablation
        Control = flat (no partition keys in the path), variant = hive.
    """
    return Ablation(
        ablation_id="a1_partition_pruning",
        question="Does a hive-partitioned layout beat a flat one on a partition-point query?",
        hypothesis=(
            "WIN, and visible in bytes_read rather than only in wall time: with keys in the "
            "path DuckDB can skip whole files, while the flat layout must open each one to "
            "discover it does not match."
        ),
        variants=(
            Variant(
                "flat, no partition keys (control)",
                flat,
                "q2_partition_point",
                is_control=True,
                on_disk_bytes=flat.on_disk_bytes,
            ),
            Variant(
                "hive service=/year=/month=",
                hive,
                "q2_partition_point",
                on_disk_bytes=hive.on_disk_bytes,
            ),
        ),
    )


def a5_projection(hive: Backend) -> Ablation:
    """Build A5: projection pushdown on a narrow aggregate.

    Parameters
    ----------
    hive
        The hive backend.

    Returns
    -------
    Ablation
        Control = full scan aggregate (Q1), variant = 3-column group-by (Q3).
    """
    return Ablation(
        ablation_id="a5_projection",
        question="Does reading 2 of 16 columns beat reading 13, at identical query shape?",
        hypothesis=(
            "WIN on bytes_read by construction, because Parquet is columnar; the open question "
            "is whether wall time follows. Q9 and Q10 are a MATCHED PAIR: same aggregate "
            "shape, different width. An earlier version of this ablation compared a "
            "scan-aggregate against a high-cardinality group-by, which measured the group-by "
            "rather than the projection and returned a spurious REGRESSION. Written up in "
            "reports/RESULTS.md as a methodological finding."
        ),
        variants=(
            Variant(
                "wide projection, 13 columns (control)", hive, "q9_projection_wide", is_control=True
            ),
            Variant("narrow projection, 2 columns", hive, "q10_projection_narrow"),
        ),
    )


def a6_threads(hive: Backend, grid: tuple[int, ...]) -> Ablation:
    """Build A6: thread scaling of a full-scan aggregate.

    Parameters
    ----------
    hive
        The hive backend.
    grid
        Thread counts to measure.

    Returns
    -------
    Ablation
        Control = 1 thread; one variant per further point in the grid.
    """
    variants = [
        Variant(f"threads={n}", hive, "q1_full_scan_agg", threads=n, is_control=(n == grid[0]))
        for n in grid
    ]
    return Ablation(
        ablation_id="a6_threads",
        question="Does a full-scan aggregate keep scaling past the performance cores?",
        hypothesis=(
            "roughly linear to 4 threads then flat or slightly worse at 8-10, because the "
            "reference machine has 4 performance + 6 efficiency cores and DuckDB's scheduler "
            "treats all ten as equivalent. Written down BEFORE measuring so a flat curve "
            "reads as expected physics rather than as a bug. Not a result until measured."
        ),
        variants=tuple(variants),
    )


def _copy_partition(
    con: duckdb.DuckDBPyConnection,
    lake_root: Path,
    destination: Path,
    *,
    codec: str,
    row_group_size: int,
    order_by: str | None = None,
) -> int:
    """Copy one silver partition with the given storage options.

    One partition only, on purpose: disk is the binding constraint, and A2/A3/A4
    each need their own copy.

    Parameters
    ----------
    con
        Open DuckDB connection.
    lake_root
        Lake root.
    destination
        Output Parquet path.
    codec
        ``zstd``, ``snappy`` or ``uncompressed``.
    row_group_size
        Rows per row group.
    order_by
        Optional ORDER BY clause body, for A4.

    Returns
    -------
    int
        Bytes written.
    """
    source = partition_file(lake_root, "silver", "yellow", 2025, 6)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()
    order_clause = f" ORDER BY {order_by}" if order_by else ""
    options = f"FORMAT parquet, COMPRESSION {codec}, ROW_GROUP_SIZE {row_group_size}"
    # COMPRESSION_LEVEL is ZSTD-only in DuckDB 1.5.5; passing it with snappy raises
    # "Compression level is only supported for the ZSTD compression codec".
    if codec == "zstd":
        options += ", COMPRESSION_LEVEL 3"
    con.execute(
        f"COPY (SELECT * FROM read_parquet('{source}'){order_clause}) "
        f"TO '{destination}' ({options})"
    )
    return destination.stat().st_size


@contextmanager
def storage_variants(
    con: duckdb.DuckDBPyConnection, lake_root: Path, *, threads: int
) -> Iterator[dict[str, Ablation]]:
    """Materialise the A2/A3/A4 copies, yield their ablations, then clean up.

    The cleanup is in a ``finally`` block because these copies are the one part of
    the benchmark that can fill a disk.

    Parameters
    ----------
    con
        Open DuckDB connection.
    lake_root
        Lake root.
    threads
        Thread count for the variant backends.

    Yields
    ------
    dict
        Ablation id to :class:`Ablation`, for A2, A3 and A4.
    """
    scratch = lake_root / ABLATION_DIR
    written: list[Path] = []

    def backend_for(path: Path, size: int, note: str) -> Backend:
        return Backend(
            name=f"parquet::{path.stem}",
            relation=f"read_parquet('{path}')",
            profile="local",
            threads=threads,
            on_disk_bytes=size,
            touches_network=False,
            notes=note,
        )

    try:
        # A2: compression codec. Same rows, same row groups, three codecs.
        a2_variants: list[Variant] = []
        for index, codec in enumerate(("zstd", "snappy", "uncompressed")):
            path = scratch / f"a2_{codec}.parquet"
            size = _copy_partition(con, lake_root, path, codec=codec, row_group_size=1_000_000)
            written.append(path)
            a2_variants.append(
                Variant(
                    f"{codec}",
                    backend_for(path, size, f"{codec}, row groups of 1,000,000"),
                    "q1_full_scan_agg",
                    is_control=(index == 0),
                    on_disk_bytes=size,
                )
            )

        # A3: row-group size. Measured on the needle query, which is the one whose
        # cost is plausibly row-group bound.
        a3_variants: list[Variant] = []
        for index, rg in enumerate((122_880, 1_000_000, 10_000_000)):
            path = scratch / f"a3_rg{rg}.parquet"
            size = _copy_partition(con, lake_root, path, codec="zstd", row_group_size=rg)
            written.append(path)
            a3_variants.append(
                Variant(
                    f"row_group_size={rg:,}",
                    backend_for(path, size, f"zstd, row groups of {rg:,}"),
                    "q8_needle",
                    is_control=(index == 1),
                    on_disk_bytes=size,
                )
            )

        # A4: sort within partition on pu_location_id.
        a4_variants: list[Variant] = []
        unsorted_path = scratch / "a4_unsorted.parquet"
        unsorted_size = _copy_partition(
            con, lake_root, unsorted_path, codec="zstd", row_group_size=1_000_000
        )
        written.append(unsorted_path)
        sorted_path = scratch / "a4_sorted.parquet"
        sorted_size = _copy_partition(
            con,
            lake_root,
            sorted_path,
            codec="zstd",
            row_group_size=1_000_000,
            order_by="pu_location_id",
        )
        written.append(sorted_path)
        a4_variants = [
            Variant(
                "insertion order (control)",
                backend_for(unsorted_path, unsorted_size, "as landed"),
                "q8_needle",
                is_control=True,
                on_disk_bytes=unsorted_size,
            ),
            Variant(
                "sorted on pu_location_id",
                backend_for(sorted_path, sorted_size, "ORDER BY pu_location_id"),
                "q8_needle",
                on_disk_bytes=sorted_size,
            ),
        ]

        yield {
            "a2_compression": Ablation(
                ablation_id="a2_compression",
                question="Does the Parquet codec change wall time, or only file size?",
                hypothesis=(
                    "NULL on wall time despite a real size difference: on fast NVMe this "
                    "workload is I/O-bandwidth-bound, not decode-bound."
                ),
                variants=tuple(a2_variants),
            ),
            "a3_row_group_size": Ablation(
                ablation_id="a3_row_group_size",
                question="Does row-group size matter for a highly selective predicate?",
                hypothesis=(
                    "smaller row groups WIN on the needle query, because min/max statistics "
                    "are per row group and finer groups skip more. Expected to be irrelevant "
                    "for the other seven queries, which is why only Q8 is measured here."
                ),
                variants=tuple(a3_variants),
            ),
            "a4_sort_within_partition": Ablation(
                ablation_id="a4_sort_within_partition",
                question="Does sorting on pu_location_id inside a partition help?",
                hypothesis=(
                    "NULL. min/max statistics on a 265-value integer column already prune "
                    "effectively, so clustering adds little; and the needle predicate is on "
                    "total_amount, not on the sort key."
                ),
                variants=tuple(a4_variants),
            ),
        }
    finally:
        for path in written:
            if path.exists():
                path.unlink()
        if scratch.exists() and not any(scratch.iterdir()):
            scratch.rmdir()
        log.info("ablation_copies_cleaned", count=len(written))
