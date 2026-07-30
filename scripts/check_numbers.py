#!/usr/bin/env python
"""Check numeric tokens across every tracked Markdown document.

This is a repository-wide set-membership check, not field-level provenance. It
recognises grouped integers, grouped or ungrouped decimals, and percentages,
then requires each token to be either:

* an exact or standard report rendering of a numeric value found somewhere in a
  committed JSON measurement artifact; or
* an explicitly justified structural literal allowed only in its declared file.

Standard renderings cover the precision, percentage, decimal-unit, and binary-unit
conversions used by ``06_report.py``. The check cannot prove that a sentence cites
the *correct field* in the correct artifact. Generated-table drift is checked
separately by re-running ``06_report.py --render-only`` in ``docs-drift.yml``.

Usage
-----
::

    uv run python scripts/check_numbers.py
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

#: JSON measurement artifacts written by documented pipeline or measurement
#: commands. Globs keep per-scope scale artifacts in the gate automatically.
ARTIFACT_GLOBS: tuple[str, ...] = (
    "reports/scale*.json",
    "reports/lake_size.json",
    "reports/silver_build.json",
    "reports/marts_build.json",
    "reports/dq_summary.json",
    "reports/findings.json",
    "reports/incrementality.json",
    "reports/ancient_timestamps_*.json",
    "reports/benchmarks/summary.json",
)

#: The publication surface must also work in Docker/source archives, where
#: ``.git`` is intentionally absent. In a Git checkout, ``markdown_documents``
#: compares this manifest with ``git ls-files '*.md'`` and fails on drift.
PUBLISHED_MARKDOWN_PATHS: tuple[str, ...] = (
    "CHANGELOG.md",
    "DATA_NOTICE.md",
    "README.md",
    "data/README.md",
    "docs/AGENT-BRIEF.md",
    "docs/PROGRESS.md",
    "docs/adr/0001-duckdb-remote-parquet-over-bulk-download.md",
    "docs/adr/0002-data-provenance-and-redistribution.md",
    "docs/adr/0003-cloudfront-waf-rate-limit-mitigation.md",
    "docs/adr/0004-medallion-boundaries-and-unified-schema.md",
    "docs/adr/0005-dagster-as-a-thin-wrapper-not-the-core.md",
    "docs/adr/0006-dbt-core-pinned-below-1.12-for-dagster-dbt.md",
    "docs/adr/0007-benchmarks-run-on-host-not-in-docker.md",
    "docs/adr/0008-no-llm-component-and-why.md",
    "docs/adr/0009-root-file-budget.md",
    "docs/adr/0010-layering-exemption-for-the-cli-composition-root.md",
    "docs/architecture.md",
    "docs/benchmark-methodology.md",
    "docs/ports.example.md",
    "reports/DATA-QUALITY.md",
    "reports/RESULTS.md",
)

#: Grouped integers/decimals, ordinary decimals, scientific notation,
#: percentages, and plain integers followed by a measurement/count unit.
#: Dotted versions such as ``1.5.5`` and digits embedded in identifiers are
#: excluded by the word/dot boundaries; their component fragments are not claims.
NUMERIC_TOKEN = re.compile(
    r"(?<![-\w.])"
    r"[+-]?"
    r"(?:"
    r"\d{1,3}(?:,\d{3})+(?:\.\d+)?"
    r"|"
    r"\d+\.\d+"
    r"|"
    r"\d+(?:\.\d+)?[eE][+-]?\d+"
    r"|"
    r"\d+(?=\s*%)"
    r"|"
    r"\d+(?=\s+(?:billion|million|thousand)\b)"
    r"|"
    r"\d+(?=\s*(?:-|\u2011)?\s*(?:rows?|files?|records?|partitions?|services?|queries?|backends?|"
    r"rules?|relations?|trials?|repeats?|warmups?|columns?|bytes?|GB|MB|KiB|MiB|"
    r"hours?|minutes?|seconds?|ms)\b)"
    r")"
    r"(?:\s*%)?"
    r"(?![\w.])"
)

#: Structural or explicitly hypothetical numbers, scoped to exact documents.
#: A token allowed in one methodology sentence remains forbidden everywhere else.
ALLOWED_LITERALS: dict[str, tuple[frozenset[str], str]] = {
    "0.0041%": (frozenset({"docs/AGENT-BRIEF.md"}), "illustrative DQ sentence"),
    "0.964": (frozenset({"docs/AGENT-BRIEF.md"}), "cautionary metric from another project"),
    **{
        value: (frozenset({"docs/AGENT-BRIEF.md"}), "document section reference")
        for value in ("2.1", "2.2", "2.3", "6.2", "6.4", "7.1", "7.2", "7.5", "8.1", "8.2", "8.3")
    },
    "3.12": (
        frozenset(
            {
                "README.md",
                "docs/AGENT-BRIEF.md",
                "docs/adr/0006-dbt-core-pinned-below-1.12-for-dagster-dbt.md",
            }
        ),
        "supported Python minor version",
    ),
    "3.14": (
        frozenset(
            {
                "docs/AGENT-BRIEF.md",
                "docs/adr/0006-dbt-core-pinned-below-1.12-for-dagster-dbt.md",
            }
        ),
        "dependency compatibility boundary",
    ),
    "159": (
        frozenset(
            {
                "docs/AGENT-BRIEF.md",
                "docs/adr/0003-cloudfront-waf-rate-limit-mitigation.md",
            }
        ),
        "partition count derived from the validated full-scope configuration",
    ),
    "12,331": (
        frozenset(
            {
                "DATA_NOTICE.md",
                "README.md",
                "data/README.md",
                "docs/AGENT-BRIEF.md",
                "docs/adr/0002-data-provenance-and-redistribution.md",
            }
        ),
        "checksum-pinned zone lookup bytes",
    ),
    "24.5": (frozenset({"docs/AGENT-BRIEF.md"}), "planning estimate labelled not measured"),
    "26,909": (
        frozenset({"DATA_NOTICE.md", "data/README.md"}),
        "sample manifest byte count",
    ),
    "27,356": (
        frozenset({"DATA_NOTICE.md", "data/README.md"}),
        "sample manifest byte count",
    ),
    "44,194": (
        frozenset({"DATA_NOTICE.md", "data/README.md"}),
        "sample manifest byte count",
    ),
    "69,699,174": (
        frozenset({"docs/AGENT-BRIEF.md"}),
        "spec research labelled not measured",
    ),
    "70%": (frozenset({"docs/AGENT-BRIEF.md"}), "coverage target, not a result"),
    "98,459": (
        frozenset(
            {
                "DATA_NOTICE.md",
                "README.md",
                "data/README.md",
                "docs/AGENT-BRIEF.md",
                "docs/adr/0002-data-provenance-and-redistribution.md",
            }
        ),
        "sample manifest total bytes",
    ),
    "147,201,830": (
        frozenset({"docs/AGENT-BRIEF.md"}),
        "planning count labelled not measured",
    ),
    "900,000,000": (
        frozenset({"docs/AGENT-BRIEF.md"}),
        "unmet acceptance threshold",
    ),
    "968,431,207": (
        frozenset({"docs/AGENT-BRIEF.md"}),
        "hypothetical anti-fabrication example",
    ),
    "968": (
        frozenset(
            {
                "docs/AGENT-BRIEF.md",
                "docs/adr/0008-no-llm-component-and-why.md",
            }
        ),
        "rounded hypothetical example explicitly contrasted with a larger claim",
    ),
    "150": (
        frozenset({"docs/AGENT-BRIEF.md"}),
        "owner-machine free-disk context, not a project result",
    ),
    "1e9": (
        frozenset({"docs/AGENT-BRIEF.md"}),
        "acceptance threshold notation, not a measured result",
    ),
    "1,022,574": (frozenset({"docs/AGENT-BRIEF.md"}), "pinned upstream asset bytes"),
    "4,090,836": (
        frozenset({"docs/AGENT-BRIEF.md"}),
        "spec research labelled not measured",
    ),
    "1,000": (
        frozenset(
            {
                "DATA_NOTICE.md",
                "README.md",
                "data/README.md",
                "docs/AGENT-BRIEF.md",
                "docs/adr/0002-data-provenance-and-redistribution.md",
            }
        ),
        "sample generator rows per service",
    ),
    "3,000": (
        frozenset(
            {
                "DATA_NOTICE.md",
                "README.md",
                "data/README.md",
                "docs/AGENT-BRIEF.md",
                "docs/adr/0002-data-provenance-and-redistribution.md",
            }
        ),
        "sample generator total rows",
    ),
}


def extract_numeric_tokens(text: str) -> list[str]:
    """Return normalized numeric tokens from Markdown or an artifact string."""
    return [match.group(0).replace(" ", "") for match in NUMERIC_TOKEN.finditer(text)]


def _standard_renderings(value: int | float) -> set[str]:
    """Return the numeric formats used by the report renderer.

    The renderer rounds raw values, converts ratios to percentages, and converts
    bytes to decimal or binary units. These are deterministic presentation
    transforms of one artifact value, not arbitrary arithmetic between fields.
    """
    numeric = float(value)
    renderings: set[str] = set()
    if isinstance(value, int) or numeric.is_integer():
        integer = int(numeric)
        renderings.update((str(integer), f"{integer:,}"))

    def add_fixed(converted: float, suffix: str = "") -> None:
        for places in range(0, 7):
            renderings.add(f"{converted:.{places}f}{suffix}")
            renderings.add(f"{converted:,.{places}f}{suffix}")
            if converted > 0:
                renderings.add(f"+{converted:.{places}f}{suffix}")
                renderings.add(f"+{converted:,.{places}f}{suffix}")

    add_fixed(numeric)
    add_fixed(numeric * 100, "%")
    for divisor in (1_000, 1_000_000, 1_000_000_000, 1024, 1024**2, 1024**3):
        add_fixed(numeric / divisor)
    return renderings


def _collect_renderings(node: Any, out: set[str]) -> None:
    """Collect standard numeric renderings recursively from decoded JSON.

    Measurement scripts sometimes write human-readable strings, such as a currency
    value or a grouped row count. Exact numeric tokens in those strings are also
    admitted.

    Parameters
    ----------
    node
        Any decoded JSON value.
    out
        Accumulator, mutated in place.
    """
    if isinstance(node, bool):
        return
    if isinstance(node, str):
        tokens = extract_numeric_tokens(node)
        out.update(tokens)
        out.update(token[1:] for token in tokens if token.startswith("+"))
    elif isinstance(node, (int, float)):
        out.update(_standard_renderings(node))
    elif isinstance(node, dict):
        for value in node.values():
            _collect_renderings(value, out)
    elif isinstance(node, list):
        for value in node:
            _collect_renderings(value, out)


def measured_renderings(repo_root: Path = REPO_ROOT) -> tuple[set[str], list[str]]:
    """Build the numeric-rendering set available from measurement artifacts.

    Parameters
    ----------
    repo_root
        Repository root.

    Returns
    -------
    tuple of (set of str, list of str)
        The numeric renderings and artifact paths that were found.
    """
    rendered: set[str] = set()
    found: list[str] = []
    for pattern in ARTIFACT_GLOBS:
        for path in sorted(repo_root.glob(pattern)):
            found.append(str(path.relative_to(repo_root)))
            payload = json.loads(path.read_text(encoding="utf-8"))
            _collect_renderings(payload, rendered)
            relative = path.relative_to(repo_root).as_posix()
            if relative.startswith("reports/scale"):
                rows = payload.get("total_rows")
                seconds = payload.get("wall_seconds")
            elif relative == "reports/silver_build.json" and payload.get("partitions_built"):
                rows = payload.get("rows_out")
                seconds = payload.get("wall_seconds")
            elif relative == "reports/marts_build.json":
                rows = (payload.get("mart_rows") or {}).get("fct_trip")
                seconds = payload.get("wall_seconds")
            else:
                rows = seconds = None
            if (
                isinstance(rows, int | float)
                and not isinstance(rows, bool)
                and isinstance(seconds, int | float)
                and not isinstance(seconds, bool)
                and seconds > 0
            ):
                _collect_renderings(rows / seconds / 1e6, rendered)
    return rendered, found


def markdown_documents(repo_root: Path = REPO_ROOT) -> list[str]:
    """Return the declared publication surface and reject Git-manifest drift."""
    declared = list(PUBLISHED_MARKDOWN_PATHS)
    if not (repo_root / ".git").exists():
        return declared

    git_executable = shutil.which("git")
    if git_executable is None:
        raise RuntimeError("git is required to inventory tracked Markdown documents")
    result = subprocess.run(  # noqa: S603 - resolved git executable; fixed arguments
        [git_executable, "ls-files", "*.md"],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
    )
    tracked = result.stdout.splitlines()
    if tracked != declared:
        missing = sorted(set(tracked) - set(declared))
        stale = sorted(set(declared) - set(tracked))
        raise RuntimeError(
            "PUBLISHED_MARKDOWN_PATHS differs from tracked Markdown; "
            f"missing declarations={missing}, stale declarations={stale}"
        )
    return declared


def check_document(
    path: Path,
    allowed: set[str],
    allowed_literals: dict[str, tuple[frozenset[str], str]] = ALLOWED_LITERALS,
    *,
    document_id: str | None = None,
) -> tuple[list[tuple[int, str]], set[tuple[str, str]]]:
    """Find numeric tokens that are neither artifact-backed nor justified.

    Parameters
    ----------
    path
        Document to scan.
    allowed
        Permitted renderings.

    Returns
    -------
    tuple of (list of (int, str), set of str)
        Offending line/token pairs and justified literal tokens actually consumed.
    """
    if not path.exists():
        return [(0, "<missing tracked document>")], set()
    offenders: list[tuple[int, str]] = []
    relative = document_id or (
        path.relative_to(REPO_ROOT).as_posix() if path.is_relative_to(REPO_ROOT) else path.name
    )
    used_literals: set[tuple[str, str]] = set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        for token in extract_numeric_tokens(line):
            if token in allowed:
                continue
            literal = allowed_literals.get(token)
            if literal and relative in literal[0]:
                used_literals.add((token, relative))
            else:
                offenders.append((lineno, token))
    return offenders, used_literals


def allowed_literal_errors(
    literals: dict[str, tuple[frozenset[str], str]],
    used_literals: set[tuple[str, str]],
) -> list[str]:
    """Return registry errors for unjustified or unused literal exceptions."""
    errors: list[str] = []
    for token, (paths, justification) in sorted(literals.items()):
        if not justification.strip():
            errors.append(f"ALLOWED_LITERALS[{token!r}] has no justification")
        if not paths:
            errors.append(f"ALLOWED_LITERALS[{token!r}] has no allowed document")
        for path in sorted(paths):
            if (token, path) not in used_literals:
                errors.append(f"ALLOWED_LITERALS[{token!r}] is unused in {path}")
    return errors


def main() -> int:
    """Run the check.

    Returns
    -------
    int
        0 when every checked token is artifact-backed or justified, 1 otherwise.
    """
    allowed, artifacts = measured_renderings()
    if not artifacts:
        print("check_numbers: no report artifacts yet; run `make count` first.")
        # Nothing measured yet is not a failure on a fresh clone; a README with
        # numbers and no artifacts IS, and that is caught below.
    print(
        f"check_numbers: {len(allowed)} numeric rendering(s) "
        f"from {len(artifacts)} artifact(s): {', '.join(artifacts) or 'none'}"
    )

    failed = False
    documents = markdown_documents()
    used_literals: set[tuple[str, str]] = set()
    for relative in documents:
        path = REPO_ROOT / relative
        offenders, document_literals = check_document(path, allowed, document_id=relative)
        used_literals.update(document_literals)
        if offenders:
            failed = True
            print(f"\nFAIL {relative}: {len(offenders)} untraceable numeric token(s)")
            for lineno, token in offenders:
                print(f"  {relative}:{lineno}: {token}")
        else:
            print(f"OK   {relative}")

    registry_errors = allowed_literal_errors(ALLOWED_LITERALS, used_literals)
    if registry_errors:
        failed = True
        print("\nFAIL ALLOWED_LITERALS:")
        for error in registry_errors:
            print(f"  {error}")

    if failed:
        print(
            "\nEvery grouped integer, decimal, and percentage in tracked Markdown must have\n"
            "a standard rendering in a committed JSON measurement artifact or a used,\n"
            "justified ALLOWED_LITERALS entry. This is set membership, not field binding."
        )
        return 1
    print(
        f"\nPASS: checked {len(documents)} tracked Markdown document(s); every numeric token "
        "is artifact-backed or explicitly justified."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
