"""Migracje schematu przez Alembic, uruchamiane programowo (bez `alembic.ini`).

Rewizje leżą w pakiecie: `photo_core/migrations/versions/` (`001_init`, potem
`002_analysis_confidence_reason`). Plik `env.py` jest w `photo_core/migrations/`. Ścieżka liczona
jest z `__file__`, więc działa zarówno z katalogu źródłowego, jak i z zainstalowanego wheela.

Zachowanie `apply_migrations`:
- wszystkie oczekujące rewizje idą w jednej transakcji pod blokadą advisory
  (`pg_advisory_xact_lock`, ten sam klucz co w dawnym runnerze SQL). Równoległe uruchomienia
  czekają na siebie, a druga zobaczy już zaktualizowaną bazę i zwróci `[]`,
- błąd w którejkolwiek rewizji cofa całość (Postgres ma transakcyjne DDL),
- ponowne uruchomienie na bazie w najnowszym stanie nic nie robi.

Przejście ze starej bazy (dawny runner SQL, sprzed Alembica):
Stara baza ma tabelę `schema_migrations` z nazwami `001_init.sql` i
`002_analysis_confidence_reason.sql`, a nie ma `alembic_version`. Tabele już istnieją, więc
`apply_migrations` NIE tworzy ich ponownie. Zamiast tego, jeśli `alembic_version` nie istnieje,
a `schema_migrations` istnieje, wykonuje `stamp` na najnowszą rewizję, której nazwa jest w
`schema_migrations` (zwykle `002_analysis_confidence_reason`; gdy była tylko 001, to `001_init`,
a 002 zostanie zastosowana normalnie). Tabela `schema_migrations` zostaje nietknięta i nie jest
już zapisywana. Taki stamp nie zmienia schematu, więc zwrócona lista nie zawiera go.
"""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, inspect, text

log = logging.getLogger(__name__)

_LOCK_KEY = "photo_core.migrations"
_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
_LEGACY_TABLE = "schema_migrations"
# Nazwy z dawnego runnera SQL -> rewizja Alembic, w kolejności stosowania (rosnąco).
_LEGACY_TO_REVISION: dict[str, str] = {
    "001_init.sql": "001_init",
    "002_analysis_confidence_reason.sql": "002_analysis_confidence_reason",
}


def list_migrations() -> list[str]:
    """Identyfikatory rewizji Alembic w kolejności stosowania, np. `['001_init', '002_...']`."""
    script = ScriptDirectory(str(_MIGRATIONS_DIR))
    return [rev.revision for rev in reversed(list(script.walk_revisions()))]


def _alembic_config(conn: Connection) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_MIGRATIONS_DIR))
    cfg.attributes["connection"] = conn
    return cfg


def _stamp_legacy_database(conn: Connection, cfg: Config) -> None:
    """Jednorazowe przejście ze starego runnera: `schema_migrations` bez `alembic_version`."""
    inspector = inspect(conn)
    if inspector.has_table("alembic_version") or not inspector.has_table(_LEGACY_TABLE):
        return
    names = set(conn.execute(text(f"SELECT name FROM {_LEGACY_TABLE}")).scalars())
    stamp_to = [rev for legacy, rev in _LEGACY_TO_REVISION.items() if legacy in names]
    if not stamp_to:
        return
    command.stamp(cfg, stamp_to[-1])
    log.info(
        "stara baza (schema_migrations): oznaczono rewizję %s bez ponownego tworzenia tabel",
        stamp_to[-1],
    )


def _run(conn: Connection) -> list[str]:
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": _LOCK_KEY})
    cfg = _alembic_config(conn)
    _stamp_legacy_database(conn, cfg)
    before = MigrationContext.configure(conn).get_current_revision()
    command.upgrade(cfg, "head")
    after = MigrationContext.configure(conn).get_current_revision()
    if before == after:
        return []
    script = ScriptDirectory(str(_MIGRATIONS_DIR))
    applied = script.iterate_revisions(after, before or "base")
    return [rev.revision for rev in reversed(list(applied))]


def _is_autocommit(conn: Connection) -> bool:
    """Czy sterownik psycopg działa w trybie autocommit (flaga DBAPI, nie poziom izolacji).

    SQLAlchemy dla takiego połączenia raportuje poziom izolacji serwera i `in_transaction()`
    po pierwszej instrukcji, więc tych metod nie można użyć do tego sprawdzenia.
    """
    return bool(conn.connection.dbapi_connection.autocommit)


def apply_migrations(target: Engine | Connection) -> list[str]:
    """Stosuje oczekujące migracje. Zwraca identyfikatory rewizji faktycznie zastosowanych.

    - `Engine`: migracje idą we własnej transakcji, która zatwierdza się na końcu.
    - `Connection` w transakcji (np. z `engine.begin()`): migracje dołączają do tej transakcji,
      a zatwierdza ją wywołujący.
    - `Connection` bez transakcji (nie-AUTOCOMMIT): otwiera transakcję i zatwierdza ją.
    - `Connection` w trybie AUTOCOMMIT (z `connect()`) jest odrzucane: bez transakcji blokada
      i migracje nie byłyby atomowe.
    """
    if isinstance(target, Engine):
        with target.begin() as conn:
            return _run(conn)
    if _is_autocommit(target):
        raise ValueError(
            "apply_migrations wymaga transakcji: podaj Engine (make_engine()) albo połączenie "
            "z `with transaction() as conn:`, nie połączenie z connect() w trybie AUTOCOMMIT"
        )
    if target.in_transaction():
        return _run(target)
    with target.begin():
        return _run(target)
