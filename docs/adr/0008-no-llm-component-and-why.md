# ADR-0008 — There is no LLM anywhere in this repository, and that is the decision

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

The primary target role is AI/ML-adjacent, which creates real pressure to bolt a
model onto every repository. A natural-language-to-SQL layer over these marts would
be easy to start and would demo well for thirty seconds.

## Decision

**No LLM, no model, no forecaster, no agent.** This repository is a
data-engineering exhibit and its claim is measurement discipline: schema drift
handled by name, a data-quality *fact table*, mechanical benchmark verdicts, and
provable idempotency.

A natural-language-to-SQL slice was specified and hard-gated behind the completion
of every other slice. It has not been started, and this ADR is the answer to "why
is there no LLM here".

## Reasoning

1. **A half-finished model would dilute the signal that is the point.** A reviewer
   assessing lakehouse engineering does not need a chatbot; they need to know
   whether the row counts are real. Adding a model would move attention away from
   the thing this repository is actually good at.
2. **The honest version is expensive to do properly.** A defensible NL-to-SQL
   result needs a hand-written eval set with gold SQL, execution-accuracy scoring
   (result-set equality, not string match), a deterministic keyword-template
   baseline as the floor, and per-model p50/p95 latency and USD from **API usage
   fields, not estimates**. With ~30 questions the binomial noise floor is wide
   enough that "beat the baseline" is often unprovable — and that would have to be
   the published result.
3. **Restraint is the more senior signal.** Declining to add a component that does
   not serve the thesis is the same judgement as declining to round 968 million up
   to larger scopes.

## Consequences

- There is no cost section, no API key, no `.env` secret, and nothing in
  `.env.example` that could leak one. The README states this explicitly so a reader
  does not go looking for a missing cost table.
- If the slice is ever built, it goes behind a flag, with Table 7 as specified, and
  its result is published whatever it is.
