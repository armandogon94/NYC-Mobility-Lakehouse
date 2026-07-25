"""The PRAGMAs are actually set, and the remote thread cap is enforced.

This file mentions ``memory_limit`` on purpose. Spec conflict C2 resolved the
AC-4 invariant to "exactly one *writer*", not "exactly one *mention*": an
untested invariant is a comment. The grep that enforces AC-4 is scoped to the
library packages and excludes ``tests/``.
"""

from __future__ import annotations

import pytest

from lakehouse.session import current_settings, session


def test_pragmas_take_effect(tmp_path):
    db = tmp_path / "lake" / "nyc.duckdb"
    with session(db, profile="local", memory_limit="2GB", threads=3) as con:
        settings = current_settings(con)
    assert settings["threads"] == "3"
    # DuckDB normalises the unit; assert on the magnitude, not the spelling.
    assert settings["memory_limit"].replace(" ", "").upper().startswith("1.8")
    assert settings["preserve_insertion_order"] == "false"


def test_temp_directory_is_created(tmp_path):
    db = tmp_path / "lake" / "nyc.duckdb"
    spill = tmp_path / "spill"
    with session(db, profile="local", threads=2, temp_directory=spill):
        pass
    assert spill.is_dir()


def test_remote_profile_refuses_more_than_two_threads(tmp_path):
    with pytest.raises(ValueError, match="rate-limit dial"):
        with session(tmp_path / "x.duckdb", profile="remote", threads=8):
            pass


def test_remote_profile_defaults_to_one_thread(tmp_path):
    # Local httpfs LOAD works offline; no socket is opened by LOAD itself.
    with session(tmp_path / "x.duckdb", profile="remote") as con:
        assert current_settings(con)["threads"] == "1"


def test_in_memory_session_needs_no_path():
    with session(None, profile="local", threads=2) as con:
        assert con.execute("SELECT 42").fetchone() == (42,)


def test_connection_is_closed_on_exit(tmp_path):
    with session(tmp_path / "x.duckdb", profile="local", threads=2) as con:
        pass
    with pytest.raises(Exception, match="closed|Connection"):
        con.execute("SELECT 1")
