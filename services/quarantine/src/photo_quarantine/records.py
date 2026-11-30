"""Odczyt rekordów z bazy (tylko SELECT, przez API `photo_core`)."""

from __future__ import annotations

from photo_core import PhotoRecord, ProcessingStatus, list_photos_by_status
from sqlalchemy import Connection

# Wszystkie statusy poza `error` (rekordy błędne nie mają wiarygodnych hashy).
ACTIVE_STATUSES: tuple[ProcessingStatus, ...] = (
    ProcessingStatus.SCANNED,
    ProcessingStatus.EMBEDDED,
    ProcessingStatus.ANALYZED,
)


def load_active_records(conn: Connection) -> list[PhotoRecord]:
    """Rekordy ze statusem innym niż `error`, posortowane po ścieżce."""
    records: list[PhotoRecord] = []
    for status in ACTIVE_STATUSES:
        records.extend(list_photos_by_status(conn, status))
    return sorted(records, key=lambda record: str(record.path))
