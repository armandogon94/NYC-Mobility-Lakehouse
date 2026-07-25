"""Shared fixtures, plus the offline guarantee.

The socket guard is an autouse fixture rather than a promise in a README: any
non-localhost ``connect()`` raises and fails the test. AC-2 requires that CI
never reaches ``d37ci6vzurychx.cloudfront.net``, and a policy that is not
executable is a policy that erodes.

The guard covers Python-level sockets (``urllib``, ``requests``). DuckDB's httpfs
extension uses its own HTTP client and is *not* caught here, which is why CI also
greps for the upstream hostname in any CI-scoped code path.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = REPO_ROOT / "data" / "sample"
_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "0.0.0.0"}  # noqa: S104


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that opens a non-localhost socket."""
    real = socket.socket.connect

    def guarded(self: socket.socket, address: object, *args: object, **kwargs: object) -> object:
        host = address[0] if isinstance(address, tuple) else str(address)
        if str(host) not in _LOCAL_HOSTS:
            raise RuntimeError(f"blocked network call to {host!r} — tests must run offline")
        return real(self, address, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture
def sample_dir() -> Path:
    """Path to the committed 3,000-row fixture."""
    return SAMPLE_DIR


@pytest.fixture
def lake_root(tmp_path: Path) -> Path:
    """An empty lake root inside the test's temp directory."""
    root = tmp_path / "lake"
    # exist_ok: the `con` fixture may have created it already by opening the
    # catalogue inside it. Fixture ordering must not decide whether a test runs.
    root.mkdir(exist_ok=True)
    return root


@pytest.fixture
def con(tmp_path: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    """A local DuckDB connection with the repo's DDL already applied."""
    from lakehouse.session import session

    db = tmp_path / "lake" / "nyc.duckdb"
    with session(db, profile="local", memory_limit="2GB", threads=2) as connection:
        for path in sorted((REPO_ROOT / "sql" / "ddl").glob("*.sql")):
            connection.execute(path.read_text(encoding="utf-8"))
        yield connection
