"""Zapytania na prawdziwej tabeli `photos` po migracji core (testcontainers PostgreSQL)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from photo_core import PhotoRecord, ProcessingStatus, upsert_photo
from photo_quarantine import cli
from photo_quarantine.analysis import Thresholds, analyze
from photo_quarantine.records import load_active_records

pytestmark = pytest.mark.docker

H0 = "0000000000000000"
H5 = "000000000000001f"
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_E = "e" * 64


def _record(path: str, **fields: Any) -> PhotoRecord:
    base: dict[str, Any] = {
        "path": path,
        "size_bytes": 10,
        "mtime": datetime(2024, 1, 1, tzinfo=UTC),
        "status": ProcessingStatus.SCANNED,
    }
    base.update(fields)
    return PhotoRecord(**base)


@pytest.fixture
def seeded(db: Any) -> Any:
    """Cztery rekordy: dwa identyczne sha256, bliski pHash, rekord `error` z sha256 bez phash."""
    root = "/photos/2024"
    upsert_photo(db, _record(f"{root}/a.jpg", sha256=SHA_A, phash=H0, contrast=50, sharpness=200))
    upsert_photo(
        db,
        _record(
            f"{root}/copy/a_copy.jpg",
            sha256=SHA_A,
            phash=H0,
            mtime=datetime(2024, 2, 1, tzinfo=UTC),
            contrast=50,
            sharpness=200,
        ),
    )
    upsert_photo(db, _record(f"{root}/near.jpg", sha256=SHA_B, phash=H5, is_animated=True))
    upsert_photo(
        db,
        _record(
            f"{root}/broken.jpg",
            sha256=SHA_E,
            phash=None,
            status=ProcessingStatus.ERROR,
            error="truncated",
        ),
    )
    return db


def test_load_active_records_excludes_error_status(seeded):
    records = load_active_records(seeded)
    paths = [str(r.path) for r in records]
    assert paths == sorted(paths)
    assert all(not p.endswith("broken.jpg") for p in paths)
    assert len(records) == 3


def test_groups_and_pairs_from_real_table(seeded):
    records = load_active_records(seeded)
    result = analyze(records, Thresholds(phash_max_distance=10))

    assert len(result.sha_groups) == 1
    assert {str(r.path).rsplit("/", 1)[-1] for r in result.sha_groups[0]} == {"a.jpg", "a_copy.jpg"}
    pair_names = {
        frozenset((str(p.left.path).rsplit("/", 1)[-1], str(p.right.path).rsplit("/", 1)[-1]))
        for p in result.pairs
    }
    # Identyczne sha256 nie tworzą pary pHash; bliski near.jpg tworzy pary z obiema kopiami.
    assert frozenset(("a.jpg", "a_copy.jpg")) not in pair_names
    assert frozenset(("a.jpg", "near.jpg")) in pair_names
    assert frozenset(("a_copy.jpg", "near.jpg")) in pair_names


def test_report_cli_reads_database(seeded, pg_url, monkeypatch, capsys):
    monkeypatch.setenv("PHOTO_DB_URL", pg_url)
    assert cli.main(["report", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["duplicates_sha256"]) == 1
    assert data["candidates"]["animated"][0]["path"] == "/photos/2024/near.jpg"
