"""Run provenance: git SHA, run id, peak RSS, and the JSON writer for reports.

Every published number in this repo is traceable to a JSON artifact, and every
JSON artifact carries the run metadata that produced it. That is the mechanism
behind the rule that ``06_report.py`` is the only writer of README numbers: a
number without a ``run_meta`` block cannot have come from a pipeline stage.
"""

from __future__ import annotations

import json
import os
import platform
import resource
import subprocess
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog

from lakehouse.publication import GENERATED_DOCUMENT_PATHS

log = structlog.get_logger(__name__)

_BYTES_PER_GB = 1024**3

#: Repository paths capable of changing a measurement. Generated reports and
#: narrative documentation are outputs, not inputs, and are intentionally absent.
MEASUREMENT_INPUT_PATHS: tuple[str, ...] = (
    "*.py",
    "cfg",
    "ingestion",
    "lakehouse",
    "dq",
    "bench",
    "dbt",
    "orchestration",
    "dashboard",
    "scripts",
    "sql",
    "tests",
    "data/sample",
    "Makefile",
    "pyproject.toml",
    "uv.lock",
    ".python-version",
    ".env.example",
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.override.yml",
    "entrypoint.sh",
)


def configure_logging(level: str = "INFO") -> None:
    """Configure structlog once, for the whole process.

    Library code logs through structlog and never calls :func:`print`; ruff rule
    ``T201`` enforces that. The numbered stages at the repo root are the only
    modules allowed to print, because their stdout *is* the operator interface.

    Parameters
    ----------
    level
        Minimum level name, e.g. ``INFO`` or ``DEBUG``.
    """
    import logging

    numeric = getattr(logging, level.upper(), logging.INFO)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="%H:%M:%S", utc=True),
            structlog.dev.ConsoleRenderer(colors=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric),
        cache_logger_on_first_use=True,
    )


def peak_rss_gb(who: int = resource.RUSAGE_SELF) -> float:
    """Peak resident set size for a process-usage category, in GiB.

    ``ru_maxrss`` is reported in **bytes** on macOS and in **kilobytes** on
    Linux. Getting this wrong is a factor-of-1024 error in a published column,
    so the platform branch is explicit rather than inferred.

    Parameters
    ----------
    who
        A :mod:`resource` usage selector. ``RUSAGE_SELF`` measures this process;
        ``RUSAGE_CHILDREN`` measures waited-for subprocesses.

    Returns
    -------
    float
        Peak RSS in GiB.
    """
    raw = resource.getrusage(who).ru_maxrss
    scale = 1 if platform.system() == "Darwin" else 1024
    return (raw * scale) / _BYTES_PER_GB


def git_sha(short: bool = True) -> str:
    """Return the current commit SHA of the working tree.

    Parameters
    ----------
    short
        Return the abbreviated SHA.

    Returns
    -------
    str
        The SHA, or ``"unknown"`` when git is unavailable (for example inside a
        container built from a tarball).
    """
    argv = ["git", "rev-parse", "--short" if short else "HEAD", "HEAD"]
    if not short:
        argv = ["git", "rev-parse", "HEAD"]
    try:
        out = subprocess.run(  # noqa: S603 — fixed argv, no shell, no user input
            argv,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            cwd=Path(__file__).resolve().parent.parent,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.stdout.strip() or "unknown"


def git_dirty(repo_root: Path | None = None) -> bool | None:
    """Return whether measurement-relevant files have tracked or untracked changes.

    Git inspects source, configuration, dependency, fixture, and runtime-build
    inputs only. The reporting workflow's tracked Markdown outputs are also
    defensively excluded using the same path constants as their writers, so that
    list cannot drift.

    Parameters
    ----------
    repo_root
        Repository to inspect. Defaults to this module's repository root. The
        override exists so the path-filtering contract can be tested against a
        real isolated Git repository.

    Returns
    -------
    bool or None
        ``True`` when the filtered ``git status --porcelain`` emits any entry,
        ``False`` for a clean measurement input tree, and ``None`` when Git
        cannot inspect the working tree.
    """
    argv = [
        "git",
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--",
        *MEASUREMENT_INPUT_PATHS,
        *(f":(exclude,top){path.as_posix()}" for path in GENERATED_DOCUMENT_PATHS),
    ]
    working_tree = repo_root or Path(__file__).resolve().parent.parent
    try:
        result = subprocess.run(  # noqa: S603 — fixed argv, no shell, no user input
            argv,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            cwd=working_tree,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return bool(result.stdout.strip())


def format_git_provenance(meta: Mapping[str, Any]) -> str:
    """Render a commit without hiding dirty or unknown working-tree state.

    Parameters
    ----------
    meta
        Provenance mapping containing ``git_sha`` and ``git_dirty``.

    Returns
    -------
    str
        A bare SHA only when the artifact explicitly records a clean tree.
    """
    sha = str(meta.get("git_sha") or "unknown")
    dirty = meta.get("git_dirty")
    if dirty is True:
        return f"{sha} (DIRTY WORKING TREE — not reproducible from this commit)"
    if dirty is False:
        return sha
    return f"{sha} (working-tree state not recorded — reproducibility unverified)"


def new_run_id() -> str:
    """Generate a run identifier.

    Returns
    -------
    str
        ``<UTC timestamp>-<8 hex chars>``, sortable and collision-free.
    """
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{uuid.uuid4().hex[:8]}"


def run_meta(scope: str, stage: str, **extra: Any) -> dict[str, Any]:
    """Build the provenance block embedded in every report artifact.

    Parameters
    ----------
    scope
        Scope name the stage ran at.
    stage
        Pipeline stage name, e.g. ``count`` or ``ingest_bronze``.
    **extra
        Additional key/value pairs to record.

    Returns
    -------
    dict
        Serialisable provenance mapping.
    """
    return {
        "run_id": new_run_id(),
        "stage": stage,
        "scope": scope,
        "git_sha": git_sha(),
        "git_dirty": git_dirty(),
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}",
        "cpu_count": os.cpu_count(),
        "in_container": Path("/.dockerenv").exists(),
        **extra,
    }


def write_json(path: Path, payload: dict[str, Any]) -> Path:
    """Write a report artifact deterministically.

    Keys are sorted and the file ends with a newline, so re-running a stage
    produces a byte-identical diff for unchanged data — which is what lets
    ``docs-drift.yml`` fail on a hand-edit.

    Parameters
    ----------
    path
        Destination file.
    payload
        JSON-serialisable mapping.

    Returns
    -------
    pathlib.Path
        The path written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    log.info("report_written", path=str(path), bytes=len(text))
    return path
