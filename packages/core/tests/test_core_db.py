from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from photo_core import (
    EmbeddingRecord,
    KeepHint,
    PhotoAnalysis,
    PhotoCategory,
    PhotoRecord,
    ProcessingStatus,
    apply_migrations,
    get_analysis,
    get_embedding,
    get_photo_by_path,
    get_photos_by_sha256,
    list_analyses_for_photos,
    list_migrations,
    list_photos_by_status,
    list_photos_without_embedding,
    list_sha256_groups,
    update_status,
    upsert_analysis,
    upsert_embedding,
    upsert_photo,
)
from photo_core.db import connect, make_engine, transaction
from photo_core.migrate import _alembic_config
from photo_core.tables import metadata
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.docker

REV_001 = "001_init"
REV_002 = "002_analysis_confidence_reason"
REV_003 = "003_assets"
REV_004 = "004_content_hash_and_missing"
SHA_A = "a" * 64
SHA_B = "b" * 64
MTIME = datetime(2024, 5, 1, 12, 0, tzinfo=UTC)


def _photo(path: str, sha256: str | None = None, **kw: Any) -> PhotoRecord:
    data: dict[str, Any] = {"size_bytes": 100, "mtime": MTIME}
    data.update(kw)
    return PhotoRecord(path=path, sha256=sha256, **data)


def _count(conn: Connection, table: str) -> int:
    return int(conn.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one())


def _revision(conn: Connection) -> str:
    return str(conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one())


def _table_exists(conn: Connection, table: str) -> bool:
    return bool(conn.exec_driver_sql("SELECT to_regclass(%s) IS NOT NULL", (table,)).scalar_one())


def _check_violation(exc: IntegrityError) -> bool:
    return isinstance(exc.orig, psycopg.errors.CheckViolation)


# --- migracje ---------------------------------------------------------------


def test_list_migrations_names_revisions() -> None:
    assert list_migrations() == [REV_001, REV_002, REV_003, REV_004]


def test_migrations_on_empty_database(raw_conn: Connection, engine: Engine) -> None:
    first = apply_migrations(engine)
    second = apply_migrations(engine)

    assert first == [REV_001, REV_002, REV_003, REV_004]
    assert second == []
    assert _revision(raw_conn) == REV_004
    for table in ("photos", "photo_embeddings", "photo_analysis"):
        assert _count(raw_conn, table) == 0


def test_metadata_matches_migrated_schema(db: Connection) -> None:
    # tables.py (SQLAlchemy) i rewizje Alembic muszą opisywać ten sam schemat
    assert compare_metadata(MigrationContext.configure(db), metadata) == []


def test_upgrade_to_001_then_apply_adds_002_and_keeps_rows(
    raw_conn: Connection, engine: Engine
) -> None:
    # Baza sprzed 002: tylko 001, z wierszem analizy bez nowej kolumny.
    with engine.begin() as conn:
        command.upgrade(_alembic_config(conn), REV_001)
    pid = upsert_photo(raw_conn, _photo("/z/stary.jpg", SHA_A))
    raw_conn.exec_driver_sql(
        "INSERT INTO photo_analysis (photo_id, sha256, model, category, confidence, "
        "keep_hint, analyzed_at) VALUES (%s, %s, 'llava:13b@prompt-v1', 'receipt', 0.8, "
        "'keep', %s)",
        (pid, SHA_A, MTIME),
    )

    applied = apply_migrations(engine)

    assert applied == [REV_002, REV_003, REV_004]
    got = get_analysis(raw_conn, SHA_A, "llava:13b@prompt-v1")
    assert got is not None
    assert got.confidence_reason is None
    assert _count(raw_conn, "photo_analysis") == 1


