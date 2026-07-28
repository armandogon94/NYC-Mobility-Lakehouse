"""The committed zone dimension must match the pin in cfg/sources.yaml.

The fetch is guarded by a sha256 assertion so a republished file fails loudly
rather than silently changing every borough rollup. These tests exercise the
guard offline: the committed seed proves the happy path, and a fake ``urlopen``
proves both failure branches. Nothing here opens a socket.
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

import pytest

from cfg.schema import load_sources
from ingestion.zones import ZoneChecksumError, fetch_zone_lookup, sha256_file

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED = REPO_ROOT / "dbt" / "seeds" / "taxi_zones.csv"


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _serving(payload: bytes, calls: list[str]):
    def fake_urlopen(request, timeout=None):
        calls.append(request.full_url)
        return _FakeResponse(payload)

    return fake_urlopen


def test_committed_seed_matches_the_sha256_pinned_in_sources_yaml():
    sources = load_sources()

    assert sha256_file(SEED) == sources.zone_lookup_sha256


def test_committed_seed_matches_the_pinned_byte_length():
    sources = load_sources()

    assert SEED.stat().st_size == sources.zone_lookup_bytes


def test_committed_seed_has_the_265_zones_every_mart_join_expects():
    lines = SEED.read_text(encoding="utf-8").splitlines()

    assert len(lines) == 266, "265 zones plus one header row"
    assert lines[0] == '"LocationID","Borough","Zone","service_zone"'


def test_fetch_is_a_no_op_when_the_local_copy_already_matches(tmp_path, monkeypatch):
    sources = load_sources()
    dest = tmp_path / "taxi_zones.csv"
    dest.write_bytes(SEED.read_bytes())

    def explode(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a matching local copy must cost zero network I/O")

    monkeypatch.setattr(urllib.request, "urlopen", explode)

    assert fetch_zone_lookup(sources, dest) == dest


def test_fetch_writes_the_file_when_the_local_copy_is_absent(tmp_path, monkeypatch):
    sources = load_sources()
    dest = tmp_path / "seeds" / "taxi_zones.csv"
    calls: list[str] = []
    monkeypatch.setattr(urllib.request, "urlopen", _serving(SEED.read_bytes(), calls))

    result = fetch_zone_lookup(sources, dest)

    assert result.read_bytes() == SEED.read_bytes()
    assert calls == [sources.zone_lookup_url]
    assert list(dest.parent.glob("*.tmp")) == [], "the staging file must not survive"


def test_fetch_refetches_when_the_local_copy_has_the_wrong_digest(tmp_path, monkeypatch):
    sources = load_sources()
    dest = tmp_path / "taxi_zones.csv"
    dest.write_bytes(b"stale bytes that hash to something else\n")
    calls: list[str] = []
    monkeypatch.setattr(urllib.request, "urlopen", _serving(SEED.read_bytes(), calls))

    fetch_zone_lookup(sources, dest)

    assert calls == [sources.zone_lookup_url]
    assert sha256_file(dest) == sources.zone_lookup_sha256


def test_a_republished_file_of_a_different_length_raises(tmp_path, monkeypatch):
    sources = load_sources()
    monkeypatch.setattr(urllib.request, "urlopen", _serving(SEED.read_bytes() + b"266,X\n", []))

    with pytest.raises(ZoneChecksumError, match="byte length changed"):
        fetch_zone_lookup(sources, tmp_path / "taxi_zones.csv")


def test_a_republished_file_of_the_same_length_but_different_content_raises(tmp_path, monkeypatch):
    sources = load_sources()
    tampered = bytearray(SEED.read_bytes())
    tampered[-2] = tampered[-2] ^ 0x20  # same length, one flipped bit
    monkeypatch.setattr(urllib.request, "urlopen", _serving(bytes(tampered), []))

    with pytest.raises(ZoneChecksumError, match="sha256 changed"):
        fetch_zone_lookup(sources, tmp_path / "taxi_zones.csv")


def test_a_failed_assertion_leaves_no_partial_file_behind(tmp_path, monkeypatch):
    sources = load_sources()
    dest = tmp_path / "taxi_zones.csv"
    monkeypatch.setattr(urllib.request, "urlopen", _serving(b"short", []))

    with pytest.raises(ZoneChecksumError):
        fetch_zone_lookup(sources, dest)

    assert not dest.exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_sha256_file_hashes_content_larger_than_one_chunk(tmp_path):
    import hashlib

    payload = b"x" * ((1 << 20) + 17)
    path = tmp_path / "big.bin"
    path.write_bytes(payload)

    assert sha256_file(path) == hashlib.sha256(payload).hexdigest()
