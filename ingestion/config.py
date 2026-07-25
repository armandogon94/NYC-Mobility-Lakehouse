"""Environment-derived settings. The only module in the repo that reads env vars.

Every other module receives a :class:`Settings` instance or an explicit
argument. That is what makes the pipeline testable without monkeypatching the
process environment, and it is why ``grep -rn os.getenv`` returns exactly one
file.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime settings, read from the environment or ``.env``.

    Defaults are the values a fresh clone should use: they must produce a
    working ``make all SCOPE=smoke`` with no edits, which is what
    ``scripts/verify_fresh_clone.sh`` proves.

    Attributes
    ----------
    lake_path
        Root of the on-disk lake. ``bronze/``, ``silver/``, ``gold/`` and
        ``nyc.duckdb`` live under it.
    scope
        Default scope name when a stage is invoked without ``--scope``.
    duckdb_memory_limit
        Passed to ``SET memory_limit``. DuckDB *spills* past this rather than
        OOM-ing, so it is a throughput dial, not a crash guard.
    duckdb_threads
        Thread count for local lake scans.
    remote_threads
        Thread count for remote scans. Threads are the CloudFront rate-limit
        dial (ADR-0003) — the validator caps this at 2.
    http_sleep_s
        Minimum seconds between two remote file fetches during landing.
    max_files_per_run
        Hard cap on files landed per invocation.
    dashboard_port, dagster_port, duckdb_ui_port, dbt_docs_port
        Assigned ports from ``docs/ports.example.md``. Never framework defaults.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    lake_path: Path = Field(default=REPO_ROOT / "data" / "lake")
    # Where report artifacts are written. Overridable because a SCOPE=ci run must not
    # overwrite the artifacts a SCOPE=smoke run published: the artifacts ARE the
    # published numbers, and silently replacing them with a 3,000-row fixture's
    # numbers is exactly the kind of quiet corruption this repo exists to rule out.
    reports_path: Path = Field(default=REPO_ROOT / "reports")
    scope: str = "smoke"

    duckdb_memory_limit: str = "16GB"
    duckdb_threads: int = Field(default=8, ge=1, le=16)
    remote_threads: int = Field(default=1, ge=1, le=2)

    http_sleep_s: float = Field(default=5.0, ge=0.0)
    max_files_per_run: int = Field(default=40, ge=1)
    http_max_attempts: int = Field(default=8, ge=1, le=16)

    dashboard_port: int = 3260
    dagster_port: int = 3261
    duckdb_ui_port: int = 9260
    dbt_docs_port: int = 9261

    @field_validator("lake_path", "reports_path")
    @classmethod
    def _resolve_against_repo_root(cls, value: Path) -> Path:
        """Make a relative path absolute, relative to the REPOSITORY ROOT.

        ``.env.example`` ships ``LAKE_PATH=data/lake``, which a reader correctly
        expects to mean "``data/lake`` inside the project". Left relative, it means
        "``data/lake`` relative to whatever the current working directory happens to
        be" — and stage 04 runs dbt with ``cwd=dbt/``, so it resolved to
        ``dbt/data/lake/nyc.duckdb`` and the build failed with a bare
        ``IO Error: Cannot open file``.

        Found by ``scripts/verify_fresh_clone.sh``. It could only appear in a fresh
        clone, because the development tree had no ``.env`` at all and therefore used
        the absolute default.

        Parameters
        ----------
        value
            Path as configured, absolute or relative.

        Returns
        -------
        pathlib.Path
            An absolute path.
        """
        return value if value.is_absolute() else (REPO_ROOT / value).resolve()

    @property
    def db_path(self) -> Path:
        """Absolute path to the DuckDB catalogue file."""
        return self.lake_path / "nyc.duckdb"

    @property
    def temp_dir(self) -> Path:
        """DuckDB spill directory. Gitignored; created on demand."""
        return self.lake_path.parent / ".duckdb_tmp"

    @property
    def sample_dir(self) -> Path:
        """Directory holding the committed 3,000-row fixture."""
        return REPO_ROOT / "data" / "sample"

    @property
    def reports_dir(self) -> Path:
        """Directory holding every published JSON artifact."""
        return self.reports_path


def get_settings() -> Settings:
    """Build a :class:`Settings` instance from the environment.

    Returns
    -------
    Settings
        Freshly read settings. Deliberately *not* cached: tests set env vars
        between cases and a module-level singleton would leak state.
    """
    return Settings()
