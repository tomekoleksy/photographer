"""Cache wyników analizy po `(sha256, model)` oraz zapis statusu `analyzed`.

`PgAnalysisStore` opakowuje funkcje repozytorium z `photo_core` (bez zmian w core).
Zapis wyniku i zmiana statusu idą w jednej transakcji (`engine.begin()`, to samo co
`photo_core.transaction()`). Połączenie AUTOCOMMIT z `connect()` nie nadaje się tu, bo
`begin()` na nim nie tworzy transakcji po stronie bazy.
"""

from typing import Protocol

from photo_core import (
    PhotoAnalysis,
    PhotoRecord,
    ProcessingStatus,
    get_analysis,
    update_status,
    upsert_analysis,
)
from sqlalchemy import Engine


class AnalysisStore(Protocol):
    def get(self, sha256: str, model: str) -> PhotoAnalysis | None: ...

    def save(self, record: PhotoRecord, analysis: PhotoAnalysis) -> None: ...

    def mark_analyzed(self, record: PhotoRecord) -> None: ...


class PgAnalysisStore:
    """Magazyn oparty o PostgreSQL (wymaga `record.id`, ustawianego przez skaner)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, sha256: str, model: str) -> PhotoAnalysis | None:
        with self._engine.connect() as conn:
            return get_analysis(conn, sha256, model)

    def save(self, record: PhotoRecord, analysis: PhotoAnalysis) -> None:
        if record.id is None:
            raise ValueError(f"rekord bez id nie może dostać analizy: {record.path}")
        with self._engine.begin() as tx:
            upsert_analysis(tx, analysis, record.id)
            update_status(tx, record.path, ProcessingStatus.ANALYZED)

    def mark_analyzed(self, record: PhotoRecord) -> None:
        with self._engine.begin() as tx:
            update_status(tx, record.path, ProcessingStatus.ANALYZED)
