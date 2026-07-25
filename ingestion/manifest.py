"""``meta._ingest_manifest`` — the incrementality core.

Incrementality is **state plus physical evidence**, not a flag. A resumed session
asks this table what landed and the caller confirms that the expected partition
parquet still exists; it certainly does not trust a human's memory of the last
run. That is why a Ctrl-C mid-file costs one file rather than the whole backfill,
and why every consecutive ``make ingest`` writes zero rows while the inputs and
partition files remain unchanged.

The etag is the primitive. Unchanged etag means the upstream file is
byte-identical, which is a *provable* reason to skip. A changed etag means the
city restated the month, which is a *provable* reason to re-land it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import duckdb
import structlog

log = structlog.get_logger(__name__)


class State(StrEnum):
    """States a partition can occupy in the manifest."""

    DISCOVERED = "DISCOVERED"
    CLAIMED = "CLAIMED"
    LANDED = "LANDED"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    SKIPPED_UNCHANGED = "SKIPPED_UNCHANGED"


#: Terminal states for a given run: nothing further is attempted.
TERMINAL: frozenset[State] = frozenset({State.VERIFIED, State.SKIPPED_UNCHANGED})

_VALID_TRANSITIONS: dict[State, frozenset[State]] = {
    State.DISCOVERED: frozenset({State.CLAIMED, State.SKIPPED_UNCHANGED, State.FAILED}),
    State.CLAIMED: frozenset({State.LANDED, State.FAILED}),
    State.LANDED: frozenset({State.VERIFIED, State.FAILED}),
    State.FAILED: frozenset({State.CLAIMED, State.DISCOVERED}),
    State.VERIFIED: frozenset({State.CLAIMED, State.DISCOVERED, State.SKIPPED_UNCHANGED}),
    State.SKIPPED_UNCHANGED: frozenset(
        {
            State.DISCOVERED,
            State.CLAIMED,
            # A no-change decision is recorded on every run; consecutive skips
            # therefore require this one self-edge and no broader transition.
            State.SKIPPED_UNCHANGED,
        }
    ),
}


class IllegalTransitionError(RuntimeError):
    """Raised when a caller attempts a transition the state machine forbids."""


def assert_transition(current: State | None, target: State) -> None:
    """Validate a state transition.

    Keeping the state machine honest is what makes the diagram in
    ``docs/diagrams/ingest-state-machine.mmd`` a specification rather than
    decoration.

    Parameters
    ----------
    current
        Present state, or ``None`` for a partition that has never been seen.
    target
        Desired state.

    Raises
    ------
    IllegalTransitionError
        If the transition is not in the state machine.
    """
    if current is None:
        # A partition normally enters as DISCOVERED (a HEAD returned 200). It may
        # also enter directly as FAILED: the very first probe can land in the
        # CloudFront WAF penalty box, and that outcome has to be recordable or the
        # run crashes instead of resuming later. Measured on 2026-07-25.
        if target not in {State.DISCOVERED, State.FAILED}:
            raise IllegalTransitionError(
                f"a new partition must enter as DISCOVERED or FAILED, not {target}"
            )
        return
    if target not in _VALID_TRANSITIONS[current]:
        raise IllegalTransitionError(
            f"{current} -> {target} is not a legal transition; "
            f"legal targets are {sorted(_VALID_TRANSITIONS[current])}"
        )


@dataclass(frozen=True, slots=True)
class ManifestRow:
    """One partition's manifest record."""

    service: str
    year: int
    month: int
    url: str
    state: State
    etag: str | None = None
    content_length: int | None = None
    rows_expected: int | None = None
    rows_landed: int | None = None
    bytes_written: int | None = None
    attempts: int = 0
    error: str | None = None
    run_id: str | None = None
    git_sha: str | None = None

    @property
    def key(self) -> tuple[str, int, int]:
        """The natural key: ``(service, year, month)``."""
        return (self.service, self.year, self.month)


