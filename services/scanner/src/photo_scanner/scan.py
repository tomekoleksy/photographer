"""Logika skanu katalogu: idempotentny zapis rekordów przez repozytorium core.

Zależności są wstrzykiwane. `scan_directory` przyjmuje obiekt zgodny z `PhotoStore`
(w produkcji `CoreStore` nad `sqlalchemy.Connection`, w testach atrapa w pamięci).
Skaner nie zapisuje, nie przenosi ani nie usuwa plików w skanowanym katalogu.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from photo_core import (
    PhotoRecord,
    ProcessingStatus,
    get_photo_by_path,
    upsert_photo,
)
from sqlalchemy import Connection

from photo_scanner import analysis
from photo_scanner.files import iter_image_files

log = logging.getLogger(__name__)

MAX_ERROR_LENGTH = 500


class PhotoStore(Protocol):
    """Minimalny interfejs repozytorium potrzebny skanerowi."""

    def get_photo_by_path(self, path: str) -> PhotoRecord | None: ...

    def upsert_photo(self, record: PhotoRecord) -> int: ...


class CoreStore:
    """Adapter: wywołuje funkcje repozytorium `photo_core` na `sqlalchemy.Connection`.

    Połączenie z `photo_core.connect()` (AUTOCOMMIT): każdy upsert jest zatwierdzany osobno,
    więc błąd jednego pliku nie cofa zapisów pozostałych (tak jak dotąd).
    """

    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    def get_photo_by_path(self, path: str) -> PhotoRecord | None:
        return get_photo_by_path(self._conn, path)

    def upsert_photo(self, record: PhotoRecord) -> int:
        return upsert_photo(self._conn, record)


@dataclass(slots=True)
class ScanSummary:
    seen: int = 0  # znalezione obsługiwane pliki
    processed: int = 0  # zapisane jako SCANNED (nowe lub zmienione)
    skipped: int = 0  # niezmienione (mtime + size_bytes), pominięte bez hashowania
    errors: int = 0  # zapisane jako ERROR albo pominięte, bo nie dało się odczytać metadanych


def _error_text(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    return text[:MAX_ERROR_LENGTH]


def _error_record(
    key: str, size_bytes: int, mtime: datetime, sha256: str | None, exc: BaseException
) -> PhotoRecord:
    return PhotoRecord(
        path=key,
        sha256=sha256,
        size_bytes=size_bytes,
        mtime=mtime,
        status=ProcessingStatus.ERROR,
        error=_error_text(exc),
    )


def _process_file(path: Path, key: str, store: PhotoStore, summary: ScanSummary) -> None:
    try:
        stat = path.stat()
    except OSError as exc:
        summary.errors += 1
        log.warning("Pominięto %s: nie można odczytać metadanych (%s)", path, exc)
        return

    mtime = analysis.mtime_from_stat(stat)
    size_bytes = stat.st_size

    existing = store.get_photo_by_path(key)
    # Pliki z poprzednim błędem są ponawiane, bo błąd bywa przejściowy (np. uprawnienia).
    if (
        existing is not None
        and existing.status != ProcessingStatus.ERROR
        and existing.mtime == mtime
        and existing.size_bytes == size_bytes
    ):
        summary.skipped += 1
        return

    # sha256 liczymy tylko dla plików nowych lub zmienionych.
    try:
        sha256 = analysis.sha256_file(path)
    except OSError as exc:
        summary.errors += 1
        log.warning("Błąd odczytu %s: %s", path, exc)
        store.upsert_photo(_error_record(key, size_bytes, mtime, None, exc))
        return

    facts = analysis.FileFacts(path=path, size_bytes=size_bytes, mtime=mtime, sha256=sha256)
    try:
        analysis.analyze_image(path, facts)
    except Exception as exc:  # błąd jednego pliku nie może przerwać całego skanu
        summary.errors += 1
        log.warning("Uszkodzony lub nieobsługiwany plik %s: %s", path, _error_text(exc))
        store.upsert_photo(_error_record(key, size_bytes, mtime, sha256, exc))
        return

    store.upsert_photo(
        PhotoRecord(
            path=key,
            sha256=facts.sha256,
            phash=facts.phash,
            dhash=facts.dhash,
            size_bytes=facts.size_bytes,
            mtime=facts.mtime,
            width=facts.width,
            height=facts.height,
            is_animated=facts.is_animated,
            brightness=facts.brightness,
            contrast=facts.contrast,
            sharpness=facts.sharpness,
            origin_hints=facts.origin_hints,
            status=ProcessingStatus.SCANNED,
        )
    )
    summary.processed += 1


def scan_directory(root: Path, store: PhotoStore) -> ScanSummary:
    """Skanuje `root` rekurencyjnie i zapisuje rekordy przez `store`.

    Ścieżki w bazie są bezwzględne (po `resolve()`), więc klucz `path` jest stabilny
    między przebiegami z tym samym katalogiem bazowym.
    """
    base = root.expanduser().resolve()
    summary = ScanSummary()
    for path in iter_image_files(base):
        summary.seen += 1
        _process_file(path, str(path), store, summary)
    log.info(
        "Skan zakończony: znaleziono %d, zapisano %d, pominięto %d, błędy %d",
        summary.seen,
        summary.processed,
        summary.skipped,
        summary.errors,
    )
    return summary
