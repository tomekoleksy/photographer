"""Środowisko Alembic. Uruchamiane wyłącznie przez `photo_core.migrate.apply_migrations`.

Połączenie przekazuje wywołujący w `config.attributes["connection"]`. Ten plik go nie otwiera,
dzięki temu blokada advisory, odczyt `alembic_version` i same migracje dzieją się w jednej
transakcji. Nie ma tu `alembic.ini`: konfiguracja jest programowa.
"""

from alembic import context
from photo_core.tables import metadata

_connection = context.config.attributes.get("connection")
if _connection is None:
    raise RuntimeError(
        "Brak połączenia w config.attributes['connection']; użyj apply_migrations()."
    )

context.configure(
    connection=_connection,
    target_metadata=metadata,
    transaction_per_migration=False,
)

with context.begin_transaction():
    context.run_migrations()
