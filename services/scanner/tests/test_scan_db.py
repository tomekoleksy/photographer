"""Testy skanera z prawdziwą bazą PostgreSQL (wymagają Dockera: `uv run pytest -m docker`)."""

from __future__ import annotations

import pytest
from helpers import base_image
from photo_core import get_photo_by_path
from photo_scanner import analysis
from photo_scanner.scan import CoreStore, scan_directory
from sqlalchemy import Connection, text

pytestmark = pytest.mark.docker


def _count(conn: Connection) -> int:
    return conn.execute(text("SELECT count(*) FROM photos")).scalar_one()


def test_second_run_keeps_row_count_and_does_not_rehash(
    db, photos_dir, make_jpeg, make_gif, monkeypatch
):
    make_jpeg(photos_dir / "a.jpg", base_image())
    make_jpeg(photos_dir / "dup.jpg", base_image())
    make_gif(photos_dir / "anim.gif")

    calls: list[str] = []
    real = analysis.sha256_file

    def counting(path):
        calls.append(path.name)
        return real(path)

    monkeypatch.setattr(analysis, "sha256_file", counting)

    first = scan_directory(photos_dir, CoreStore(db))
    assert first.processed == 3
    assert _count(db) == 3
    assert sorted(calls) == ["a.jpg", "anim.gif", "dup.jpg"]

    calls.clear()
    second = scan_directory(photos_dir, CoreStore(db))

    assert second.processed == 0 and second.skipped == 3
    assert _count(db) == 3
    assert calls == []


def test_record_is_stored_with_hashes_and_utc_mtime(db, photos_dir, make_jpeg):
    path = make_jpeg(photos_dir / "a.jpg", base_image())
    scan_directory(photos_dir, CoreStore(db))

    rec = get_photo_by_path(db, str(path.resolve()))
    assert rec is not None
    assert rec.sha256 and rec.phash and rec.dhash
    assert rec.mtime.tzinfo is not None
    assert (rec.width, rec.height) == (640, 480)
