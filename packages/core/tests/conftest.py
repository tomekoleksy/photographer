from collections.abc import Iterator

import pytest
from photo_core.db import connect, make_engine
from photo_core.migrate import apply_migrations
from sqlalchemy import Connection, Engine
from testcontainers.postgres import PostgresContainer


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """Jednorazowy kontener PostgreSQL 16 (zgodny z compose/postgres.yml) dla całej sesji.

    Uwaga: wymaga działającego Dockera. Używany tylko przez testy z markerem `docker`.
    """
    with PostgresContainer("postgres:16") as pg:
        yield pg.get_connection_url(driver=None)


@pytest.fixture
def engine(pg_url: str) -> Iterator[Engine]:
    eng = make_engine(pg_url)
    yield eng
    eng.dispose()


@pytest.fixture
def raw_conn(pg_url: str) -> Iterator[Connection]:
    """Połączenie AUTOCOMMIT z pustym schematem `public` (bez migracji)."""
    conn = connect(pg_url)
    conn.exec_driver_sql("DROP SCHEMA IF EXISTS public CASCADE")
    conn.exec_driver_sql("CREATE SCHEMA public")
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def db(engine: Engine, raw_conn: Connection) -> Connection:
    """Połączenie AUTOCOMMIT z zastosowanymi migracjami (schemat świeży dla każdego testu)."""
    apply_migrations(engine)
    return raw_conn
