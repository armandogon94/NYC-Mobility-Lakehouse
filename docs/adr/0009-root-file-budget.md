# ADR-0009 — The root file budget, and what "PRAGMAs in one place" actually means

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

Two specification conflicts, resolved here so neither is re-litigated.

## C1 — the numbered stages are the architecture surface, and are exempt from the root budget

The specification requires both:

- the numbered-root-script entrypoint pattern (`00_bootstrap.py` … `06_report.py`),
  on the grounds that **`ls` at the repo root IS the architecture diagram**; and
- "at most 10 visible non-directory entries at the repository root".

Those cannot both hold literally: the naive root has 18 entries.

**Resolution.** The budget is **11 visible non-pipeline files**, and the **7
numbered pipeline stages are exempt** because they *are* the documented
architecture surface. The eleven are:

`README.md`, `LICENSE`, `DATA_NOTICE.md`, `Makefile`, `pyproject.toml`, `uv.lock`,
`CHANGELOG.md`, `Dockerfile`, `docker-compose.yml`, `docker-compose.override.yml`,
`entrypoint.sh`.

`DATA_NOTICE.md` is the deliberate exception added during publication review: it
keeps the code licence separate from the exact data provenance, terms basis,
committed partitions, checksums, and modifications.

**`requirements.txt` is dropped.** `uv.lock` is the lock; an unpinned generated
export at the root is dead weight that will silently go stale. If a `pip`-only
consumer ever needs one, `uv export` writes it to `docs/requirements.export.txt`
at release time.

## C2 — the invariant is one *writer*, not one *mention*

The specification asks for
`grep -c 'memory_limit' --include='*.py' -r . == 1`. That becomes unsatisfiable the
moment a test asserts the PRAGMA is set — which the same criterion implies it
should, because an untested invariant is a comment.

**Resolution.** The invariant is **exactly one writer**. The check looks for the
*executable* form `SET memory_limit='` across the library packages and must return
exactly `lakehouse/session.py`. `tests/lakehouse/test_session.py` mentions the
setting on purpose and is expected to. `ingestion/config.py` documents the setting
it carries; a doc reference is not a writer.

Implemented twice, deliberately: as a grep step in `ci.yml`, and as
`tests/test_architecture.py::test_memory_limit_is_written_in_exactly_one_module`.

## C3 — numeric set membership is repository-wide, but not field-level provenance

The specification greps the README for `[0-9]{3},[0-9]{3},[0-9]{3}` and requires
each match to "also appear in `reports/scale.json`". It cannot pass as written:
the JSON stores `292903661` and the README renders `292,903,661`.

**Resolution.** `scripts/check_numbers.py` discovers every tracked Markdown file,
loads every committed JSON measurement artifact, and checks grouped integers,
decimals, and percentages against exact or standard report renderings. A justified
allow-list covers structural constants, version boundaries, historical planning
inputs, and explicit non-measurement examples. The script fails if an exception
has no justification or is unused.

This remains a set-membership check: it proves that a numeric rendering is available
somewhere in the artifact set, not that one sentence is bound to one correct JSON
field. Generated tables receive the stronger check: `docs-drift.yml` runs
`06_report.py --render-only` and fails on a diff.

That script is what CI runs. It already earned its place: on first execution it
caught an illustrative nine-figure number left in the placeholder README.
