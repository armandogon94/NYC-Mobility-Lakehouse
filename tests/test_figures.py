"""Figure generation must fail closed and render stored uncertainty."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_figures() -> ModuleType:
    """Load the figure generator as a module."""
    path = REPO_ROOT / "scripts" / "make_figures.py"
    spec = importlib.util.spec_from_file_location("make_figures", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_missing_required_artifacts_make_the_generator_fail(monkeypatch, tmp_path):
    figures = load_figures()
    monkeypatch.setenv("REPORTS_PATH", str(tmp_path))

    assert figures.main() == 1


def test_thread_figure_calls_errorbar_for_delta_confidence_intervals(monkeypatch, tmp_path):
    figures = load_figures()
    calls: list[object] = []
    original = figures.plt.Axes.errorbar

    def record_errorbar(axis, *args, **kwargs):
        calls.append(kwargs.get("yerr"))
        return original(axis, *args, **kwargs)

    monkeypatch.setattr(figures.plt.Axes, "errorbar", record_errorbar)
    output = tmp_path / "figures"
    output.mkdir()

    path = figures.figure_threads(REPO_ROOT / "reports", output)

    assert path is not None
    assert calls and calls[0] is not None