def test_legacy_schema_migrations_database_is_stamped_not_recreated(
    raw_conn: Connection, engine: Engine
) -> None:
    # Stara baza: tabele z dawnego runnera SQL, schema_migrations z obiema nazwami,
    # brak alembic_version.
    with engine.begin() as conn:
        command.upgrade(_alembic_config(conn), REV_002)
    pid = upsert_photo(raw_conn, _photo("/z/legacy.jpg", SHA_A))
    upsert_analysis(raw_conn, _analysis(confidence_reason="stare"), pid)
    raw_conn.exec_driver_sql("DROP TABLE alembic_version")
    raw_conn.exec_driver_sql(
        "CREATE TABLE schema_migrations (name TEXT PRIMARY KEY, "
        "applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    raw_conn.exec_driver_sql(
        "INSERT INTO schema_migrations (name) VALUES ('001_init.sql'), "
        "('002_analysis_confidence_reason.sql')"
    )

    applied = apply_migrations(engine)

    assert applied == [REV_003, REV_004]  # stamp na 002 nie jest liczony, stosowane są tylko nowsze
    assert _revision(raw_conn) == REV_004
    assert _count(raw_conn, "photos") == 1
    assert _count(raw_conn, "photo_analysis") == 1
    got = get_analysis(raw_conn, SHA_A, "llava:13b@prompt-v1")
    assert got is not None and got.confidence_reason == "stare"
    # stara tabela zostaje nietknięta (nie jest już zapisywana)
    assert _count(raw_conn, "schema_migrations") == 2


def test_legacy_database_with_only_001_gets_002_applied(
    raw_conn: Connection, engine: Engine
) -> None:
    with engine.begin() as conn:
        command.upgrade(_alembic_config(conn), REV_002)
    # Symulacja bazy, w której zastosowano tylko 001 (bez kolumny confidence_reason).
    raw_conn.exec_driver_sql("DROP TABLE alembic_version")
    raw_conn.exec_driver_sql("ALTER TABLE photo_analysis DROP COLUMN confidence_reason")
    raw_conn.exec_driver_sql(
        "CREATE TABLE schema_migrations (name TEXT PRIMARY KEY, "
        "applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    raw_conn.exec_driver_sql("INSERT INTO schema_migrations (name) VALUES ('001_init.sql')")

    applied = apply_migrations(engine)

    assert applied == [REV_002, REV_003, REV_004]
    assert _revision(raw_conn) == REV_004
    # schemat i rewizja są spójne: nowa kolumna istnieje, a stare dane nie zniknęły
    assert _revision(raw_conn) == REV_004


def test_concurrent_migrations_serialize_on_lock(raw_conn: Connection, pg_url: str) -> None:
    engines = [make_engine(pg_url), make_engine(pg_url)]
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(apply_migrations, engines))
    finally:
        for eng in engines:
            eng.dispose()

    # Jeden proces stosuje wszystko, drugi widzi gotową bazę i nic nie robi.
    assert sorted(results, key=len) == [[], [REV_001, REV_002, REV_003, REV_004]]
    assert _revision(raw_conn) == REV_004


def test_apply_migrations_inside_transaction_commits_with_caller(
    raw_conn: Connection, pg_url: str
) -> None:
    with transaction(pg_url) as conn:
        assert apply_migrations(conn) == [REV_001, REV_002, REV_003, REV_004]
    with transaction(pg_url) as conn:
        assert _revision(conn) == REV_004


def test_apply_migrations_rolls_back_all_on_error(raw_conn: Connection, pg_url: str) -> None:
    with pytest.raises(RuntimeError), transaction(pg_url) as conn:
        apply_migrations(conn)
        raise RuntimeError("awaria po migracjach")

    assert not _table_exists(raw_conn, "photos")
    assert not _table_exists(raw_conn, "alembic_version")


def test_apply_migrations_rejects_autocommit_connection(raw_conn: Connection) -> None:
    with pytest.raises(ValueError, match="wymaga transakcji"):
        apply_migrations(raw_conn)


# --- połączenie -------------------------------------------------------------


def test_connect_autocommits_each_statement(raw_conn: Connection, pg_url: str) -> None:
    apply_migrations(make_engine(pg_url))
    upsert_photo(raw_conn, _photo("/z/auto.jpg", SHA_A))

    with connect(pg_url) as other:
        assert get_photo_by_path(other, "/z/auto.jpg") is not None


