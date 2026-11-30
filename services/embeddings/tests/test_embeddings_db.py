"""Testy z PostgreSQL (wymagają Dockera): idempotencja, lista kandydatów, wyszukiwanie."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from photo_core.enums import ProcessingStatus
from photo_core.models import EmbeddingRecord, PhotoRecord
from photo_core.repository import (
    get_embedding,
    list_photos_without_embedding,
    upsert_embedding,
    upsert_photo,
)
from photo_embeddings.fake import FakeEncoder
from photo_embeddings.search import group_similar, most_similar
from photo_embeddings.service import embed_pending, find_other_models
from PIL import Image
from sqlalchemy import Engine, text

pytestmark = pytest.mark.docker


def _add_photo(engine: Engine, path: Path, color: tuple[int, int, int]) -> int:
    Image.new("RGB", (8, 8), color).save(path)
    record = PhotoRecord(
        path=str(path),
        size_bytes=path.stat().st_size,
        mtime=datetime(2024, 1, 1, tzinfo=UTC),
        status=ProcessingStatus.SCANNED,
    )
    with engine.begin() as conn:
        return upsert_photo(conn, record)


def _embedding_count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM photo_embeddings")).scalar_one())


def test_embed_is_idempotent(db: Engine, tmp_path: Path) -> None:
    enc = FakeEncoder(model_name="fake:db", dim=6)
    for i, color in enumerate([(10, 0, 0), (0, 10, 0), (0, 0, 10)]):
        _add_photo(db, tmp_path / f"f{i}.png", color)

    first = embed_pending(db, enc, batch_size=2)
    assert first.embedded == 3
    assert _embedding_count(db) == 3

    second = embed_pending(db, enc, batch_size=2)
    assert second.candidates == 0
    assert second.embedded == 0
    assert _embedding_count(db) == 3


def test_embedded_photos_leave_the_todo_list(db: Engine, tmp_path: Path) -> None:
    enc = FakeEncoder(model_name="fake:todo", dim=4)
    pid_a = _add_photo(db, tmp_path / "a.png", (1, 2, 3))
    pid_b = _add_photo(db, tmp_path / "b.png", (4, 5, 6))

    with db.begin() as conn:
        upsert_embedding(
            conn,
            EmbeddingRecord(
                photo_id=pid_a, vector=[1.0, 0.0, 0.0, 0.0], model_name="fake:todo", dim=4
            ),
        )
    with db.connect() as conn:
        todo = [p.path for p in list_photos_without_embedding(conn, "fake:todo")]
    assert todo == [str(tmp_path / "b.png")]

    embed_pending(db, enc, batch_size=8)
    with db.connect() as conn:
        assert list_photos_without_embedding(conn, "fake:todo") == []
        assert get_embedding(conn, pid_b, "fake:todo") is not None


def test_status_becomes_embedded_only_from_scanned(db: Engine, tmp_path: Path) -> None:
    enc = FakeEncoder(model_name="fake:status", dim=4)
    _add_photo(db, tmp_path / "s.png", (7, 7, 7))
    embed_pending(db, enc, batch_size=8)
    with db.connect() as conn:
        status = conn.execute(
            text("SELECT status FROM photos WHERE path = :path"),
            {"path": str(tmp_path / "s.png")},
        ).scalar_one()
    assert status == "embedded"


def test_other_model_vectors_are_kept_apart(db: Engine, tmp_path: Path) -> None:
    pid = _add_photo(db, tmp_path / "m.png", (3, 3, 3))
    with db.begin() as conn:
        upsert_embedding(
            conn, EmbeddingRecord(photo_id=pid, vector=[1.0, 0.0], model_name="fake:old", dim=2)
        )
    with db.connect() as conn:
        assert find_other_models(conn, "fake:new") == {"fake:old": 1}

    embed_pending(db, FakeEncoder(model_name="fake:new", dim=5), batch_size=8)
    with db.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT model_name, dim FROM photo_embeddings "
                "WHERE photo_id = :pid ORDER BY model_name"
            ),
            {"pid": pid},
        ).mappings().all()
    assert [(r["model_name"], r["dim"]) for r in rows] == [("fake:new", 5), ("fake:old", 2)]


def test_most_similar_and_groups_from_database(db: Engine, tmp_path: Path) -> None:
    model = "fake:search"
    vectors = {
        "a.png": [1.0, 0.0, 0.0],
        "b.png": [0.99, 0.1, 0.0],
        "c.png": [0.0, 1.0, 0.0],
    }
    ids = {}
    for name, vec in vectors.items():
        pid = _add_photo(db, tmp_path / name, (1, 1, 1))
        ids[name] = pid
        with db.begin() as conn:
            upsert_embedding(
                conn, EmbeddingRecord(photo_id=pid, vector=vec, model_name=model, dim=3)
            )

    with db.connect() as conn:
        hits = most_similar(conn, ids["a.png"], model, k=2)
        assert [h.photo.photo_id for h in hits] == [ids["b.png"], ids["c.png"]]
        assert hits[0].score > hits[1].score

        groups = group_similar(conn, model, threshold=0.9)
        assert [[r.photo_id for r in g] for g in groups] == [[ids["a.png"], ids["b.png"]]]

        with pytest.raises(LookupError):
            most_similar(conn, ids["a.png"], "fake:other", k=1)
