from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from testcontainers.postgres import PostgresContainer


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """Jednorazowy kontener PostgreSQL 16 dla sesji. Wymaga działającego Dockera (marker docker)."""
    with PostgresContainer("postgres:16") as pg:
        yield pg.get_connection_url(driver=None)


@pytest.fixture
def db(pg_url: str) -> Iterator[Connection]:
    """Świeży schemat z migracjami `photo_core` dla każdego testu (połączenie AUTOCOMMIT)."""
    from photo_core import apply_migrations, connect, make_engine

    conn = connect(pg_url)
    conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
    conn.execute(text("CREATE SCHEMA public"))
    apply_migrations(make_engine(pg_url))
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def engine(pg_url: str, db: Connection) -> Engine:
    """Engine na tę samą bazę co `db` (po resecie schematu z fixture `db`)."""
    from photo_core import make_engine

    return make_engine(pg_url)