def test_transaction_rolls_back_on_error(raw_conn: Connection, pg_url: str) -> None:
    apply_migrations(make_engine(pg_url))

    with pytest.raises(RuntimeError), transaction(pg_url) as conn:
        upsert_photo(conn, _photo("/z/tx.jpg", SHA_A))
        raise RuntimeError("przerwanie")

    assert get_photo_by_path(raw_conn, "/z/tx.jpg") is None


# --- photos: upsert ---------------------------------------------------------


def test_upsert_photo_does_not_duplicate(db: Connection) -> None:
    rec = _photo("/zdjecia/a.jpg", SHA_A, width=10, height=20, origin_hints=["WA"])

    first_id = upsert_photo(db, rec)
    second_id = upsert_photo(db, rec)

    assert first_id == second_id
    assert _count(db, "photos") == 1


def test_upsert_photo_overwrites_fields(db: Connection) -> None:
    upsert_photo(db, _photo("/zdjecia/a.jpg", SHA_A))
    upsert_photo(db, _photo("/zdjecia/a.jpg", SHA_B, size_bytes=999, is_animated=True))

    got = get_photo_by_path(db, "/zdjecia/a.jpg")
    assert got is not None
    assert got.sha256 == SHA_B
    assert got.size_bytes == 999
    assert got.is_animated is True
    assert got.mtime == MTIME
    assert got.origin_hints == []
    assert _count(db, "photos") == 1


def test_photo_roundtrip_preserves_values(db: Connection) -> None:
    rec = _photo(
        "/zdjecia/b.png",
        SHA_A,
        phash="ffff0000aaaa5555",
        dhash="0123456789abcdef",
        width=640,
        height=480,
        brightness=120.5,
        contrast=33.0,
        sharpness=410.25,
        origin_hints=["WA", "no_exif"],
        status=ProcessingStatus.SCANNED,
    )
    pid = upsert_photo(db, rec)

    got = get_photo_by_path(db, "/zdjecia/b.png")
    assert got is not None
    assert got.id == pid
    assert got.phash == "ffff0000aaaa5555"
    assert got.origin_hints == ["WA", "no_exif"]
    assert got.sharpness == pytest.approx(410.25)
    assert got.created_at is not None and got.updated_at is not None


def test_get_photo_by_path_missing_returns_none(db: Connection) -> None:
    assert get_photo_by_path(db, "/nie/ma.jpg") is None


# --- photos: odczyty --------------------------------------------------------


def test_list_sha256_groups_returns_only_duplicates(db: Connection) -> None:
    upsert_photo(db, _photo("/z/1.jpg", SHA_A))
    upsert_photo(db, _photo("/z/2.jpg", SHA_A))
    upsert_photo(db, _photo("/z/3.jpg", SHA_B))  # unikat
    upsert_photo(db, _photo("/z/4.jpg", None))  # brak hasha, nie tworzy grupy

    groups = list_sha256_groups(db)

    assert len(groups) == 1
    assert groups[0].sha256 == SHA_A
    assert groups[0].paths == ["/z/1.jpg", "/z/2.jpg"]
    assert groups[0].size_bytes == 100


def test_get_photos_by_sha256(db: Connection) -> None:
    upsert_photo(db, _photo("/z/2.jpg", SHA_A))
    upsert_photo(db, _photo("/z/1.jpg", SHA_A))

    photos = get_photos_by_sha256(db, SHA_A)

    assert [p.path for p in photos] == ["/z/1.jpg", "/z/2.jpg"]


def test_list_by_status_and_update_status(db: Connection) -> None:
    upsert_photo(db, _photo("/z/ok.jpg", SHA_A))
    upsert_photo(db, _photo("/z/bad.jpg"))

    assert update_status(db, "/z/bad.jpg", ProcessingStatus.ERROR, "uszkodzony JPEG")
    assert not update_status(db, "/z/brak.jpg", ProcessingStatus.ERROR)

    errors = list_photos_by_status(db, ProcessingStatus.ERROR)
    scanned = list_photos_by_status(db, ProcessingStatus.SCANNED)

    assert [p.path for p in errors] == ["/z/bad.jpg"]
    assert errors[0].error == "uszkodzony JPEG"
    assert [p.path for p in scanned] == ["/z/ok.jpg"]


