"""Przyrostowy skan biblioteki do modelu zasobów (v3).

Przebieg: lista plików -> łączenie w zasoby -> analiza nowych i zmienionych w puli procesów ->
zapis partiami -> oznaczenie plików, które zniknęły. Każda partia jest zatwierdzana osobno, więc
przerwany skan wznawia się od ostatniej partii. Biblioteka jest tylko czytana.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, ProcessPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from itertools import batched
from pathlib import Path

from photo_core import (
    AssetBusyError,
    AssetFile,
    ensure_library,
    list_active_assets,
    mark_files_missing,
    to_relative,
    upsert_asset,
)
from sqlalchemy import Connection

from photo_scanner.analysis import mtime_from_stat
from photo_scanner.asset_analysis import FileJob, analyze_file
from photo_scanner.files import is_temporary
from photo_scanner.grouping import FileGroup, group_files, role_of

log = logging.getLogger(__name__)

EXCLUDED_DIRS = frozenset({"@eadir", "#recycle", "#snapshot"})
BATCH_GROUPS = 64

Transaction = Callable[[], AbstractContextManager[Connection]]


class ScanAborted(RuntimeError):
    """Biblioteka jest niedostępna. Skan przerwano, zanim zapisałby fałszywy stan."""


@dataclass(slots=True)
class ScanReport:
    files: int = 0
    assets: int = 0
    unchanged: int = 0
    saved: int = 0
    skipped_files: int = 0  # samodzielne wideo, osierocone sidecary
    undecodable: int = 0  # zapisane, ale bez cech obrazu
    unreadable: int = 0  # zasoby odłożone do następnego skanu
    busy: int = 0  # zasoby w trakcie przenoszenia
    missing: int = 0


def _raise(exc: OSError) -> None:
    raise ScanAborted(f"nie można odczytać katalogu {exc.filename}: {exc.strerror}") from exc


def list_files(root: Path, trash_dir: str) -> Iterator[tuple[str, int, datetime]]:
    """Obsługiwane pliki: ścieżka względna, rozmiar, mtime. Nie podąża za dowiązaniami.

    Błąd odczytu katalogu przerywa skan: pominięty katalog wyglądałby jak skasowane zdjęcia.
    """
    for folder, dirs, names in os.walk(root, onerror=_raise):
        at_root = Path(folder) == root
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d.casefold() not in EXCLUDED_DIRS
            and not (at_root and d.casefold() == trash_dir.casefold())
        )
        for name in sorted(names):
            path = Path(folder) / name
            if role_of(name) is None or is_temporary(path) or path.is_symlink():
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue  # skasowany w trakcie skanu
            except OSError as exc:
                _raise(exc)
            yield to_relative(root, path), stat.st_size, mtime_from_stat(stat)


def _is_current(
    group: FileGroup,
    on_disk: dict[str, tuple[int, datetime]],
    known: dict[str, tuple[str, AssetFile]],
) -> bool:
    for path in group.paths:
        if path not in known:
            return False
        key, file = known[path]
        if key != group.key or on_disk[path] != (file.size_bytes, file.mtime):
            return False
    return True


def scan_library(
    root: Path,
    library_name: str,
    trash_dir: str,
    cache_dir: Path,
    transaction: Transaction,
    *,
    pool: Executor | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> ScanReport:
    """Skanuje bibliotekę. `pool` domyślnie to pula procesów na liczbę rdzeni (najwyżej 8)."""
    if not root.is_dir():
        raise ScanAborted(f"katalog biblioteki nie istnieje albo nie jest podłączony: {root}")
    report = ScanReport()
    on_disk = {path: (size, mtime) for path, size, mtime in list_files(root, trash_dir)}
    if not on_disk:
        raise ScanAborted(f"brak zdjęć w {root}: czy udział jest podłączony?")
    groups, orphans = group_files(on_disk)
    report.files = len(on_disk)
    report.assets = len(groups)
    report.skipped_files = len(orphans)

    with transaction() as tx:
        library_id = ensure_library(tx, library_name)
        active = list_active_assets(tx, library_id)
    known = {f.rel_path: (a.group_key, f) for a in active for f in a.files}

    todo = [g for g in groups if not _is_current(g, on_disk, known)]
    report.unchanged = len(groups) - len(todo)

    def run(executor: Executor) -> None:
        done = 0
        for batch in batched(todo, BATCH_GROUPS):
            _scan_batch(
                batch, root, cache_dir / "thumbs", library_id, transaction, executor, report
            )
            done += len(batch)
            if on_progress is not None:
                on_progress(done, len(todo))

    if pool is not None:
        run(pool)
    elif todo:
        with ProcessPoolExecutor(min(8, os.cpu_count() or 1)) as executor:
            run(executor)

    # Ponowne sprawdzenie na dysku: plik mógł w trakcie skanu wrócić z kosza.
    gone = [
        f.id
        for path, (_, f) in known.items()
        if path not in on_disk and f.id is not None and not os.path.lexists(root / path)
    ]
    if gone:
        with transaction() as tx:
            report.missing = mark_files_missing(tx, gone)
    return report


def _scan_batch(
    batch: tuple[FileGroup, ...],
    root: Path,
    thumb_dir: Path,
    library_id: int,
    transaction: Transaction,
    executor: Executor,
    report: ScanReport,
) -> None:
    jobs = [
        FileJob(root=root, rel_path=p, role=role_of(p), thumb_dir=thumb_dir)
        for group in batch
        for p in group.paths
    ]
    results = dict(zip((j.rel_path for j in jobs), executor.map(analyze_file, jobs), strict=True))
    if any(isinstance(r, str) for r in results.values()) and not root.is_dir():
        raise ScanAborted(f"biblioteka odłączyła się w trakcie skanu: {root}")

    with transaction() as tx:
        for group in batch:
            files = [results[p] for p in group.paths]
            failed = [(p, r) for p, r in zip(group.paths, files, strict=True) if isinstance(r, str)]
            if failed:
                # Niepełny zasób mógłby udawać duplikat, więc czeka na następny skan.
                report.unreadable += 1
                for path, error in failed:
                    log.warning("Nie odczytano %s: %s", path, error)
                continue
            try:
                with tx.begin_nested():
                    upsert_asset(tx, library_id, group.key, files)
            except AssetBusyError as exc:
                report.busy += 1
                log.warning("Pominięto %s: %s", group.key, exc)
                continue
            report.saved += 1
            for file in files:
                if file.error:
                    report.undecodable += 1
                    log.warning("Nie zdekodowano %s: %s", file.rel_path, file.error)
