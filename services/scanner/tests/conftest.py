"""Wspólne fabryki obrazów, atrapa repozytorium i fixture bazy (tylko testy z markerem docker)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from helpers import FakeStore, base_image
from PIL import Image, ImageFilter
from sqlalchemy import Connection


@pytest.fixture
def photos_dir(tmp_path: Path) -> Path:
    """Pusty katalog roboczy na zdjęcia testowe."""
    directory = tmp_path / "photos"
    directory.mkdir()
    return directory


@pytest.fixture
def make_jpeg():
    def _make(path: Path, img: Image.Image, quality: int = 95, exif: bytes | None = None) -> Path:
        kwargs: dict[str, Any] = {"quality": quality}
        if exif is not None:
            kwargs["exif"] = exif
        img.save(path, "JPEG", **kwargs)
        return path

    return _make


@pytest.fixture
def make_gif():
    def _make(path: Path, frames: int = 3) -> Path:
        small = base_image(size=(320, 240))
        images = [small, small.point(lambda v: 255 - v), small.filter(ImageFilter.GaussianBlur(3))]
        images = (images * ((frames // 3) + 1))[:frames]
        images[0].save(path, save_all=True, append_images=images[1:], duration=100, loop=0)
        return path

    return _make


@pytest.fixture
def fake_store() -> FakeStore:
    return FakeStore()


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """Jednorazowy kontener PostgreSQL 16 dla sesji. Wymaga działającego Dockera."""
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:16") as pg:
        yield pg.get_connection_url(driver=None)


@pytest.fixture
def db(pg_url: str) -> Iterator[Connection]:
    """Połączenie AUTOCOMMIT z czystym schematem i zastosowanymi migracjami core."""
    from photo_core import apply_migrations, connect, make_engine

    engine = make_engine(pg_url)
    try:
        with connect(pg_url) as conn:
            conn.exec_driver_sql("DROP SCHEMA IF EXISTS public CASCADE")
            conn.exec_driver_sql("CREATE SCHEMA public")
            apply_migrations(engine)
            yield conn
    finally:
        engine.dispose()