class Manifest:
    """Read/write access to ``meta._ingest_manifest``.

    Parameters
    ----------
    con
        An open DuckDB connection on the lake catalogue. The caller owns its
        lifetime; this class never opens or closes a connection, which keeps
        PRAGMA responsibility in :mod:`lakehouse.session` alone.
    """

    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self._con = con

    def get(self, service: str, year: int, month: int) -> ManifestRow | None:
        """Fetch one partition's record.

        Parameters
        ----------
        service, year, month
            Partition key.

        Returns
        -------
        ManifestRow or None
            The record, or ``None`` if the partition has never been seen.
        """
        row = self._con.execute(
            """
            SELECT service, year, month, url, state, etag, content_length,
                   rows_expected, rows_landed, bytes_written, attempts, error, run_id, git_sha
            FROM meta._ingest_manifest
            WHERE service = ? AND year = ? AND month = ?
            """,
            [service, year, month],
        ).fetchone()
        if row is None:
            return None
        return ManifestRow(
            service=row[0],
            year=int(row[1]),
            month=int(row[2]),
            url=row[3],
            state=State(row[4]),
            etag=row[5],
            content_length=row[6],
            rows_expected=row[7],
            rows_landed=row[8],
            bytes_written=row[9],
            attempts=int(row[10] or 0),
            error=row[11],
            run_id=row[12],
            git_sha=row[13],
        )

    def upsert(self, row: ManifestRow, *, validate: bool = True) -> None:
        """Insert or update one partition's record.

        Parameters
        ----------
        row
            The record to write.
        validate
            Check the transition against the state machine first. Only a
            deliberate repair should pass ``False``.
        """
        if validate:
            existing = self.get(row.service, row.year, row.month)
            assert_transition(existing.state if existing else None, row.state)

        now = datetime.now(UTC).replace(tzinfo=None)
        landed_at = now if row.state in {State.LANDED, State.VERIFIED} else None
        self._con.execute(
            """
            INSERT INTO meta._ingest_manifest (
                service, year, month, url, etag, content_length, state,
                rows_expected, rows_landed, bytes_written, attempts,
                first_seen_at, landed_at, error, run_id, git_sha
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (service, year, month) DO UPDATE SET
                url            = excluded.url,
                etag           = excluded.etag,
                content_length = excluded.content_length,
                state          = excluded.state,
                rows_expected  = coalesce(excluded.rows_expected,
                                          meta._ingest_manifest.rows_expected),
                rows_landed    = coalesce(excluded.rows_landed,
                                          meta._ingest_manifest.rows_landed),
                bytes_written  = coalesce(excluded.bytes_written,
                                          meta._ingest_manifest.bytes_written),
                attempts       = excluded.attempts,
                landed_at      = coalesce(excluded.landed_at, meta._ingest_manifest.landed_at),
                error          = excluded.error,
                run_id         = excluded.run_id,
                git_sha        = excluded.git_sha
            """,
            [
                row.service,
                row.year,
                row.month,
                row.url,
                row.etag,
                row.content_length,
                str(row.state),
                row.rows_expected,
                row.rows_landed,
                row.bytes_written,
                row.attempts,
                now,
                landed_at,
                row.error,
                row.run_id,
                row.git_sha,
            ],
        )
        log.debug("manifest_upsert", key=row.key, state=str(row.state), rows=row.rows_landed)

    def needs_landing(
        self,
        service: str,
        year: int,
        month: int,
        etag: str | None,
        *,
        partition_exists: bool,
        force: bool = False,
    ) -> tuple[bool, str]:
        """Decide whether a partition must be (re-)landed.

        This single function is the whole of the repo's incrementality logic, and
        the reason Table 5's ``re-run, no changes`` row shows zero rows written.

        Parameters
        ----------
        service, year, month
            Partition key.
        etag
            Etag observed upstream right now, or ``None`` if unprobed.
        partition_exists
            Whether the expected bronze parquet is a regular file. A terminal
            manifest row is not proof that its data still exists.
        force
            Ignore recorded state and re-land regardless.

        Returns
        -------
        tuple of (bool, str)
            Whether to land, and the human-readable reason.
        """
        if force:
            return True, "--force requested"
        existing = self.get(service, year, month)
        if existing is None:
            return True, "new partition, never landed"
        if existing.state not in TERMINAL:
            return True, f"previous state was {existing.state}, not VERIFIED"
        if etag is not None and existing.etag is not None and etag != existing.etag:
            return True, f"etag changed upstream ({existing.etag} -> {etag}): city restatement"
        if etag is None and existing.etag is None:
            return True, "no etag recorded on either side; cannot prove the file is unchanged"
        if not partition_exists:
            return (
                True,
                f"terminal state {existing.state} recorded but partition parquet is missing",
            )
        if existing.state is State.SKIPPED_UNCHANGED:
            return False, "etag unchanged and state SKIPPED_UNCHANGED"
        return False, "etag unchanged and state VERIFIED"

    def state_counts(self) -> dict[str, int]:
        """Aggregate the manifest by state.

        Returns
        -------
        dict
            Mapping of state name to partition count.
        """
        rows = self._con.execute(
            "SELECT state, count(*) FROM meta._ingest_manifest GROUP BY state ORDER BY state"
        ).fetchall()
        return {str(state): int(count) for state, count in rows}

    def summary(self) -> list[dict[str, Any]]:
        """Return every manifest row as a dict, ordered by partition key.

        Returns
        -------
        list of dict
            One dict per partition.
        """
        cursor = self._con.execute(
            """
            SELECT service, year, month, state, etag, rows_landed, bytes_written,
                   attempts, error
            FROM meta._ingest_manifest
            ORDER BY service, year, month
            """
        )
        names = [d[0] for d in cursor.description or []]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    def orphan_tmp_files(self, lake_root: Path) -> list[Path]:
        """Find staging files a crashed run may have left behind.

        Parameters
        ----------
        lake_root
            Lake root.

        Returns
        -------
        list of pathlib.Path
            Any ``*.parquet.tmp`` still on disk. The landing loop asserts this is
            empty after every run: an atomic publish means a torn file is never
            observable, and a leftover ``.tmp`` would disprove that.
        """
        bronze = lake_root / "bronze"
        if not bronze.exists():
            return []
        return sorted(bronze.rglob("*.parquet.tmp"))
