"""Kosz: przenoszenie całych zasobów i cofanie. Nic nie kasuje.

Kolejność dla każdego zasobu: sprawdzenie plików na dysku -> zatwierdzony zapis zamiaru w bazie ->
`rename` -> zapis wyniku. Po awarii w dowolnym miejscu `reconcile` ustala, gdzie są pliki.
Zasób nigdy nie zostaje podzielony na stałe: przeniesiony częściowo wraca do biblioteki.

Kosz leży w korzeniu biblioteki, na tym samym udziale, więc `rename` jest atomowy. Każda akcja ma
własny katalog `<kosz>/<data>_<id>/` z zachowaną strukturą folderów, więc nazwy się nie zderzają.
"""

from __future__ import annotations

import errno
import hashlib
import logging
import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from photo_core import (
    Asset,
    AssetBusyError,
    AssetState,
    ExactDuplicateGroup,
    FileOperation,
    OperationState,
    begin_restore,
    begin_trash,
    ensure_library,
    fail_operation,
    finish_operation,
    get_asset,
    list_assets_in_transit,
    list_exact_duplicates,
    list_unfinished_operations,
    resolve_in_library,
)
from sqlalchemy import Connection, text

log = logging.getLogger(__name__)

Transaction = Callable[[], AbstractContextManager[Connection]]
_CHUNK = 1024 * 1024


class TrashLockedError(RuntimeError):
    """Inne przenoszenie jest w toku."""


class LibraryUnavailableError(RuntimeError):
    """Katalog biblioteki nie istnieje, np. udział NAS-a jest odłączony."""


@dataclass(frozen=True, slots=True)
class Library:
    """Biblioteka na tej maszynie."""

    root: Path
    name: str
    trash_dir: str
    transaction: Transaction


@dataclass(slots=True)
class AssetResult:
    """Wynik (albo plan) dla jednego zasobu. `problem` oznacza, że pliki zostały na miejscu."""

    asset_id: int
    title: str
    size_bytes: int = 0
    paths: list[str] = field(default_factory=list)
    problem: str | None = None

    @property
    def ok(self) -> bool:
        return self.problem is None


# --- sprawdzanie plików ---------------------------------------------------------------------


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _file_problem(path: Path, sha256: str | None) -> str | None:
    try:
        if path.is_symlink() or not path.is_file():
            return f"nie ma pliku {path.name}"
        if sha256 is None or _sha256(path) != sha256:
            return f"plik {path.name} zmienił się od ostatniego skanu"
    except OSError as exc:
        return f"nie można odczytać {path.name}: {exc.strerror}"
    return None


def _asset_problem(library: Library, asset: Asset) -> str | None:
    """Czy wszystkie pliki zasobu są na dysku i mają zawartość znaną z bazy."""
    for file in asset.files:
        path = resolve_in_library(library.root, file.rel_path)
        if problem := _file_problem(path, file.sha256):
            return problem
    return None


def _rename(src: Path, dst: Path) -> None:
    """`rename`, które nie nadpisuje. Cel sprawdzamy tuż przed, bo POSIX nadpisałby go po cichu."""
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, "miejsce docelowe jest zajęte", str(dst))
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.rename(src, dst)


# --- plan -----------------------------------------------------------------------------------


def _group_of(groups: Sequence[ExactDuplicateGroup], asset_id: int) -> ExactDuplicateGroup | None:
    return next((g for g in groups if any(a.id == asset_id for a in g.assets)), None)


def _plan(
    conn: Connection,
    library_id: int,
    asset_ids: Sequence[int],
    allow_last_copy: bool,
) -> tuple[list[AssetResult], dict[int, list[Asset]]]:
    """Plan i, dla każdego zasobu, kompletne kopie, które zostają w bibliotece."""
    selected = set(asset_ids)
    groups = list_exact_duplicates(conn, library_id)
    results: list[AssetResult] = []
    keepers: dict[int, list[Asset]] = {}
    for asset_id in dict.fromkeys(asset_ids):
        asset = get_asset(conn, asset_id)
        if asset is None or asset.library_id != library_id:
            results.append(AssetResult(asset_id, f"zasób {asset_id}", problem="nie istnieje"))
            continue
        result = AssetResult(
            asset_id, asset.group_key, asset.size_bytes, [f.rel_path for f in asset.files]
        )
        results.append(result)
        if asset.state is not AssetState.ACTIVE:
            result.problem = "jest już w koszu albo w trakcie przenoszenia"
            continue
        group = _group_of(groups, asset_id)
        keepers[asset_id] = [a for a in group.complete if a.id not in selected] if group else []
        if not keepers[asset_id] and not allow_last_copy:
            result.problem = "to ostatni pełny egzemplarz: w bibliotece nie zostałaby żadna kopia"
    return results, keepers


