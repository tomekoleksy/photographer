"""Warstwa dostępu do bazy na SQLAlchemy Core: idempotentne zapisy (upsert) i odczyty.

Funkcje przyjmują `sqlalchemy.Connection`:
- z `connect()` (AUTOCOMMIT): pojedyncza instrukcja jest zatwierdzana od razu,
- z `transaction()` albo `engine.begin()`: wiele zapisów naraz, zatwierdzane na końcu bloku.

ZŁAMANIE względem wersji 1.x: wcześniej funkcje przyjmowały `psycopg.Connection`. Sygnatury
(nazwy, argumenty, zwracane typy) pozostają te same, zmienił się tylko typ połączenia.

Semantyka upsertu: ponowny zapis tego samego klucza (`photos.path`,
`photo_embeddings(photo_id, model_name)`, `photo_analysis(sha256, model)`) aktualizuje
wiersz zamiast tworzyć duplikat. Zapis nadpisuje wszystkie pola przekazanego modelu,
więc wywołujący musi przekazywać pełny rekord (np. `status` też).
"""

from collections.abc import Sequence

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Connection,
    RowMapping,
    Select,
    and_,
    any_,
    func,
    literal,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert

from photo_core.enums import ProcessingStatus
from photo_core.models import DuplicateGroup, EmbeddingRecord, PhotoAnalysis, PhotoRecord
from photo_core.tables import photo_analysis, photo_embeddings, photos

_PHOTO_COLUMNS = (
    "path",
    "sha256",
    "phash",
    "dhash",
    "size_bytes",
    "mtime",
    "width",
    "height",
    "is_animated",
    "brightness",
    "contrast",
    "sharpness",
    "origin_hints",
    "status",
    "error",
)

_ANALYSIS_FIELDS = (
    photo_analysis.c.sha256,
    photo_analysis.c.model,
    photo_analysis.c.category,
    photo_analysis.c.confidence,
    photo_analysis.c.confidence_reason,
    photo_analysis.c.keep_hint,
    photo_analysis.c.summary,
    photo_analysis.c.tags,
    photo_analysis.c.ocr_excerpt,
    photo_analysis.c.analyzed_at,
)


def _photos(conn: Connection, stmt: Select) -> list[PhotoRecord]:
    return [PhotoRecord.model_validate(dict(row)) for row in conn.execute(stmt).mappings()]


def upsert_photo(conn: Connection, record: PhotoRecord) -> int:
    """Zapisuje rekord zdjęcia po `path`. Zwraca `id` (stabilny między zapisami)."""
    values = record.model_dump(include=set(_PHOTO_COLUMNS))
    values["status"] = record.status.value
    insert = pg_insert(photos).values(values)
    stmt = insert.on_conflict_do_update(
        index_elements=[photos.c.path],
        set_={
            **{c: insert.excluded[c] for c in _PHOTO_COLUMNS if c != "path"},
            "updated_at": func.now(),
        },
    ).returning(photos.c.id)
    return int(conn.execute(stmt).scalar_one())


def get_photo_by_path(conn: Connection, path: str) -> PhotoRecord | None:
    row: RowMapping | None = (
        conn.execute(select(photos).where(photos.c.path == path)).mappings().first()
    )
    return PhotoRecord.model_validate(dict(row)) if row else None


def get_photos_by_sha256(conn: Connection, sha256: str) -> list[PhotoRecord]:
    return _photos(conn, select(photos).where(photos.c.sha256 == sha256).order_by(photos.c.path))


def list_photos_by_status(conn: Connection, status: ProcessingStatus) -> list[PhotoRecord]:
    return _photos(
        conn,
        select(photos).where(photos.c.status == status.value).order_by(photos.c.path),
    )


def update_status(
    conn: Connection, path: str, status: ProcessingStatus, error: str | None = None
) -> bool:
    """Zmienia tylko status (i błąd) rekordu. Zwraca `False`, gdy ścieżki nie ma w bazie."""
    result = conn.execute(
        update(photos)
        .where(photos.c.path == path)
        .values(status=status.value, error=error, updated_at=func.now())
    )
    return result.rowcount == 1


def list_sha256_groups(conn: Connection) -> list[DuplicateGroup]:
    """Grupy identycznych plików: wszystkie zdjęcia, których `sha256` występuje ponad raz."""
    duplicated = (
        select(photos.c.sha256)
        .where(photos.c.sha256.is_not(None))
        .group_by(photos.c.sha256)
        .having(func.count() > 1)
    )
    rows = _photos(
        conn,
        select(photos)
        .where(photos.c.sha256.in_(duplicated))
        .order_by(photos.c.sha256, photos.c.path),
    )
    groups: dict[str, list[PhotoRecord]] = {}
    for photo in rows:
        assert photo.sha256 is not None  # filtr WHERE sha256 IN (...) to gwarantuje
        groups.setdefault(photo.sha256, []).append(photo)
    return [
        DuplicateGroup(sha256=sha, size_bytes=members[0].size_bytes, photos=members)
        for sha, members in groups.items()
    ]


