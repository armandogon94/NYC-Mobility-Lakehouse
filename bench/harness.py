"""The measurement loop: 2 warmups discarded, 7 repeats recorded, append-only.

Protocol, stated here because a benchmark whose protocol is implicit is not
reproducible:

* **warm** mode reuses one process and one connection. The first two executions are
  discarded, then 7 are recorded.
* **cold** mode opens a **fresh DuckDB connection** per trial. The macOS page cache
  is *not* purged (that needs ``sudo purge``, which would destroy reproducibility
  and is off by default), so "cold" here means *cold process state, warm OS cache*.
  That is stated in every published footer rather than glossed.
* ``bytes_read`` comes from DuckDB's profiler on a separate, unrecorded execution,
  because profiling itself costs time and must not contaminate the timings.
* ``process_peak_rss_gb_cumulative`` is ``RUSAGE_SELF.ru_maxrss``. It is a
  monotonic process-wide high-water mark that includes earlier cells, not a
  per-query peak.
* Every trial is appended as one JSONL line. Nothing is ever overwritten, so an
  aggregate can always be recomputed from the raw record.

Single-process by design. Two concurrent benchmark processes would measure each
other, and a previous agent drove this machine to loadavg 32 doing exactly that.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import structlog

from bench.backends import Backend
from bench.profile import measure_bytes_read
from lakehouse.runmeta import git_dirty, git_sha, new_run_id, peak_rss_gb
from lakehouse.session import session

log = structlog.get_logger(__name__)

QUERY_DIR = Path(__file__).resolve().parent / "queries"
BACKEND_TOKEN = "{{backend_ref}}"


@dataclass(frozen=True, slots=True)
class Trial:
    """One recorded execution."""

    run_id: str
    git_sha: str
    git_dirty: bool | None
    scope: str
    query: str
    backend: str
    mode: str
    repeat: int
    wall_ms: float
    rows_out: int
    result_digest: str
    process_peak_rss_gb_cumulative: float
    threads: int
    environment: str
    bytes_read: int | None = None
    rows_scanned: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def result_digest(rows: list[tuple[Any, ...]]) -> str:
    """Return an order-insensitive digest of one query result set.

    DuckDB values are encoded through JSON with ``default=str`` for temporal and
    decimal types. Sorting the row encodings prevents an unspecified output order
    from masquerading as a backend correctness difference.
    """
    encoded = sorted(
        json.dumps(row, default=str, ensure_ascii=True, separators=(",", ":")) for row in rows
    )
    payload = "\n".join(encoded).encode()
    return hashlib.sha256(payload).hexdigest()


def load_query(query_id: str) -> str:
    """Read a query template.

    Parameters
    ----------
    query_id
        Filename stem in ``bench/queries/``.

    Returns
    -------
    str
        The template text, containing ``{{backend_ref}}``.

    Raises
    ------
    FileNotFoundError
        If the file is missing.
    ValueError
        If the template has no backend placeholder, a query hardcoding one
        backend would silently compare a backend against itself.
    """
    path = QUERY_DIR / f"{query_id}.sql"
    if not path.exists():
        raise FileNotFoundError(f"no benchmark query at {path}")
    text = path.read_text(encoding="utf-8")
    if BACKEND_TOKEN not in text:
        raise ValueError(
            f"{path.name} has no {BACKEND_TOKEN} placeholder; every query must run against "
            "all backends or the comparison is meaningless"
        )
    return text


def render(query_id: str, backend: Backend) -> str:
    """Substitute a backend relation into a query template.

    Parameters
    ----------
    query_id
        Query id.
    backend
        The backend to address.

    Returns
    -------
    str
        Executable SQL.
    """
    return load_query(query_id).replace(BACKEND_TOKEN, backend.relation)


def environment_tag() -> str:
    """Return ``container`` inside Docker, else ``host``.

    Docker Desktop for Mac routes bind-mount I/O through a virtualization layer
    whose throughput is a fraction of host-native. Container trials are tagged so
    they can never be aggregated into a published summary (ADR-0007).

    Returns
    -------
    str
        ``container`` or ``host``.
    """
    return "container" if Path("/.dockerenv").exists() else "host"


def run_cell(
    query_id: str,
    backend: Backend,
    *,
    mode: str,
    repeats: int,
    warmups: int,
    scope_name: str,
    db_path: Path,
    memory_limit: str,
    scratch_dir: Path,
    run_id: str,
    threads: int | None = None,
    extra: dict[str, Any] | None = None,
) -> Iterator[Trial]:
    """Measure one (query, backend, mode) cell, yielding one Trial per repeat.

    Parameters
    ----------
    query_id
        Query id.
    backend
        Backend to measure.
    mode
        ``cold`` (fresh connection per trial) or ``warm`` (one reused connection).
    repeats
        Recorded trials. 7 is the AC-10 floor.
    warmups
        Discarded executions before recording starts.
    scope_name
        Scope this ran at, recorded in every trial.
    db_path
        DuckDB catalogue path.
    memory_limit
        DuckDB memory limit.
    scratch_dir
        Where profiling JSON is written.
    run_id
        Run identifier shared by every trial in this invocation.
    threads
        Override the backend's thread count (used by ablation A6).
    extra
        Extra key/values recorded on every trial, e.g. the ablation variant.

    Yields
    ------
    Trial
        One per recorded repeat.
    """
    sql = render(query_id, backend)
    effective_threads = threads if threads is not None else backend.threads
    sha = git_sha()
    dirty = git_dirty()
    env = environment_tag()
    common: dict[str, Any] = {
        "run_id": run_id,
        "git_sha": sha,
        "git_dirty": dirty,
        "scope": scope_name,
        "query": query_id,
        "backend": backend.name,
        "mode": mode,
        "threads": effective_threads,
        "environment": env,
        "extra": extra or {},
    }

    def open_session() -> Any:
        return session(
            db_path,
            profile=backend.profile,
            memory_limit=memory_limit,
            threads=effective_threads,
        )

    # bytes_read on a separate, unrecorded execution: profiling costs time and must
    # not contaminate the published timings.
    profile_counters: dict[str, int | None] = {"bytes_read": None, "rows_scanned": None}
    try:
        with open_session() as con:
            profile_counters = measure_bytes_read(
                con, sql, scratch_dir / f"profile_{query_id}_{backend.name}.json"
            )
    except Exception as exc:  # a failed profile must not lose the timings
        log.warning("profile_failed", query=query_id, backend=backend.name, error=str(exc))

    if mode == "warm":
        with open_session() as con:
            for _ in range(warmups):
                con.execute(sql).fetchall()
            for repeat in range(1, repeats + 1):
                started = time.perf_counter()
                rows = con.execute(sql).fetchall()
                wall_ms = (time.perf_counter() - started) * 1000.0
                yield Trial(
                    repeat=repeat,
                    wall_ms=wall_ms,
                    rows_out=len(rows),
                    result_digest=result_digest(rows),
                    process_peak_rss_gb_cumulative=peak_rss_gb(),
                    bytes_read=profile_counters["bytes_read"],
                    rows_scanned=profile_counters["rows_scanned"],
                    **common,
                )
        return

    for _ in range(warmups):
        with open_session() as con:
            con.execute(sql).fetchall()
    for repeat in range(1, repeats + 1):
        with open_session() as con:
            started = time.perf_counter()
            rows = con.execute(sql).fetchall()
            wall_ms = (time.perf_counter() - started) * 1000.0
        yield Trial(
            repeat=repeat,
            wall_ms=wall_ms,
            rows_out=len(rows),
            result_digest=result_digest(rows),
            process_peak_rss_gb_cumulative=peak_rss_gb(),
            bytes_read=profile_counters["bytes_read"],
            rows_scanned=profile_counters["rows_scanned"],
            **common,
        )


class TrialSink:
    """Append-only JSONL writer. Never overwrites.

    Parameters
    ----------
    path
        Destination file, created if missing.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path

    def write(self, trial: Trial) -> None:
        """Append one trial.

        Parameters
        ----------
        trial
            The trial to record.
        """
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(trial), sort_keys=True) + "\n")

    @property
    def path(self) -> Path:
        """The file being appended to."""
        return self._path


def read_trials(raw_dir: Path) -> list[dict[str, Any]]:
    """Load every recorded trial from a raw directory.

    Parameters
    ----------
    raw_dir
        ``reports/benchmarks/raw``.

    Returns
    -------
    list of dict
        Every trial ever recorded, so an aggregate is always recomputable.
    """
    trials: list[dict[str, Any]] = []
    if not raw_dir.exists():
        return trials
    for path in sorted(raw_dir.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                trials.append(json.loads(line))
    return trials


def new_sink(raw_dir: Path) -> tuple[TrialSink, str]:
    """Create a sink for a fresh run.

    Parameters
    ----------
    raw_dir
        ``reports/benchmarks/raw``.

    Returns
    -------
    tuple of (TrialSink, str)
        The sink and the run id it is recording under.
    """
    run_id = new_run_id()
    return TrialSink(raw_dir / f"trials_{run_id}.jsonl"), run_id
