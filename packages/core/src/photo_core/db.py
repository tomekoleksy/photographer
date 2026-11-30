"""Silnik i połączenia SQLAlchemy Core (driver: psycopg v3, `postgresql+psycopg://`).

Dwa tryby (ważne, bo różnią się atomowością):
- `connect()` daje połączenie w trybie AUTOCOMMIT: pojedyncza instrukcja jest zatwierdzana od razu.
  UWAGA: `conn.begin()` na takim połączeniu NIE tworzy transakcji po stronie bazy.
- `transaction()` (albo `make_engine().begin()`) daje połączenie w transakcji, która
  zatwierdza się na końcu bloku `with` i wycofuje się przy wyjątku. Tak owijaj wiele zapisów naraz.

Engine używa `NullPool`: każde połączenie to nowa sesja z bazą, bez puli (jak dawniej
`psycopg.connect`). Dla długo działających procesów można to później zmienić.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.pool import NullPool

from photo_core.config import check_db_url, load_settings


def to_sqlalchemy_url(url: str) -> str:
    """Zamienia `postgresql://` / `postgres://` na `postgresql+psycopg://` (driver psycopg v3)."""
    check_db_url(url)
    _, _, rest = url.partition("://")
    return f"postgresql+psycopg://{rest}"


def make_engine(url: str | None = None) -> Engine:
    """Tworzy `Engine`. Gdy `url` jest `None`, adres bierze się z `PHOTO_DB_URL`.

    Źródło: zmienna środowiskowa lub plik `.env`.
    """
    dsn = url if url is not None else load_settings().photo_db_url
    return create_engine(to_sqlalchemy_url(dsn), poolclass=NullPool)


def connect(url: str | None = None) -> Connection:
    """Otwiera połączenie w trybie AUTOCOMMIT (każda instrukcja zatwierdzana od razu).

    Do wielu zapisów naraz użyj `transaction()`. Zamknij połączenie (`with connect() as conn:`).
    """
    conn = make_engine(url).connect()
    return conn.execution_options(isolation_level="AUTOCOMMIT")


@contextmanager
def transaction(url: str | None = None) -> Iterator[Connection]:
    """Połączenie w transakcji: commit na końcu bloku, rollback przy wyjątku."""
    with make_engine(url).begin() as conn:
        yield conn
