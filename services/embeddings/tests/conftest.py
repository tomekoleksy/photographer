import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine
from testcontainers.postgres import PostgresContainer


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "models: testy z prawdziwym modelem (wymagają extra `models` i wag; "
        "uruchom: RUN_MODEL_TESTS=1 pytest -m models)",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("RUN_MODEL_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="testy modeli wyłączone (ustaw RUN_MODEL_TESTS=1)")
    for item in items:
        if "models" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """Jednorazowy kontener PostgreSQL 16 dla sesji. Wymaga Dockera (marker `docker`)."""
    with PostgresContainer("postgres:16") as pg:
        yield pg.get_connection_url(driver=None)


@pytest.fixture
def db(pg_url: str) -> Iterator[Engine]:
    """Świeży schemat z zastosowanymi migracjami `photo_core`. Zwraca `Engine`."""
    from photo_core.db import make_engine
    from photo_core.migrate import apply_migrations
    from sqlalchemy import text

    engine = make_engine(pg_url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    apply_migrations(engine)
    try:
        yield engine
    finally:
        engine.dispose()
