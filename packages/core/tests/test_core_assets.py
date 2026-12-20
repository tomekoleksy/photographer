"""Zasoby, grupy duplikatów i dziennik operacji (v3)."""

from datetime import UTC, datetime

import pytest
from photo_core import (
    Asset,
    AssetBusyError,
    AssetFile,
    AssetState,
    CoreSettings,
    FileRole,
    OperationState,
    OperationStateError,
    begin_restore,
    begin_trash,
    connect,
    ensure_library,
    fail_operation,
    finish_operation,
    get_asset,
    group_exact_duplicates,
    list_active_assets,
    list_exact_duplicates,
    list_operations,
    list_unfinished_operations,
    mark_files_missing,
    transaction,
    upsert_asset,
)
from pydantic import ValidationError
from sqlalchemy import Connection

MTIME = datetime(2024, 5, 1, 12, 0, tzinfo=UTC)
ROLES = {
    "jpg": FileRole.JPEG,
    "heic": FileRole.HEIC,
    "raf": FileRole.RAW,
    "mov": FileRole.LIVE_VIDEO,
    "xmp": FileRole.SIDECAR,
    "aae": FileRole.SIDECAR,
}


def _file(path: str, content: str | None, **kw) -> AssetFile:
    """`content` to jedna cyfra hex, z której powstają oba hasze."""
    kw.setdefault("content_hash", content * 64 if content else None)
    return AssetFile(
        rel_path=path,
        role=ROLES[path.rsplit(".", 1)[1].lower()],
        size_bytes=10,
        mtime=MTIME,
        sha256=content * 64 if content else None,
        **kw,
    )


def _asset(id_: int, **files: str | None) -> Asset:
    return Asset(
        id=id_,
        library_id=1,
        group_key=f"k{id_}",
        state=AssetState.ACTIVE,
        files=[_file(f"{id_}/a.{ext}", c) for ext, c in files.items()],
    )


def _ids(assets: list[Asset]) -> list[int]:
    return [a.id for a in assets]


# --- bez bazy -------------------------------------------------------------------------------


def test_identical_pairs_are_both_complete() -> None:
    [g] = group_exact_duplicates([_asset(1, raf="a", jpg="b"), _asset(2, raf="a", jpg="b")])
    assert (_ids(g.complete), g.partial) == ([1, 2], [])


def test_lone_jpg_is_partial_and_pair_is_complete() -> None:
    [g] = group_exact_duplicates([_asset(1, jpg="b"), _asset(2, raf="a", jpg="b")])
    assert (_ids(g.complete), _ids(g.partial)) == ([2], [1])


def test_heic_without_live_video_is_partial() -> None:
    [g] = group_exact_duplicates([_asset(1, heic="a"), _asset(2, heic="a", mov="c")])
    assert (_ids(g.complete), _ids(g.partial)) == ([2], [1])


def test_same_jpg_with_different_raw_is_not_a_duplicate() -> None:
    assert group_exact_duplicates([_asset(1, raf="a", jpg="b"), _asset(2, raf="c", jpg="b")]) == []


def test_tags_do_not_matter_but_edits_do() -> None:
    plain, tagged = _asset(1, jpg="b"), _asset(2, jpg="b", xmp="1")
    other_tags = _asset(3, jpg="b", xmp="2")
    embedded = _asset(4, jpg="b")
    embedded.files[0].sha256 = "e" * 64  # tag wpisany w JPEG: inny plik, ta sama treść
    [g] = group_exact_duplicates([plain, tagged, other_tags, embedded])
    assert _ids(g.complete) == [1, 2, 3, 4]

    assert group_exact_duplicates([_asset(1, jpg="b", aae="1"), _asset(2, jpg="b", aae="2")]) == []


def test_partial_asset_lands_in_one_group_only() -> None:
    groups = group_exact_duplicates(
        [_asset(1, jpg="b"), _asset(2, raf="a", jpg="b"), _asset(3, raf="c", jpg="b")]
    )
    assert sum(_ids(g.assets).count(1) for g in groups) == 1


def test_asset_with_unknown_content_is_skipped() -> None:
    assert group_exact_duplicates([_asset(1, jpg="b"), _asset(2, jpg="b", raf=None)]) == []


def test_preview_prefers_jpeg_over_raw() -> None:
    preview = _asset(1, raf="a", jpg="b").preview_file
    assert preview is not None and preview.role is FileRole.JPEG
    assert _asset(1, mov="a").preview_file is None


