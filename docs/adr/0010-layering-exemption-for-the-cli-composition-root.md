# ADR-0010 — `lakehouse/cli.py` is a composition root and is exempt from one layering rule

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

The layering rule is that `lakehouse/` (storage and engine) must not depend on
`ingestion/` (the network). `tests/test_architecture.py` asserts it with an AST
import graph, and the assertion **failed** when it was first written.

The offender is real: `lakehouse/cli.py` imports `ingestion.config` to build a
`StageContext` from flags plus environment. That module exists so the seven
numbered stages share one definition of `--scope`, `--services`, `--months`,
`--dry-run` and `--force` — genuinely uniform flags rather than uniform by
coincidence.

Three options were available.

1. **Move `Settings` into `cfg/`.** Clean layering, but the specification places
   the sole `os.getenv` caller in `ingestion/config.py`, and moving it would spread
   environment reading across two packages for a cosmetic win.
2. **Add a `pipeline/` package for the CLI plumbing.** Correct in the abstract, and
   an eighth top-level package for ~140 lines of argparse glue.
3. **Exempt the composition root by name, and say so.**

## Decision

Option 3. `tests/test_architecture.py` splits the invariant in two:

- `test_lakehouse_never_imports_downstream` — no `lakehouse` module may import
  `dbt`, `dashboard` or `orchestration`. **No exemptions.**
- `test_only_the_composition_root_may_import_ingestion_from_lakehouse` — every
  `lakehouse` module except `cli.py` is forbidden from importing `ingestion`.

The exemption is a one-element set named `_COMPOSITION_ROOTS` with a comment
pointing here, so adding a second exemption is a visible edit rather than a
quiet relaxation.

## Why this is honest rather than convenient

A composition root depending on every layer is the *definition* of a composition
root; that is what wiring is. The dependency being ruled out — a *storage* module
reaching for the *network* layer — is still ruled out, and that is the failure mode
the rule exists to prevent.

What would have been dishonest is deleting the assertion, or widening it to
"`lakehouse` may import `ingestion`", which would have made the test pass while
permitting exactly the coupling it was written to forbid.

## Consequences

- One named exemption, discoverable by grep, justified here.
- If a second `lakehouse` module ever needs `ingestion`, the test fails and the
  decision gets made again on purpose.
