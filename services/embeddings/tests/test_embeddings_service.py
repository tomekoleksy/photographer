"""Logika `embed_pending` bez bazy: repozytorium podmienione atrapami (Docker może nie działać)."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from photo_core.enums import ProcessingStatus
from photo_core.models import EmbeddingRecord, PhotoRecord
from photo_embeddings import service
from photo_embeddings.fake import FakeEncoder
from photo_embeddings.service import embed_pending, mismatch_message
from PIL import Image


class FakeEngine:
    """Atrapa `Engine`: repozytorium jest podmienione, więc połączenie nie jest używane."""

    @contextmanager
    def connect(self) -> Iterator[None]:
        yield None

    @contextmanager
    def begin(self) -> Iterator[None]:
        yield None


def _photo(
    photo_id: int, path: Path, status: ProcessingStatus = ProcessingStatus.SCANNED
) -> PhotoRecord:
    return PhotoRecord(
        id=photo_id,
        path=str(path),
        size_bytes=1,
        mtime=datetime(2024, 1, 1, tzinfo=UTC),
        status=status,
    )


def _write_png(path: Path, color: tuple[int, int, int]) -> Path:
    Image.new("RGB", (6, 6), color).save(path)
    return path


@pytest.fixture
def writes(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Rejestruje wywołania zapisu zamiast pisać do bazy."""
    log: dict[str, list[Any]] = {"embeddings": [], "status": []}
    monkeypatch.setattr(service, "upsert_embedding", lambda _c, rec: log["embeddings"].append(rec))
    monkeypatch.setattr(
        service,
        "update_status",
        lambda _c, path, status, error=None: log["status"].append((path, status)) or True,
    )
    monkeypatch.setattr(service, "find_other_models", lambda _c, _m: {})
    return log


def _set_candidates(monkeypatch: pytest.MonkeyPatch, photos: list[PhotoRecord]) -> None:
    monkeypatch.setattr(service, "list_photos_without_embedding", lambda _c, _m: list(photos))


def test_embed_writes_vectors_and_marks_scanned_as_embedded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, writes: dict[str, list[Any]]
) -> None:
    a = _write_png(tmp_path / "a.png", (10, 0, 0))
    b = _write_png(tmp_path / "b.png", (0, 10, 0))
    _set_candidates(monkeypatch, [_photo(1, a), _photo(2, b, ProcessingStatus.ANALYZED)])
    enc = FakeEncoder(dim=8)

    report = embed_pending(FakeEngine(), enc, batch_size=10)  # type: ignore[arg-type]

    assert report.candidates == 2
    assert report.embedded == 2
    assert report.failed_paths == []
    recs = writes["embeddings"]
    assert [r.photo_id for r in recs] == [1, 2]
    assert all(isinstance(r, EmbeddingRecord) for r in recs)
    assert all(r.dim == 8 and len(r.vector) == 8 for r in recs)
    assert all(r.model_name == enc.model_name for r in recs)
    # Zdjęcie `analyzed` nie może zostać cofnięte do `embedded`.
    assert writes["status"] == [(str(a), ProcessingStatus.EMBEDDED)]


def test_missing_file_is_logged_and_skipped_without_stopping_batch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    writes: dict[str, list[Any]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    good1 = _write_png(tmp_path / "g1.png", (1, 1, 1))
    missing = tmp_path / "nie_ma.png"
    good2 = _write_png(tmp_path / "g2.png", (2, 2, 2))
    _set_candidates(monkeypatch, [_photo(1, good1), _photo(2, missing), _photo(3, good2)])

    with caplog.at_level(logging.ERROR, logger="photo_embeddings.service"):
        report = embed_pending(FakeEngine(), FakeEncoder(), batch_size=2)  # type: ignore[arg-type]

    assert report.embedded == 2
    assert report.failed_paths == [str(missing)]
    assert [r.photo_id for r in writes["embeddings"]] == [1, 3]
    assert any("nie udało się wczytać" in rec.message for rec in caplog.records)


def test_failing_batch_falls_back_to_single_images(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, writes: dict[str, list[Any]]
) -> None:
    paths = [_write_png(tmp_path / f"p{i}.png", (i * 40, 0, 0)) for i in range(3)]
    _set_candidates(monkeypatch, [_photo(i + 1, p) for i, p in enumerate(paths)])

    class PoisonEncoder(FakeEncoder):
        """Batch z więcej niż jednym obrazem pada; pojedynczy obraz przechodzi, poza jednym."""

        def encode(self, images):  # type: ignore[no-untyped-def]
            if len(images) > 1:
                raise RuntimeError("batch padł")
            if images[0].getpixel((0, 0))[0] == 80:  # p2.png
                raise RuntimeError("ten obraz nie działa")
            return super().encode(images)

    report = embed_pending(FakeEngine(), PoisonEncoder(), batch_size=3)  # type: ignore[arg-type]

    assert report.embedded == 2
    assert report.failed_paths == [str(paths[2])]
    assert [r.photo_id for r in writes["embeddings"]] == [1, 2]


def test_wrong_output_shape_counts_as_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, writes: dict[str, list[Any]]
) -> None:
    p = _write_png(tmp_path / "x.png", (5, 5, 5))
    _set_candidates(monkeypatch, [_photo(1, p)])

    class WrongDim(FakeEncoder):
        def encode(self, images):  # type: ignore[no-untyped-def]
            return np.zeros((len(images), self.dim + 1), dtype=np.float32)

    report = embed_pending(FakeEngine(), WrongDim(dim=4), batch_size=1)  # type: ignore[arg-type]
    assert report.embedded == 0
    assert report.failed_paths == [str(p)]
    assert writes["embeddings"] == []


def test_no_candidates_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, writes: dict[str, list[Any]]
) -> None:
    _set_candidates(monkeypatch, [])
    report = embed_pending(FakeEngine(), FakeEncoder(), batch_size=4)  # type: ignore[arg-type]
    assert report.candidates == 0
    assert report.embedded == 0
    assert writes == {"embeddings": [], "status": []}


def test_model_change_is_reported_and_does_not_block_embedding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    writes: dict[str, list[Any]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    p = _write_png(tmp_path / "x.png", (9, 9, 9))
    _set_candidates(monkeypatch, [_photo(1, p)])
    monkeypatch.setattr(service, "find_other_models", lambda _c, _m: {"openclip:old/model": 42})
    enc = FakeEncoder(model_name="fake:new", dim=4)

    with caplog.at_level(logging.WARNING, logger="photo_embeddings.service"):
        report = embed_pending(FakeEngine(), enc, batch_size=5)  # type: ignore[arg-type]

    assert report.other_models == {"openclip:old/model": 42}
    assert report.embedded == 1
    assert writes["embeddings"][0].model_name == "fake:new"
    assert any("innym modelem" in rec.message for rec in caplog.records)


def test_invalid_batch_size_is_rejected() -> None:
    with pytest.raises(ValueError):
        embed_pending(FakeEngine(), FakeEncoder(), batch_size=0)  # type: ignore[arg-type]


def test_mismatch_message_none_without_other_models() -> None:
    assert mismatch_message("fake:a", {}) is None
    msg = mismatch_message("fake:a", {"fake:b": 3})
    assert msg is not None
    assert "fake:b (3 wektorów)" in msg
    assert "fake:a" in msg