def test_status_check_constraint_rejects_unknown(db: Connection) -> None:
    with pytest.raises(IntegrityError) as exc:
        db.exec_driver_sql(
            "INSERT INTO photos (path, size_bytes, mtime, status) VALUES ('/x', 1, now(), 'zle')"
        )
    assert _check_violation(exc.value)


# --- embeddingi -------------------------------------------------------------


def test_embedding_upsert_is_idempotent(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/e.jpg", SHA_A))
    rec = EmbeddingRecord(photo_id=pid, vector=[0.5, -1.25, 3.0], model_name="m1", dim=3)

    upsert_embedding(db, rec)
    upsert_embedding(db, rec)

    assert _count(db, "photo_embeddings") == 1
    got = get_embedding(db, pid, "m1")
    assert got is not None
    assert got.vector == [0.5, -1.25, 3.0]
    assert got.dim == 3


def test_embedding_update_replaces_vector(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/e.jpg", SHA_A))
    upsert_embedding(db, EmbeddingRecord(photo_id=pid, vector=[1.0], model_name="m1", dim=1))
    upsert_embedding(db, EmbeddingRecord(photo_id=pid, vector=[2.0, 3.0], model_name="m1", dim=2))

    got = get_embedding(db, pid, "m1")
    assert got is not None
    assert got.vector == [2.0, 3.0]
    assert _count(db, "photo_embeddings") == 1


def test_embedding_per_model_is_separate_row(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/e.jpg", SHA_A))
    upsert_embedding(db, EmbeddingRecord(photo_id=pid, vector=[1.0], model_name="m1", dim=1))
    upsert_embedding(db, EmbeddingRecord(photo_id=pid, vector=[1.0], model_name="m2", dim=1))

    assert _count(db, "photo_embeddings") == 2


def test_list_photos_without_embedding(db: Connection) -> None:
    done = upsert_photo(db, _photo("/z/done.jpg", SHA_A))
    upsert_photo(db, _photo("/z/todo.jpg", SHA_B))
    upsert_embedding(db, EmbeddingRecord(photo_id=done, vector=[1.0], model_name="m1", dim=1))

    todo = list_photos_without_embedding(db, "m1")

    assert [p.path for p in todo] == ["/z/todo.jpg"]


def test_embedding_dim_check_constraint(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/e.jpg", SHA_A))
    with pytest.raises(IntegrityError) as exc:
        db.exec_driver_sql(
            "INSERT INTO photo_embeddings (photo_id, model_name, dim, vector) "
            "VALUES (%s, 'm1', 3, '{1,2}')",
            (pid,),
        )
    assert _check_violation(exc.value)


# --- analizy (cache po sha256) ----------------------------------------------


def _analysis(**kw: Any) -> PhotoAnalysis:
    data: dict[str, Any] = {
        "sha256": SHA_A,
        "model": "llava:13b@prompt-v1",
        "category": PhotoCategory.RECEIPT,
        "confidence": 0.8,
        "keep_hint": KeepHint.KEEP,
        "summary": "paragon z sklepu",
        "tags": ["paragon", "zakupy"],
        "ocr_excerpt": "SUMA 12,30",
        "analyzed_at": MTIME,
    }
    data.update(kw)
    return PhotoAnalysis(**data)


def test_analysis_upsert_and_cache_lookup(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/p.jpg", SHA_A))

    upsert_analysis(db, _analysis(), pid)
    upsert_analysis(db, _analysis(confidence=0.95), pid)

    assert _count(db, "photo_analysis") == 1
    got = get_analysis(db, SHA_A, "llava:13b@prompt-v1")
    assert got is not None
    assert got.confidence == pytest.approx(0.95)
    assert got.category is PhotoCategory.RECEIPT
    assert got.tags == ["paragon", "zakupy"]
    assert got.ocr_excerpt == "SUMA 12,30"


def test_analysis_confidence_reason_roundtrip(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/p.jpg", SHA_A))

    upsert_analysis(db, _analysis(confidence_reason="logo sklepu, suma widoczna"), pid)

    got = get_analysis(db, SHA_A, "llava:13b@prompt-v1")
    assert got is not None
    assert got.confidence_reason == "logo sklepu, suma widoczna"


def test_analysis_upsert_overwrites_confidence_reason(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/p.jpg", SHA_A))
    upsert_analysis(db, _analysis(confidence_reason="pierwsze"), pid)

    upsert_analysis(db, _analysis(confidence_reason=None), pid)
    got = get_analysis(db, SHA_A, "llava:13b@prompt-v1")
    assert got is not None and got.confidence_reason is None

    upsert_analysis(db, _analysis(confidence_reason="drugie"), pid)
    got = get_analysis(db, SHA_A, "llava:13b@prompt-v1")
    assert got is not None and got.confidence_reason == "drugie"
    assert _count(db, "photo_analysis") == 1


def test_confidence_reason_db_check_rejects_too_long(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/p.jpg", SHA_A))
    with pytest.raises(IntegrityError) as exc:
        db.exec_driver_sql(
            "INSERT INTO photo_analysis (photo_id, sha256, model, category, confidence, "
            "keep_hint, analyzed_at, confidence_reason) "
            "VALUES (%s, %s, 'm', 'other', 0.5, 'review', now(), %s)",
            (pid, SHA_A, "x" * 301),
        )
    assert _check_violation(exc.value)


def test_list_analyses_for_photos_maps_duplicates_and_filters_model(db: Connection) -> None:
    p1 = upsert_photo(db, _photo("/z/1.jpg", SHA_A))
    p2 = upsert_photo(db, _photo("/z/2.jpg", SHA_A))  # ten sam plik, inna ścieżka
    p3 = upsert_photo(db, _photo("/z/3.jpg", SHA_B))  # bez analizy
    upsert_analysis(db, _analysis(confidence_reason="paragon"), p1)
    upsert_analysis(db, _analysis(model="inny@prompt-v1"), p1)

    got = list_analyses_for_photos(db, [p1, p2, p3], "llava:13b@prompt-v1")

    assert set(got) == {p1, p2}
    assert got[p1].confidence_reason == "paragon"
    assert got[p2].confidence_reason == "paragon"
    assert got[p2].category is PhotoCategory.RECEIPT


def test_list_analyses_for_photos_empty_input(db: Connection) -> None:
    assert list_analyses_for_photos(db, [], "llava:13b@prompt-v1") == {}


def test_analysis_cache_miss_for_other_model(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/p.jpg", SHA_A))
    upsert_analysis(db, _analysis(), pid)

    assert get_analysis(db, SHA_A, "inny-model") is None
    assert get_analysis(db, SHA_B, "llava:13b@prompt-v1") is None


def test_analysis_unique_per_sha_and_model_for_duplicates(db: Connection) -> None:
    # Dwa pliki o tym samym sha256 współdzielą jeden wpis cache.
    p1 = upsert_photo(db, _photo("/z/1.jpg", SHA_A))
    p2 = upsert_photo(db, _photo("/z/2.jpg", SHA_A))
    upsert_analysis(db, _analysis(), p1)
    upsert_analysis(db, _analysis(), p2)

    assert _count(db, "photo_analysis") == 1


# --- kaskada ----------------------------------------------------------------


def test_delete_photo_cascades_to_embeddings_and_analysis(db: Connection) -> None:
    pid = upsert_photo(db, _photo("/z/c.jpg", SHA_A))
    upsert_embedding(db, EmbeddingRecord(photo_id=pid, vector=[1.0], model_name="m1", dim=1))
    upsert_analysis(db, _analysis(), pid)
    assert _count(db, "photo_embeddings") == 1
    assert _count(db, "photo_analysis") == 1

    db.exec_driver_sql("DELETE FROM photos WHERE id = %s", (pid,))

    assert _count(db, "photo_embeddings") == 0
    assert _count(db, "photo_analysis") == 0
