import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from photo_classifier.backend import cache_model_key
from photo_classifier.batch import run_batch
from photo_classifier.repository import SelectionCriteria, select_for_analysis
from photo_classifier.testing import FakeBackend
from photo_core import (
    PhotoCategory,
    PhotoRecord,
    ProcessingStatus,
    get_analysis,
    upsert_photo,
)
from sqlalchemy import Connection, Engine, text

pytestmark = pytest.mark.docker

MTIME = datetime(2024, 5, 1, 12, 0, tzinfo=UTC)


def _insert(
    conn: Connection,
    tmp_path: Path,
    name: str,
    data: bytes,
    status: ProcessingStatus = ProcessingStatus.SCANNED,
    **kw: Any,
) -> PhotoRecord:
    path = tmp_path / name
    path.write_bytes(data)
    record = PhotoRecord(
        path=str(path),
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        mtime=MTIME,
        status=status,
        **kw,
    )
    record.id = upsert_photo(conn, record)
    return record


def test_analysis_saved_and_read_by_sha_and_model(
    db: Connection, engine: Engine, tmp_path: Path
) -> None:
    photo = _insert(db, tmp_path, "a.jpg", b"zdjecie-a", status=ProcessingStatus.EMBEDDED)
    backend = FakeBackend()

    summary = run_batch(engine, backend, [photo], max_items=None)
    assert summary.ok == 1

    key = cache_model_key(backend)
    saved = get_analysis(db, photo.sha256 or "", key)
    assert saved is not None
    assert saved.model == key
    assert saved.category in set(PhotoCategory)
    assert get_analysis(db, photo.sha256 or "", "inny-model@prompt-v1") is None

    status = db.execute(
        text("SELECT status FROM photos WHERE path = :path"), {"path": photo.path}
    ).scalar_one()
    assert status == ProcessingStatus.ANALYZED.value


def test_second_run_is_cache_hit_from_database(
    db: Connection, engine: Engine, tmp_path: Path
) -> None:
    photo = _insert(db, tmp_path, "b.jpg", b"zdjecie-b")
    run_batch(engine, FakeBackend(), [photo], max_items=None)

    backend = FakeBackend()
    summary = run_batch(engine, backend, [photo], max_items=None)
    assert summary.cache_hits == 1
    assert backend.call_count == 0


def test_same_sha_shares_one_cache_entry(db: Connection, engine: Engine, tmp_path: Path) -> None:
    first = _insert(db, tmp_path, "c1.jpg", b"ten-sam")
    second = _insert(db, tmp_path, "c2.jpg", b"ten-sam")
    backend = FakeBackend()
    run_batch(engine, backend, [first], max_items=None)
    summary = run_batch(engine, backend, [second], max_items=None)
    assert summary.cache_hits == 1
    assert backend.call_count == 1


def test_selector_picks_only_scanned_or_embedded(db: Connection, tmp_path: Path) -> None:
    _insert(db, tmp_path, "s.jpg", b"s", status=ProcessingStatus.SCANNED)
    _insert(db, tmp_path, "e.jpg", b"e", status=ProcessingStatus.EMBEDDED)
    _insert(db, tmp_path, "an.jpg", b"an", status=ProcessingStatus.ANALYZED)
    _insert(db, tmp_path, "er.jpg", b"er", status=ProcessingStatus.ERROR)

    picked = select_for_analysis(db, SelectionCriteria(limit=50))
    assert [Path(p.path).name for p in picked] == ["e.jpg", "s.jpg"]


def test_selector_limit_and_blur_signal(db: Connection, tmp_path: Path) -> None:
    _insert(db, tmp_path, "ostre.jpg", b"o1", sharpness=900.0, contrast=50.0)
    _insert(db, tmp_path, "rozmazane.jpg", b"o2", sharpness=5.0, contrast=50.0)
    _insert(db, tmp_path, "wa.jpg", b"o3", sharpness=900.0, contrast=50.0, origin_hints=["WA"])

    blurred = select_for_analysis(db, SelectionCriteria(sharpness_max=10.0))
    assert [Path(p.path).name for p in blurred] == ["rozmazane.jpg"]

    by_origin = select_for_analysis(db, SelectionCriteria(sharpness_max=10.0, origin_hints=["WA"]))
    assert [Path(p.path).name for p in by_origin] == ["rozmazane.jpg", "wa.jpg"]

    limited = select_for_analysis(db, SelectionCriteria(limit=2))
    assert len(limited) == 2


def test_review_analysis_with_confidence_reason_roundtrip(
    db: Connection, engine: Engine, tmp_path: Path
) -> None:
    from photo_classifier.schema import VisionResult
    from photo_core import KeepHint

    photo = _insert(db, tmp_path, "rozmyte.jpg", b"zdjecie-rozmyte")
    result = VisionResult(
        category=PhotoCategory.OTHER,
        confidence=0.9,
        keep_hint=KeepHint.KEEP,
        confidence_reason="  nieczytelny tekst, rozmycie  ",
    )
    backend = FakeBackend(result=result)

    summary = run_batch(engine, backend, [photo], max_items=None, review_threshold=0.7)
    assert summary.ok == 1

    saved = get_analysis(db, photo.sha256 or "", cache_model_key(backend))
    assert saved is not None
    assert saved.category is PhotoCategory.OTHER
    assert saved.keep_hint is KeepHint.REVIEW  # kategoria other zawsze do przeglądu
    assert saved.confidence_reason == "nieczytelny tekst, rozmycie"
    assert saved.model.endswith("@prompt-v2")