def plan_trash(
    library: Library, asset_ids: Sequence[int], *, allow_last_copy: bool = False
) -> list[AssetResult]:
    """Podgląd (dry-run) na podstawie bazy. Niczego nie zmienia i nie czyta zdjęć z dysku."""
    with library.transaction() as tx:
        library_id = ensure_library(tx, library.name)
        return _plan(tx, library_id, asset_ids, allow_last_copy)[0]


# --- wykonanie ------------------------------------------------------------------------------


@contextmanager
def _exclusive(library: Library) -> Iterator[int]:
    """Jedno przenoszenie naraz. Zwraca `library_id`.

    Bez tego dwie równoległe akcje mogłyby przenieść po jednej z dwóch kopii, każda licząc na
    to, że druga zostaje. Blokada znika razem z połączeniem, także po awarii procesu.
    """
    if not library.root.is_dir():
        raise LibraryUnavailableError(f"biblioteka jest niedostępna: {library.root}")
    with library.transaction() as tx:
        library_id = ensure_library(tx, library.name)
    with library.transaction() as guard:
        locked = guard.execute(
            text("SELECT pg_try_advisory_xact_lock(hashtext('photo_trash'), :id)"),
            {"id": library_id},
        ).scalar_one()
        if not locked:
            raise TrashLockedError("inne przenoszenie jest w toku")
        yield library_id


def move_to_trash(
    library: Library,
    asset_ids: Sequence[int],
    reason: str,
    *,
    allow_last_copy: bool = False,
) -> list[AssetResult]:
    """Przenosi zasoby do kosza. Problem z jednym zasobem nie zatrzymuje pozostałych.

    Przed przeniesieniem czyta z dysku i porównuje z bazą zarówno przenoszone pliki, jak i pełną
    kopię, która ma zostać. `allow_last_copy` pozwala przenieść zdjęcie bez kopii.
    """
    with _exclusive(library) as library_id:
        _reconcile(library, library_id)
        with library.transaction() as tx:
            results, keepers = _plan(tx, library_id, asset_ids, allow_last_copy)
        batch_id = uuid4()
        folder = f"{library.trash_dir}/{datetime.now():%Y-%m-%d_%H%M%S}_{batch_id.hex[:6]}"
        verified: dict[int, str | None] = {}
        for result in results:
            if not result.ok:
                continue
            result.problem = _keeper_problem(library, keepers[result.asset_id], verified)
            if result.ok:
                result.problem = _trash_asset(library, result.asset_id, folder, reason, batch_id)
        return results


def _keeper_problem(
    library: Library, keepers: Sequence[Asset], verified: dict[int, str | None]
) -> str | None:
    """`None`, gdy choć jedna pozostająca kopia naprawdę jest na dysku (albo żadna nie jest
    wymagana, bo użytkownik zgodził się na przeniesienie ostatniej)."""
    if not keepers:
        return None
    for keeper in keepers:
        if keeper.id not in verified:
            verified[keeper.id] = _asset_problem(library, keeper)
        if verified[keeper.id] is None:
            return None
    return f"kopia, która miała zostać, nie przeszła kontroli: {verified[keepers[0].id]}"


def _trash_asset(
    library: Library, asset_id: int, folder: str, reason: str, batch_id: UUID
) -> str | None:
    with library.transaction() as tx:
        asset = get_asset(tx, asset_id)
    assert asset is not None  # sprawdzone w planie, a blokada wyklucza inne przenoszenie
    if problem := _asset_problem(library, asset):
        return problem
    try:
        with library.transaction() as tx:
            destinations = {f.id: f"{folder}/{f.rel_path}" for f in asset.files}
            operations = begin_trash(tx, asset_id, destinations, reason, batch_id)
    except (AssetBusyError, ValueError) as exc:
        return str(exc)
    problem = _run_operations(library, operations)
    if problem is not None:
        # Nie zostawiamy zasobu rozdzielonego między bibliotekę a kosz.
        rollback = _return_to_library(library, asset_id)
        problem += f"; cofanie też się nie udało: {rollback}" if rollback else "; cofnięto"
    return problem