def test_settings_validate_library(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "postgresql://x/y"
    assert CoreSettings(_env_file=None, photo_db_url=url).photo_trash_dir == "_kosz"
    for bad in ({"photo_trash_dir": "../kosz"}, {"photo_library_root": "zdjecia"}):
        with pytest.raises(ValidationError):
            CoreSettings(_env_file=None, photo_db_url=url, **bad)


# --- z bazą ---------------------------------------------------------------------------------

docker = pytest.mark.docker


@pytest.fixture
def lib(db: Connection) -> int:
    return ensure_library(db, "test")


def _pair(pg_url: str, lib: int, folder: str = "a", raw: str = "a", jpg: str = "b") -> int:
    with transaction(pg_url) as tx:
        return upsert_asset(
            tx,
            lib,
            f"{folder}/dsc1",
            [_file(f"{folder}/DSC1.RAF", raw), _file(f"{folder}/DSC1.JPG", jpg)],
        )


def _trash(pg_url: str, asset_id: int):
    with transaction(pg_url) as tx:
        asset = get_asset(tx, asset_id)
        dst = {f.id: f"_kosz/{f.rel_path}" for f in asset.files}
        return begin_trash(tx, asset_id, dst, "duplikat")


def _finish(pg_url: str, *op_ids: int) -> None:
    for op_id in op_ids:
        with transaction(pg_url) as tx:
            finish_operation(tx, op_id)


@docker
def test_upsert_asset_is_idempotent(db: Connection, pg_url: str, lib: int) -> None:
    assert ensure_library(db, "test") == lib
    first = _pair(pg_url, lib)
    assert _pair(pg_url, lib, jpg="c") == first
    asset = get_asset(db, first)
    assert [(f.rel_path, f.sha256[0]) for f in asset.files] == [
        ("a/DSC1.JPG", "c"),
        ("a/DSC1.RAF", "a"),
    ]
    assert _ids(list_active_assets(db, lib)) == [first]


@docker
def test_upsert_asset_roundtrips_features(db: Connection, pg_url: str, lib: int) -> None:
    file = _file(
        "x.jpg",
        "d",
        phash="ff00",
        dhash="00ff",
        width=4,
        height=3,
        brightness=1.5,
        contrast=2.5,
        sharpness=3.5,
        origin_hints=["WA"],
        is_animated=True,
        error="e",
    )
    with transaction(pg_url) as tx:
        asset_id = upsert_asset(tx, lib, "x", [file])
    [saved] = get_asset(db, asset_id).files
    assert saved.model_dump(exclude={"id", "asset_id"}) == file.model_dump(
        exclude={"id", "asset_id"}
    )


@docker
def test_multi_row_functions_reject_autocommit(pg_url: str, lib: int) -> None:
    with connect(pg_url) as conn, pytest.raises(ValueError, match="transakcji"):
        upsert_asset(conn, lib, "x", [_file("x.jpg", "a")])


@docker
def test_duplicates_are_limited_to_library(db: Connection, pg_url: str, lib: int) -> None:
    a, b = _pair(pg_url, lib, "a"), _pair(pg_url, lib, "b")
    _pair(pg_url, ensure_library(db, "inna"), "c")
    [group] = list_exact_duplicates(db, lib)
    assert _ids(group.complete) == [a, b]


@docker
def test_trash_and_restore_whole_asset(db: Connection, pg_url: str, lib: int) -> None:
    a, _ = _pair(pg_url, lib, "a"), _pair(pg_url, lib, "b")
    ops = _trash(pg_url, a)
    assert len({o.batch_id for o in ops}) == 1
    assert get_asset(db, a).state is AssetState.IN_TRANSIT
    assert len(list_unfinished_operations(db, lib)) == 2
    assert list_exact_duplicates(db, lib) == []

    _finish(pg_url, *[o.id for o in ops])
    trashed = get_asset(db, a)
    assert trashed.state is AssetState.TRASHED
    assert [f.rel_path for f in trashed.files] == ["_kosz/a/DSC1.JPG", "_kosz/a/DSC1.RAF"]
    assert list_unfinished_operations(db, lib) == []

    with transaction(pg_url) as tx:
        back = begin_restore(tx, a)
    _finish(pg_url, *[o.id for o in back])
    restored = get_asset(db, a)
    assert restored.state is AssetState.ACTIVE
    assert [f.rel_path for f in restored.files] == ["a/DSC1.JPG", "a/DSC1.RAF"]
    assert len(list_exact_duplicates(db, lib)) == 1
    assert {o.state for o in list_operations(db, lib)} == {OperationState.RESTORED}

    again = _trash(pg_url, a)  # po cofnięciu można przenieść ponownie
    assert {o.state for o in again} == {OperationState.MOVING}


@docker
def test_partial_failure_keeps_asset_out_of_duplicates_until_restored(
    db: Connection, pg_url: str, lib: int
) -> None:
    a, _ = _pair(pg_url, lib, "a"), _pair(pg_url, lib, "b")
    ok, bad = _trash(pg_url, a)
    _finish(pg_url, ok.id)
    with transaction(pg_url) as tx:
        fail_operation(tx, bad.id, "brak uprawnień")
    assert get_asset(db, a).state is AssetState.IN_TRANSIT
    assert list_exact_duplicates(db, lib) == []
    with pytest.raises(AssetBusyError):
        _pair(pg_url, lib, "a")  # skan nie nadpisuje zasobu w połowie drogi

    with transaction(pg_url) as tx:
        [back] = begin_restore(tx, a)
    _finish(pg_url, back.id)
    assert get_asset(db, a).state is AssetState.ACTIVE


@docker
def test_failed_restore_stays_in_trash(db: Connection, pg_url: str, lib: int) -> None:
    a = _pair(pg_url, lib)
    _finish(pg_url, *[o.id for o in _trash(pg_url, a)])
    with transaction(pg_url) as tx:
        back = begin_restore(tx, a)
    for op in back:
        with transaction(pg_url) as tx:
            fail_operation(tx, op.id, "x")
    assert get_asset(db, a).state is AssetState.TRASHED


@docker
def test_finish_twice_is_rejected(db: Connection, pg_url: str, lib: int) -> None:
    op, _ = _trash(pg_url, _pair(pg_url, lib))
    _finish(pg_url, op.id)
    for op_id in (op.id, 999_999):
        with pytest.raises(OperationStateError):
            _finish(pg_url, op_id)


@docker
def test_begin_trash_requires_every_file_and_free_targets(
    db: Connection, pg_url: str, lib: int
) -> None:
    a, b = _pair(pg_url, lib, "a"), _pair(pg_url, lib, "b")
    files = get_asset(db, a).files
    cases = [
        ({files[0].id: "_kosz/x.jpg"}, ValueError),
        ({f.id: "_kosz/ten-sam" for f in files}, ValueError),
        ({f.id: f"../{i}" for i, f in enumerate(files)}, ValueError),
        ({files[0].id: "b/DSC1.JPG", files[1].id: "_kosz/y"}, AssetBusyError),
    ]
    for destinations, error in cases:
        with pytest.raises(error), transaction(pg_url) as tx:
            begin_trash(tx, a, destinations, "test")
    assert get_asset(db, a).state is AssetState.ACTIVE

    planned = _trash(pg_url, b)[0].dst_path
    with pytest.raises(AssetBusyError), transaction(pg_url) as tx:
        begin_trash(tx, a, {files[0].id: planned, files[1].id: "_kosz/z"}, "test")


@docker
def test_begin_trash_rejects_file_without_hash(pg_url: str, lib: int) -> None:
    with transaction(pg_url) as tx:
        asset_id = upsert_asset(tx, lib, "x", [_file("x.jpg", None)])
    with pytest.raises(ValueError, match="sha256"):
        _trash(pg_url, asset_id)


@docker
def test_new_asset_in_old_place_blocks_restore(db: Connection, pg_url: str, lib: int) -> None:
    old = _pair(pg_url, lib)
    _finish(pg_url, *[o.id for o in _trash(pg_url, old)])
    new = _pair(pg_url, lib)
    assert new != old
    with pytest.raises(AssetBusyError), transaction(pg_url) as tx:
        begin_restore(tx, old)
    assert get_asset(db, old).state is AssetState.TRASHED


@docker
def test_missing_file_leaves_duplicates_and_frees_its_path(
    db: Connection, pg_url: str, lib: int
) -> None:
    a, b = _pair(pg_url, lib, "a"), _pair(pg_url, lib, "b")
    raw = next(f for f in get_asset(db, a).files if f.role is FileRole.RAW)
    assert mark_files_missing(db, [raw.id]) == 1
    assert mark_files_missing(db, [raw.id]) == 0
    [group] = list_exact_duplicates(db, lib)
    assert (_ids(group.complete), _ids(group.partial)) == ([b], [a])

    assert _pair(pg_url, lib, "a") == a  # plik wrócił: nowy wiersz pod tą samą ścieżką
    [group] = list_exact_duplicates(db, lib)
    assert _ids(group.complete) == [a, b]


@docker
def test_trashed_files_are_not_marked_missing(db: Connection, pg_url: str, lib: int) -> None:
    a = _pair(pg_url, lib)
    _finish(pg_url, *[o.id for o in _trash(pg_url, a)])
    assert mark_files_missing(db, [f.id for f in get_asset(db, a).files]) == 0
