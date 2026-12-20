"""Zapis i odczyt zasobów oraz dziennik operacji na plikach (v3).

Funkcje, które zapisują więcej niż jeden wiersz, wymagają połączenia z `transaction()`
i odrzucają AUTOCOMMIT: częściowy zapis zasobu lub dziennika byłby groźny dla plików.

Protokół przenoszenia (moduł kosza):
1. `begin_trash` w osobnej, ZATWIERDZONEJ transakcji: zapis zamiaru.
2. `rename` na dysku.
3. `finish_operation` (udało się) albo `fail_operation` (plik został w starym miejscu).
Cofanie: `begin_restore`, `rename`, `finish_operation`/`fail_operation`. Po awarii
`list_unfinished_operations` zwraca wpisy, dla których trzeba sprawdzić, gdzie jest plik.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from uuid import UUID, uuid4

from sqlalchemy import ARRAY, BigInteger, Connection, any_, func, literal, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from photo_core.asset_models import Asset, AssetFile, ExactDuplicateGroup, FileOperation
from photo_core.enums import AssetState, OperationState
from photo_core.paths import check_rel_path
from photo_core.tables import asset_files, assets, file_operations, libraries

_FILE_COLUMNS = tuple(name for name in AssetFile.model_fields if name not in {"id", "asset_id"})
_UNFINISHED = (OperationState.MOVING.value, OperationState.RESTORING.value)


class AssetBusyError(RuntimeError):
    """Zasób nie jest w stanie, który pozwala na tę operację."""


class OperationStateError(RuntimeError):
    """Wpis dziennika nie istnieje albo ma inny stan, niż wymaga przejście."""


def _require_transaction(conn: Connection) -> None:
    if conn.connection.dbapi_connection.autocommit:
        raise ValueError("ta funkcja wymaga transakcji: użyj `with transaction() as conn:`")


def ensure_library(conn: Connection, name: str) -> int:
    """Zwraca `id` biblioteki o tej nazwie, w razie potrzeby ją tworząc."""
    conn.execute(pg_insert(libraries).values(name=name).on_conflict_do_nothing())
    return int(conn.execute(select(libraries.c.id).where(libraries.c.name == name)).scalar_one())


# --- zasoby ---------------------------------------------------------------------------------


def upsert_asset(
    conn: Connection, library_id: int, group_key: str, files: Sequence[AssetFile]
) -> int:
    """Zapisuje zasób z plikami. Zwraca `id`, stabilne między zapisami.

    Klucze: zasób po `(library_id, group_key)`, plik po `(library_id, rel_path)`. Plik znany
    wcześniej w innym zasobie przechodzi do tego. Pliki, których nie ma w `files`, zostają bez
    zmian. Rzuca `AssetBusyError`, gdy zasób (ten lub dotychczasowy zasób pliku) nie jest `active`.
    """
    _require_transaction(conn)
    if not files:
        raise ValueError("zasób musi mieć co najmniej jeden plik")
    insert = pg_insert(assets).values(library_id=library_id, group_key=group_key)
    asset_id, state = conn.execute(
        insert.on_conflict_do_update(
            index_elements=["library_id", "group_key"],
            index_where=text("state <> 'trashed'"),
            set_={"updated_at": func.now()},
        ).returning(assets.c.id, assets.c.state)
    ).one()
    if state != AssetState.ACTIVE:
        raise AssetBusyError(f"zasób {asset_id} ma stan {state}")

    paths = [f.rel_path for f in files]
    busy = (
        conn.execute(
            select(asset_files.c.rel_path)
            .join(assets, assets.c.id == asset_files.c.asset_id)
            .where(
                asset_files.c.library_id == library_id,
                asset_files.c.rel_path.in_(paths),
                asset_files.c.missing_since.is_(None),
                assets.c.state != AssetState.ACTIVE.value,
            )
        )
        .scalars()
        .first()
    )
    if busy is not None:
        raise AssetBusyError(f"plik {busy!r} należy do zasobu w trakcie przenoszenia lub w koszu")

    rows = [
        {
            **f.model_dump(include=set(_FILE_COLUMNS), mode="python"),
            "role": f.role.value,
            "asset_id": asset_id,
            "library_id": library_id,
        }
        for f in files
    ]
    file_insert = pg_insert(asset_files).values(rows)
    conn.execute(
        file_insert.on_conflict_do_update(
            index_elements=["library_id", "rel_path"],
            index_where=text("missing_since IS NULL"),
            set_={
                **{c: file_insert.excluded[c] for c in _FILE_COLUMNS if c != "rel_path"},
                "asset_id": file_insert.excluded.asset_id,
                "updated_at": func.now(),
            },
        )
    )
    return int(asset_id)


def _load_assets(conn: Connection, *where) -> list[Asset]:
    stmt = (
        select(asset_files, assets.c.group_key, assets.c.state)
        .join(assets, assets.c.id == asset_files.c.asset_id)
        .where(asset_files.c.missing_since.is_(None), *where)
        .order_by(assets.c.group_key, assets.c.id, asset_files.c.rel_path)
    )
    grouped: dict[int, list[Mapping]] = defaultdict(list)
    for row in conn.execute(stmt).mappings():
        grouped[row["asset_id"]].append(row)
    return [
        Asset(
            id=asset_id,
            library_id=rows[0]["library_id"],
            group_key=rows[0]["group_key"],
            state=rows[0]["state"],
            files=[AssetFile.model_validate(dict(r)) for r in rows],
        )
        for asset_id, rows in grouped.items()
    ]


def get_asset(conn: Connection, asset_id: int) -> Asset | None:
    found = _load_assets(conn, assets.c.id == asset_id)
    return found[0] if found else None


def list_active_assets(conn: Connection, library_id: int) -> list[Asset]:
    """Aktywne zasoby biblioteki z plikami, które były na dysku przy ostatnim skanie."""
    return _load_assets(
        conn, assets.c.library_id == library_id, assets.c.state == AssetState.ACTIVE.value
    )


def list_assets_in_transit(conn: Connection, library_id: int) -> list[Asset]:
    """Zasoby przeniesione częściowo albo w trakcie przenoszenia: do naprawy przez moduł kosza."""
    return _load_assets(
        conn, assets.c.library_id == library_id, assets.c.state == AssetState.IN_TRANSIT.value
    )


def mark_files_missing(conn: Connection, file_ids: Sequence[int]) -> int:
    """Oznacza pliki, których nie ma już na dysku. Zwraca liczbę oznaczonych.

    Dotyczy tylko aktywnych zasobów. Plik, który wróci, skan zapisze jako nowy wiersz.
    """
    if not file_ids:
        return 0
    active = select(assets.c.id).where(assets.c.state == AssetState.ACTIVE.value)
    return conn.execute(
        update(asset_files)
        .where(
            # Jeden parametr-tablica: IN z tysiącami wartości przekracza limit parametrów.
            asset_files.c.id == any_(literal(list(file_ids), ARRAY(BigInteger))),
            asset_files.c.missing_since.is_(None),
            asset_files.c.asset_id.in_(active),
        )
        .values(missing_since=func.now(), updated_at=func.now())
    ).rowcount


def list_exact_duplicates(conn: Connection, library_id: int) -> list[ExactDuplicateGroup]:
    """Grupy aktywnych zasobów o identycznej zawartości.

    Zasób to zbiór `content_hash` wszystkich jego plików, razem z wideo i edycjami AAE. Tagi się
    nie liczą: `content_hash` je pomija, a pliki XMP nie wchodzą do zbioru. Grupę wyznacza
    zbiór, który nie zawiera się w żadnym większym. Trafiają do niej zasoby o tym samym zbiorze
    (`complete`) i o jego podzbiorach (`partial`). Zasób pasujący do kilku grup trafia tylko do
    pierwszej. Zasoby z plikiem bez `content_hash` są pomijane, bo nie wiadomo, co zawierają.
    """
    shared = (
        select(asset_files.c.content_hash)
        .join(assets, assets.c.id == asset_files.c.asset_id)
        .where(
            assets.c.library_id == library_id,
            assets.c.state == AssetState.ACTIVE.value,
            asset_files.c.content_hash.is_not(None),
            asset_files.c.missing_since.is_(None),
        )
        .group_by(asset_files.c.content_hash)
        .having(func.count(asset_files.c.asset_id.distinct()) > 1)
    )
    candidates = _load_assets(
        conn,
        assets.c.state == AssetState.ACTIVE.value,
        assets.c.library_id == library_id,
        assets.c.id.in_(
            select(asset_files.c.asset_id).where(asset_files.c.content_hash.in_(shared))
        ),
    )
    return group_exact_duplicates(candidates)


def group_exact_duplicates(candidates: Sequence[Asset]) -> list[ExactDuplicateGroup]:
    """Część `list_exact_duplicates` bez bazy: grupuje podane zasoby."""
    by_content: dict[frozenset[str], list[Asset]] = defaultdict(list)
    for asset in candidates:
        hashes = {f.content_hash for f in asset.files if not f.is_tag_file}
        if hashes and None not in hashes:
            by_content[frozenset(hashes)].append(asset)

    by_hash: dict[str, set[frozenset[str]]] = defaultdict(set)
    for content in by_content:
        for sha in content:
            by_hash[sha].add(content)

    def related(content: frozenset[str]) -> set[frozenset[str]]:
        return set().union(*(by_hash[sha] for sha in content))

    groups: list[ExactDuplicateGroup] = []
    used: set[frozenset[str]] = set()
    for content, complete in by_content.items():
        neighbours = related(content)
        if any(content < other for other in neighbours):
            continue  # zawiera się w większym zbiorze, trafi do jego grupy
        subsets = [c for c in by_content if c in neighbours and c < content and c not in used]
        used.update(subsets)
        partial = [asset for c in subsets for asset in by_content[c]]
        if len(complete) + len(partial) >= 2:
            groups.append(ExactDuplicateGroup(complete=complete, partial=partial))
    return groups


# --- dziennik operacji ----------------------------------------------------------------------


def _refresh_asset_state(conn: Connection, asset_id: int) -> None:
    """Wylicza stan zasobu z otwartych operacji jego plików."""
    open_states = list(
        conn.execute(
            select(file_operations.c.state).where(
                file_operations.c.asset_id == asset_id,
                file_operations.c.state.in_([*_UNFINISHED, OperationState.MOVED.value]),
            )
        ).scalars()
    )
    file_count = conn.execute(
        select(func.count()).where(
            asset_files.c.asset_id == asset_id, asset_files.c.missing_since.is_(None)
        )
    ).scalar_one()
    if not open_states:
        state = AssetState.ACTIVE
    elif len(open_states) == file_count and set(open_states) == {OperationState.MOVED.value}:
        state = AssetState.TRASHED
    else:
        state = AssetState.IN_TRANSIT
    conn.execute(
        update(assets)
        .where(assets.c.id == asset_id)
        .values(state=state.value, updated_at=func.now())
    )


def _operations(conn: Connection, *where) -> list[FileOperation]:
    stmt = select(file_operations).where(*where).order_by(file_operations.c.id)
    return [FileOperation.model_validate(dict(r)) for r in conn.execute(stmt).mappings()]


def _require_free_paths(
    conn: Connection, library_id: int, asset_id: int, paths: Sequence[str]
) -> None:
    """Odrzuca zajęty cel PRZED `rename`, a nie dopiero przy zapisie wyniku.

    Sprawdza tylko bazę. Czy celu nie ma na dysku, sprawdza moduł kosza.
    """
    if len(set(paths)) != len(paths):
        raise ValueError("ścieżki docelowe plików zasobu powtarzają się")
    known = conn.execute(
        select(asset_files.c.rel_path).where(
            asset_files.c.library_id == library_id,
            asset_files.c.rel_path.in_(paths),
            asset_files.c.missing_since.is_(None),
        )
    ).scalars()
    planned = conn.execute(
        select(file_operations.c.dst_path)
        .join(assets, assets.c.id == file_operations.c.asset_id)
        .where(
            assets.c.library_id == library_id,
            assets.c.id != asset_id,
            file_operations.c.state == OperationState.MOVING.value,
            file_operations.c.dst_path.in_(paths),
        )
    ).scalars()
    if taken := sorted({*known, *planned}):
        raise AssetBusyError(f"ścieżki są już zajęte: {taken}")


def begin_trash(
    conn: Connection,
    asset_id: int,
    destinations: Mapping[int, str],
    reason: str,
    batch_id: UUID | None = None,
) -> list[FileOperation]:
    """Zapisuje zamiar przeniesienia CAŁEGO zasobu. Nie dotyka plików.

    `destinations`: `asset_files.id` -> ścieżka w koszu, dla każdego pliku zasobu. Wspólny
    `batch_id` łączy zasoby z jednej akcji użytkownika. Zatwierdź transakcję przed `rename`.
    """
    _require_transaction(conn)
    state = conn.execute(
        select(assets.c.state).where(assets.c.id == asset_id).with_for_update()
    ).scalar_one_or_none()
    if state != AssetState.ACTIVE:
        raise AssetBusyError(f"zasób {asset_id} ma stan {state}, a nie active")
    asset = get_asset(conn, asset_id)
    if asset is None:
        raise ValueError(f"zasób {asset_id} nie ma plików")
    if {f.id for f in asset.files} != set(destinations):
        raise ValueError("trzeba podać cel dla każdego pliku zasobu i dla żadnego innego")
    missing = [f.rel_path for f in asset.files if f.sha256 is None]
    if missing:
        raise ValueError(f"brak sha256, nie można bezpiecznie przenieść: {missing}")

    _require_free_paths(conn, asset.library_id, asset_id, list(destinations.values()))

    batch = batch_id or uuid4()
    ids = conn.execute(
        pg_insert(file_operations)
        .values(
            [
                {
                    "batch_id": batch,
                    "asset_id": asset_id,
                    "asset_file_id": f.id,
                    "src_path": f.rel_path,
                    "dst_path": check_rel_path(destinations[f.id]),
                    "sha256": f.sha256,
                    "reason": reason,
                    "state": OperationState.MOVING.value,
                }
                for f in asset.files
            ]
        )
        .returning(file_operations.c.id)
    ).scalars()
    created = _operations(conn, file_operations.c.id.in_(list(ids)))
    _refresh_asset_state(conn, asset_id)
    return created


def begin_restore(conn: Connection, asset_id: int) -> list[FileOperation]:
    """Zapisuje zamiar cofnięcia: wszystkie przeniesione pliki zasobu wracają na miejsce.

    Działa też dla zasobu przeniesionego częściowo. Rzuca `AssetBusyError`, gdy któryś plik jest
    w trakcie przenoszenia albo dawne miejsce zajął nowy zasób.
    """
    _require_transaction(conn)
    group_key, library_id = conn.execute(
        select(assets.c.group_key, assets.c.library_id)
        .where(assets.c.id == asset_id)
        .with_for_update()
    ).one()
    occupied = conn.execute(
        select(assets.c.id).where(
            assets.c.library_id == library_id,
            assets.c.group_key == group_key,
            assets.c.id != asset_id,
            assets.c.state != AssetState.TRASHED.value,
        )
    ).scalar_one_or_none()
    if occupied is not None:
        raise AssetBusyError(f"dawne miejsce zasobu {asset_id} zajmuje zasób {occupied}")
    ops = _operations(
        conn,
        file_operations.c.asset_id == asset_id,
        file_operations.c.state.in_([*_UNFINISHED, OperationState.MOVED.value]),
    )
    if not ops or any(o.state != OperationState.MOVED for o in ops):
        raise AssetBusyError(f"zasób {asset_id} nie ma ukończonego przeniesienia do cofnięcia")
    _require_free_paths(conn, library_id, asset_id, [o.src_path for o in ops])
    ids = [o.id for o in ops]
    conn.execute(
        update(file_operations)
        .where(file_operations.c.id.in_(ids))
        .values(state=OperationState.RESTORING.value, error=None, updated_at=func.now())
    )
    _refresh_asset_state(conn, asset_id)
    return _operations(conn, file_operations.c.id.in_(ids))


def _locked_unfinished(conn: Connection, operation_id: int) -> FileOperation:
    _require_transaction(conn)
    asset_id = conn.execute(
        select(file_operations.c.asset_id).where(file_operations.c.id == operation_id)
    ).scalar_one_or_none()
    if asset_id is None:
        raise OperationStateError(f"operacja {operation_id} nie istnieje")
    # Blokada zasobu: stan liczony z wielu operacji nie może się ścigać.
    conn.execute(select(assets.c.id).where(assets.c.id == asset_id).with_for_update())
    [op] = _operations(conn, file_operations.c.id == operation_id)
    if op.state.value not in _UNFINISHED:
        raise OperationStateError(f"operacja {operation_id} ma już stan {op.state}")
    return op


def _set_operation(
    conn: Connection, op: FileOperation, state: OperationState, error: str | None
) -> None:
    conn.execute(
        update(file_operations)
        .where(file_operations.c.id == op.id)
        .values(state=state.value, error=error, updated_at=func.now())
    )
    _refresh_asset_state(conn, op.asset_id)


def finish_operation(conn: Connection, operation_id: int) -> None:
    """Plik JEST już w miejscu docelowym: `moving` -> `moved`, `restoring` -> `restored`."""
    op = _locked_unfinished(conn, operation_id)
    moving = op.state is OperationState.MOVING
    conn.execute(
        update(asset_files)
        .where(asset_files.c.id == op.asset_file_id)
        .values(rel_path=op.dst_path if moving else op.src_path, updated_at=func.now())
    )
    _set_operation(conn, op, OperationState.MOVED if moving else OperationState.RESTORED, None)


def fail_operation(conn: Connection, operation_id: int, error: str) -> None:
    """Plik ZOSTAŁ w miejscu sprzed operacji: `moving` -> `failed`, `restoring` -> `moved`."""
    op = _locked_unfinished(conn, operation_id)
    moving = op.state is OperationState.MOVING
    _set_operation(conn, op, OperationState.FAILED if moving else OperationState.MOVED, error)


def list_unfinished_operations(conn: Connection, library_id: int) -> list[FileOperation]:
    """Operacje przerwane w połowie (`moving`, `restoring`), do uzgodnienia z dyskiem."""
    return _operations(
        conn,
        file_operations.c.state.in_(_UNFINISHED),
        file_operations.c.asset_id.in_(
            select(assets.c.id).where(assets.c.library_id == library_id)
        ),
    )


def list_operations(conn: Connection, library_id: int, limit: int = 200) -> list[FileOperation]:
    """Historia operacji, od najnowszej."""
    stmt = (
        select(file_operations)
        .join(assets, assets.c.id == file_operations.c.asset_id)
        .where(assets.c.library_id == library_id)
        .order_by(file_operations.c.id.desc())
        .limit(limit)
    )
    return [FileOperation.model_validate(dict(r)) for r in conn.execute(stmt).mappings()]