def upsert_embedding(conn: Connection, record: EmbeddingRecord) -> None:
    """Zapisuje wektor dla pary `(photo_id, model_name)`. Zmiana modelu = nowy wiersz."""
    insert = pg_insert(photo_embeddings).values(
        photo_id=record.photo_id,
        model_name=record.model_name,
        dim=record.dim,
        vector=record.vector,
    )
    stmt = insert.on_conflict_do_update(
        index_elements=["photo_id", "model_name"],
        set_={
            "dim": insert.excluded.dim,
            "vector": insert.excluded.vector,
            "created_at": func.now(),
        },
    )
    conn.execute(stmt)


def get_embedding(conn: Connection, photo_id: int, model_name: str) -> EmbeddingRecord | None:
    row = (
        conn.execute(
            select(photo_embeddings).where(
                photo_embeddings.c.photo_id == photo_id,
                photo_embeddings.c.model_name == model_name,
            )
        )
        .mappings()
        .first()
    )
    return EmbeddingRecord.model_validate(dict(row)) if row else None


def list_photos_without_embedding(conn: Connection, model_name: str) -> list[PhotoRecord]:
    """Zdjęcia, dla których nie ma jeszcze wektora z modelu `model_name` (kandydaci do T4)."""
    has_embedding = (
        select(photo_embeddings.c.photo_id)
        .where(
            photo_embeddings.c.photo_id == photos.c.id,
            photo_embeddings.c.model_name == model_name,
        )
        .exists()
    )
    return _photos(conn, select(photos).where(~has_embedding).order_by(photos.c.path))


def upsert_analysis(conn: Connection, analysis: PhotoAnalysis, photo_id: int) -> None:
    """Zapisuje wynik analizy. Klucz cache to `(sha256, model)`.

    `photo_id` wskazuje zdjęcie, dla którego analiza została wykonana. Przy ponownym
    zapisie tego samego `(sha256, model)` wskaźnik przechodzi na nowe `photo_id`.
    Usunięcie tego zdjęcia kasuje też wiersz analizy (ON DELETE CASCADE).
    """
    insert = pg_insert(photo_analysis).values(
        photo_id=photo_id,
        sha256=analysis.sha256,
        model=analysis.model,
        category=analysis.category.value,
        confidence=analysis.confidence,
        confidence_reason=analysis.confidence_reason,
        keep_hint=analysis.keep_hint.value,
        summary=analysis.summary,
        tags=analysis.tags,
        ocr_excerpt=analysis.ocr_excerpt,
        analyzed_at=analysis.analyzed_at,
    )
    stmt = insert.on_conflict_do_update(
        index_elements=["sha256", "model"],
        set_={
            "photo_id": insert.excluded.photo_id,
            "category": insert.excluded.category,
            "confidence": insert.excluded.confidence,
            "confidence_reason": insert.excluded.confidence_reason,
            "keep_hint": insert.excluded.keep_hint,
            "summary": insert.excluded.summary,
            "tags": insert.excluded.tags,
            "ocr_excerpt": insert.excluded.ocr_excerpt,
            "analyzed_at": insert.excluded.analyzed_at,
        },
    )
    conn.execute(stmt)


def get_analysis(conn: Connection, sha256: str, model: str) -> PhotoAnalysis | None:
    """Odczyt z cache po `(sha256, model)`; służy do pomijania ponownej analizy."""
    row = (
        conn.execute(
            select(*_ANALYSIS_FIELDS).where(
                photo_analysis.c.sha256 == sha256,
                photo_analysis.c.model == model,
            )
        )
        .mappings()
        .first()
    )
    return PhotoAnalysis.model_validate(dict(row)) if row else None


def list_analyses_for_photos(
    conn: Connection, photo_ids: Sequence[int], model: str
) -> dict[int, PhotoAnalysis]:
    """Analizy zadanego modelu dla wielu zdjęć naraz, kluczowane po `photos.id`.

    Dopasowanie idzie po `sha256` zdjęcia, bo cache jest po `(sha256, model)`: dwa pliki
    o tym samym hashu dostają ten sam wynik. Zdjęcia bez analizy (lub bez `sha256`)
    nie występują w słowniku. Pusta lista `photo_ids` daje `{}` bez zapytania do bazy.
    """
    if not photo_ids:
        return {}
    stmt = (
        select(photos.c.id.label("photo_id"), *_ANALYSIS_FIELDS)
        .join(
            photo_analysis,
            and_(
                photo_analysis.c.sha256 == photos.c.sha256,
                photo_analysis.c.model == model,
            ),
        )
        .where(photos.c.id == any_(literal(list(photo_ids), ARRAY(BigInteger))))
    )
    return {
        int(row["photo_id"]): PhotoAnalysis.model_validate(dict(row))
        for row in conn.execute(stmt).mappings()
    }
