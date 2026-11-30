"""Fixture wspólne: fabryka plików i rekordów (bez bazy) oraz baza testcontainers."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from photo_core import PhotoRecord, ProcessingStatus


@pytest.fixture
def make_file(tmp_path: Path) -> Callable[..., Path]:
    """Tworzy plik z podaną treścią w katalogu tymczasowym `tmp_path/photos`."""

    def _make(relpath: str, content: bytes = b"data") -> Path:
        path = tmp_path / "photos" / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    return _make


@pytest.fixture
def make_record() -> Callable[..., PhotoRecord]:
    """Fabryka `PhotoRecord`. sha256 domyślnie z `content` (jeśli podano).

    `record_id` ustawia `photos.id` (potrzebne w sekcji „do przejrzenia”, bo analizy są po id).
    """

    def _make(
        path: Path | str,
        content: bytes | None = None,
        *,
        sha256: str | None = None,
        phash: str | None = None,
        mtime_offset_days: int = 0,
        is_animated: bool = False,
        contrast: float | None = 50.0,
        sharpness: float | None = 200.0,
        status: ProcessingStatus = ProcessingStatus.SCANNED,
        record_id: int | None = None,
    ) -> PhotoRecord:
        if sha256 is None and content is not None:
            sha256 = hashlib.sha256(content).hexdigest()
        size = len(content) if content is not None else 4
        base = datetime(2024, 1, 1, tzinfo=UTC)
        return PhotoRecord(
            id=record_id,
            path=str(path),
            sha256=sha256,
            phash=phash,
            size_bytes=size,
            mtime=base + timedelta(days=mtime_offset_days),
            is_animated=is_animated,
            contrast=contrast,
            sharpness=sharpness,
            status=status,
        )

    return _make


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """Jednorazowy kontener PostgreSQL 16 dla sesji. Wymaga działającego Dockera."""
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:16") as pg:
        yield pg.get_connection_url(driver=None)


@pytest.fixture
def db(pg_url: str) -> Iterator[Any]:
    """Czysty schemat z zastosowanymi migracjami core (tylko testy docker).

    Migracje idą przez `Engine` (`apply_migrations` odrzuca połączenie AUTOCOMMIT).
    Zwracane połączenie jest AUTOCOMMIT, jak w `connect()`.
    """
    from photo_core import apply_migrations, connect, make_engine
    from sqlalchemy import text

    engine = make_engine(pg_url)
    with engine.begin() as tx:
        tx.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        tx.execute(text("CREATE SCHEMA public"))
    apply_migrations(engine)
    engine.dispose()

    conn = connect(pg_url)
    try:
        yield conn
    finally:
        conn.close()
