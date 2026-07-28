"""The published scorecard must stay a pure function of the artifact it cites.

``reports/DATA-QUALITY.md`` carries a "GENERATED, do not edit" header, but nothing
asserted it. That gap let a hand-unfriendly detail live in the renderer unnoticed:
the Table 4 heading and one rule description carried an em dash, and the empty
worst-partition cell rendered as a bare dash rather than a word.

The first test below is the useful one. It re-renders the document from the
COMMITTED ``reports/dq_summary.json`` and demands a byte-identical match, so any
future edit to ``dq/report.py`` that is not reflected in the committed document
fails here, and so does any hand edit of the document itself.
"""

from __future__ import annotations

import json
from pathlib import Path

from cfg.schema import load_dq
from dq.report import render_markdown

REPO_ROOT = Path(__file__).resolve().parents[2]
SUMMARY = REPO_ROOT / "reports" / "dq_summary.json"
DOCUMENT = REPO_ROOT / "reports" / "DATA-QUALITY.md"


def rendered_from_committed_summary() -> str:
    """Re-render the scorecard exactly as ``03_data_quality.py`` would."""
    payload = json.loads(SUMMARY.read_text(encoding="utf-8"))
    # The stage passes the evaluate_scope summary, which carries the provenance
    # keys at the top level; the artifact nests them under run_meta.
    summary = {**payload, **payload["run_meta"]}
    return render_markdown(payload["scorecard"], load_dq(), summary, payload["run_meta"]["scope"])


def test_committed_scorecard_is_current():
    assert DOCUMENT.exists(), "run `make dq` to generate reports/DATA-QUALITY.md"

    assert rendered_from_committed_summary() == DOCUMENT.read_text(encoding="utf-8"), (
        "reports/DATA-QUALITY.md is stale or hand-edited; regenerate with `make dq`"
    )


def test_every_rule_in_the_artifact_reaches_the_table():
    payload = json.loads(SUMMARY.read_text(encoding="utf-8"))
    text = rendered_from_committed_summary()

    for row in payload["scorecard"]:
        assert f"`{row['rule_id']}`" in text, f"{row['rule_id']} is measured but not published"


def test_a_missing_worst_partition_renders_as_a_word_not_a_dash():
    """An empty cell must say so in words.

    A bare dash is indistinguishable from a typographic separator and is exactly
    the placeholder this repository is not allowed to publish.
    """
    payload = json.loads(SUMMARY.read_text(encoding="utf-8"))
    summary = {**payload, **payload["run_meta"]}
    rows = [dict(row) for row in payload["scorecard"]]
    rows[0]["worst_partition"] = None

    text = render_markdown(rows, load_dq(), summary, payload["run_meta"]["scope"])

    assert "| n/a |" in text
    assert chr(0x2014) not in text


def test_the_quarantine_accounting_line_uses_the_artifact_totals():
    payload = json.loads(SUMMARY.read_text(encoding="utf-8"))

    text = rendered_from_committed_summary()

    assert f"{int(payload['rows_quarantined']):,} rows" in text
    assert "rather than deleted" in text