def _run_operations(library: Library, operations: Sequence[FileOperation]) -> str | None:
    """Wykonuje zapisane zamiary. Po pierwszym błędzie nie rusza kolejnych plików.

    Błąd sieci może przyjść już po udanym `rename` na serwerze. Gdy po błędzie nie widać pliku na
    starym miejscu, operacja zostaje otwarta i rozstrzyga ją `reconcile`.
    """
    problem: str | None = None
    for op in operations:
        if problem is None:
            src, dst = _endpoints(library, op)
            try:
                _rename(src, dst)
            except OSError as exc:
                problem = f"nie przeniesiono {src.name}: {exc.strerror or exc}"
                log.warning("%s", problem)
                if not os.path.lexists(src):
                    continue
        with library.transaction() as tx:
            if problem is None:
                finish_operation(tx, op.id)
            else:
                fail_operation(tx, op.id, problem)
    return problem


def _endpoints(library: Library, op: FileOperation) -> tuple[Path, Path]:
    """Skąd i dokąd prowadzi niedokończona operacja."""
    in_library = resolve_in_library(library.root, op.src_path)
    in_trash = resolve_in_library(library.root, op.dst_path)
    if op.state is OperationState.RESTORING:
        return in_trash, in_library
    return in_library, in_trash


# --- cofanie --------------------------------------------------------------------------------


def restore(library: Library, asset_ids: Sequence[int]) -> list[AssetResult]:
    """Przywraca zasoby z kosza na dawne miejsca. Niczego nie nadpisuje."""
    with _exclusive(library) as library_id:
        _reconcile(library, library_id)
        results: list[AssetResult] = []
        for asset_id in dict.fromkeys(asset_ids):
            with library.transaction() as tx:
                asset = get_asset(tx, asset_id)
            if asset is None or asset.library_id != library_id:
                results.append(AssetResult(asset_id, f"zasób {asset_id}", problem="nie istnieje"))
                continue
            result = AssetResult(asset_id, asset.group_key, asset.size_bytes)
            results.append(result)
            if asset.state is AssetState.ACTIVE:
                result.problem = "nie jest w koszu"
                continue
            result.problem = _return_to_library(library, asset_id)
            with library.transaction() as tx:
                result.paths = [f.rel_path for f in get_asset(tx, asset_id).files]
        return results


class _Blocked(Exception):
    """Wycofuje zapis zamiaru, gdy kontrola plików się nie powiodła."""


def _return_to_library(library: Library, asset_id: int) -> str | None:
    """Przywraca wszystkie pliki zasobu, które są w koszu. Zwraca opis problemu albo `None`."""
    try:
        with library.transaction() as tx:
            operations = begin_restore(tx, asset_id)
            for op in operations:
                src, dst = _endpoints(library, op)
                if os.path.lexists(dst):
                    raise _Blocked(f"dawne miejsce jest zajęte: {op.src_path}")
                if problem := _file_problem(src, op.sha256):
                    raise _Blocked(f"w koszu: {problem}")
    except (AssetBusyError, _Blocked) as exc:
        return str(exc)
    return _run_operations(library, operations)


# --- naprawa po awarii ----------------------------------------------------------------------


def reconcile(library: Library) -> list[str]:
    """Kończy to, co przerwała awaria. Zwraca opisy spraw wymagających człowieka."""
    with _exclusive(library) as library_id:
        return _reconcile(library, library_id)


def _reconcile(library: Library, library_id: int) -> list[str]:
    problems: list[str] = []
    with library.transaction() as tx:
        unfinished = list_unfinished_operations(tx, library_id)
    for op in unfinished:
        src, dst = _endpoints(library, op)
        at_src, at_dst = os.path.lexists(src), os.path.lexists(dst)
        if at_src == at_dst:
            where = "w obu miejscach" if at_src else "w żadnym miejscu"
            problems.append(f"{op.src_path}: plik jest {where} (w koszu: {op.dst_path})")
            continue
        with library.transaction() as tx:
            if at_dst:
                finish_operation(tx, op.id)
            else:
                fail_operation(tx, op.id, "przerwane przed przeniesieniem")
    with library.transaction() as tx:
        split = list_assets_in_transit(tx, library_id)
        waiting = {op.asset_id for op in list_unfinished_operations(tx, library_id)}
    for asset in split:
        if asset.id in waiting:
            continue  # opisane wyżej
        if problem := _return_to_library(library, asset.id):
            problems.append(f"{asset.group_key}: {problem}")
    for problem in problems:
        log.error("Wymaga ręcznego sprawdzenia: %s", problem)
    return problems
