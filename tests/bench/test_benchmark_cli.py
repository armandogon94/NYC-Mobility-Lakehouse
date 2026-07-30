"""Published benchmark entrypoint safety checks."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from bench.harness import result_digest

REPO_ROOT = Path(__file__).resolve().parents[2]


def load_benchmark_script() -> ModuleType:
    """Load the numbered benchmark stage as an importable module."""
    path = REPO_ROOT / "05_benchmark.py"
    spec = importlib.util.spec_from_file_location("benchmark_stage", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_container_run_refuses_before_resolving_context(monkeypatch):
    stage = load_benchmark_script()
    monkeypatch.setattr(stage, "environment_tag", lambda: "container")
    monkeypatch.setattr(
        stage,
        "build_context",
        lambda _args: (_ for _ in ()).throw(AssertionError("context must not be resolved")),
    )

    assert stage.main(argparse.Namespace()) == 2


@pytest.mark.parametrize(
    "raw",
    ["cold,typo", "cold,cold", "", ","],
)
def test_protocol_selection_rejects_unknown_duplicate_or_empty_values(raw):
    stage = load_benchmark_script()

    with pytest.raises(ValueError):
        stage._validated_selection(raw, ("cold", "warm"), "modes")


def test_result_digest_is_order_insensitive_but_value_sensitive():
    first = [(1, "a"), (2, "b")]

    assert result_digest(first) == result_digest(list(reversed(first)))
    assert result_digest(first) != result_digest([(1, "a"), (2, "different")])
