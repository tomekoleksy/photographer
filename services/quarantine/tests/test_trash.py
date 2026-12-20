"""Kosz v3 na prawdziwych plikach i bazie: przenoszenie, cofanie, awarie na każdym kroku."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import photo_quarantine.trash as trash
import pytest
from photo_core import (
    AssetFile,
    AssetState,
    FileRole,
    OperationState,
    ensure_library,
    get_asset,
    list_operations,
    list_unfinished_operations,
    make_engine,
    upsert_asset,
)
from photo_quarantine.trash import (
    Library,
    LibraryUnavailableError,
    TrashLockedError,
    move_to_trash,
    plan_trash,
    reconcile,
    restore,
)

pytestmark = pytest.mark.docker

PAIR = {"heic": FileRole.HEIC, "mov": FileRole.LIVE_VIDEO, "jpg": FileRole.JPEG}


class Crash(BaseException):
    """Nagła śmierć procesu: nie łapie jej żaden `except Exception`."""


@pytest.fixture
def library(db, pg_url: str, tmp_path: Path) -> Iterator[Library]:
    root = tmp_path / "library"
    root.mkdir()
    engine = make_engine(pg_url)
    yield Library(root, "test", "_kosz", engine.begin)
    engine.dispose()


def _add(library: Library, key: str, *suffixes: str, content: str = "x") -> int:
    files = []
    for suffix in suffixes:
        data = f"{content}-{suffix}".encode()
        path = library.root / f"{key}.{suffix}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        files.append(
            AssetFile(
                rel_path=f"{key}.{suffix}",
                role=PAIR[suffix],
                size_bytes=len(data),
                mtime=path.stat().st_mtime,
                sha256=sha,
                content_hash=sha,
            )
        )
    with library.transaction() as tx:
        return upsert_asset(tx, ensure_library(tx, library.name), key, files)


@pytest.fixture
def pair(library: Library) -> tuple[int, int]:
    """Dwie identyczne kopie Live Photo: (zostaje, do kosza)."""
    return _add(library, "a/IMG", "heic", "mov"), _add(library, "b/IMG", "heic", "mov")


def _tree(library: Library) -> dict[str, bytes]:
    return {
        p.relative_to(library.root).as_posix(): p.read_bytes()
        for p in library.root.rglob("*")
        if p.is_file()
    }


def _state(library: Library, asset_id: int) -> AssetState:
    with library.transaction() as tx:
        return get_asset(tx, asset_id).state


def _unfinished(library: Library) -> int:
    with library.transaction() as tx:
        return len(list_unfinished_operations(tx, ensure_library(tx, library.name)))


def test_move_and_restore_whole_live_photo(library: Library, pair) -> None:
    _, extra = pair
    before = _tree(library)
    assert plan_trash(library, [extra])[0].ok
    assert _tree(library) == before  # podgląd niczego nie zmienia

    [result] = move_to_trash(library, [extra], "duplikat")
    assert result.ok and _state(library, extra) is AssetState.TRASHED
    after = _tree(library)
    assert sorted(after.values()) == sorted(before.values())
    assert sorted(p.split("/", 2)[2] for p in after if p.startswith("_kosz/")) == [
        "b/IMG.heic",
        "b/IMG.mov",
    ]

    [back] = restore(library, [extra])
    assert back.ok and back.paths == ["b/IMG.heic", "b/IMG.mov"]
    assert _tree(library) == before and _state(library, extra) is AssetState.ACTIVE
    assert move_to_trash(library, [extra], "znowu")[0].ok  # można powtórzyć


def test_last_complete_copy_is_protected(library: Library, pair) -> None:
    before = _tree(library)
    results = move_to_trash(library, list(pair), "duplikat")
    assert all("ostatni" in r.problem for r in results)
    assert _tree(library) == before

    single = _add(library, "c/ONE", "jpg", content="inne")
    assert "ostatni" in plan_trash(library, [single])[0].problem
    assert move_to_trash(library, [single], "nieostre", allow_last_copy=True)[0].ok


def test_partial_copy_is_not_a_keeper(library: Library) -> None:
    full = _add(library, "a/IMG", "heic", "mov")
    lone = _add(library, "b/IMG", "heic")
    assert "ostatni" in move_to_trash(library, [full], "duplikat")[0].problem
    assert move_to_trash(library, [lone], "duplikat")[0].ok


@pytest.mark.parametrize("damage", ["missing", "changed"])
@pytest.mark.parametrize("folder", ["a", "b"])
def test_stale_database_stops_the_move(library: Library, pair, damage: str, folder: str) -> None:
    """Baza zna stan z ostatniego skanu. Liczy się dysk, i dla kopii (a), i dla źródła (b)."""
    path = library.root / folder / "IMG.mov"
    path.unlink() if damage == "missing" else path.write_bytes(b"edytowane")
    before = _tree(library)
    assert not move_to_trash(library, [pair[1]], "duplikat")[0].ok
    assert _tree(library) == before and _state(library, pair[1]) is AssetState.ACTIVE


@pytest.mark.parametrize("action", ["move", "restore"])
@pytest.mark.parametrize("after_rename", [False, True])
@pytest.mark.parametrize("nth", [1, 2])
def test_crash_at_every_step(
    library: Library, pair, monkeypatch, action: str, after_rename: bool, nth: int
) -> None:
    _, extra = pair
    before = _tree(library)
    if action == "restore":
        assert move_to_trash(library, [extra], "duplikat")[0].ok
    real, calls = trash._rename, 0

    def crashing(src: Path, dst: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == nth and not after_rename:
            raise Crash
        real(src, dst)
        if calls == nth:
            raise Crash

    monkeypatch.setattr(trash, "_rename", crashing)
    with pytest.raises(Crash):
        if action == "move":
            move_to_trash(library, [extra], "duplikat")
        else:
            restore(library, [extra])
    monkeypatch.setattr(trash, "_rename", real)
    assert sorted(_tree(library).values()) == sorted(before.values())

    assert reconcile(library) == [] and _unfinished(library) == 0
    state = _state(library, extra)
    assert state in (AssetState.ACTIVE, AssetState.TRASHED)  # nigdy rozdzielony
    in_trash = [p for p in _tree(library) if p.startswith("_kosz/")]
    assert len(in_trash) == (2 if state is AssetState.TRASHED else 0)
    if state is AssetState.TRASHED:
        assert restore(library, [extra])[0].ok
    assert _tree(library) == before


def test_failed_second_file_rolls_back_the_first(library: Library, pair, monkeypatch) -> None:
    before = _tree(library)
    real = os.rename

    def flaky(src, dst) -> None:
        if str(src).endswith("b/IMG.mov"):
            raise PermissionError(13, "brak uprawnień")
        real(src, dst)

    monkeypatch.setattr(trash.os, "rename", flaky)
    [result] = move_to_trash(library, [pair[1]], "duplikat")
    assert "cofnięto" in result.problem and "brak uprawnień" in result.problem
    assert _tree(library) == before and _state(library, pair[1]) is AssetState.ACTIVE


def test_network_error_after_successful_rename(library: Library, pair, monkeypatch) -> None:
    before = _tree(library)
    real, failed = os.rename, False

    def flaky(src, dst) -> None:
        nonlocal failed
        real(src, dst)
        if not failed:
            failed = True
            raise TimeoutError(60, "przekroczono czas")

    monkeypatch.setattr(trash.os, "rename", flaky)
    assert not move_to_trash(library, [pair[1]], "duplikat")[0].ok
    assert _unfinished(library) == 1  # niepewny wynik nie jest zgadywany
    assert reconcile(library) == []
    assert _tree(library) == before and _state(library, pair[1]) is AssetState.ACTIVE


def test_restore_never_overwrites(library: Library, pair) -> None:
    assert move_to_trash(library, [pair[1]], "duplikat")[0].ok
    new = library.root / "b" / "IMG.mov"
    new.write_bytes(b"nowy plik")
    before = _tree(library)
    assert "zajęte" in restore(library, [pair[1]])[0].problem
    assert _tree(library) == before and _state(library, pair[1]) is AssetState.TRASHED


def test_reconcile_reports_what_it_cannot_decide(library: Library, pair, monkeypatch) -> None:
    def crash(src: Path, dst: Path) -> None:
        raise Crash

    with monkeypatch.context() as m:
        m.setattr(trash, "_rename", crash)
        with pytest.raises(Crash):
            move_to_trash(library, [pair[1]], "duplikat")
    (library.root / "b" / "IMG.mov").unlink()  # ktoś usunął plik poza aplikacją
    problems = reconcile(library)
    assert len(problems) == 1 and "w żadnym miejscu" in problems[0]
    assert _unfinished(library) == 1


def test_unplugged_library_changes_nothing(library: Library, pair, tmp_path: Path) -> None:
    gone = replace(library, root=tmp_path / "odłączona")
    for call in (
        lambda: move_to_trash(gone, [pair[1]], "duplikat"),
        lambda: restore(gone, [pair[1]]),
        lambda: reconcile(gone),
    ):
        with pytest.raises(LibraryUnavailableError):
            call()
    with library.transaction() as tx:
        assert list_operations(tx, ensure_library(tx, library.name)) == []


def test_only_one_move_at_a_time(library: Library, pair) -> None:
    with trash._exclusive(library), pytest.raises(TrashLockedError):
        move_to_trash(library, [pair[1]], "duplikat")
    assert move_to_trash(library, [pair[1]], "duplikat")[0].ok


def test_one_bad_asset_does_not_stop_others(library: Library, pair) -> None:
    results = move_to_trash(library, [999, pair[1], pair[1]], "duplikat")
    assert [r.ok for r in results] == [False, True]
    assert not move_to_trash(library, [pair[1]], "duplikat")[0].ok  # już w koszu
    assert "nie jest w koszu" in restore(library, [pair[0]])[0].problem


def test_cli(library: Library, pair, pg_url: str, monkeypatch, capsys) -> None:
    from photo_quarantine import trash_cli

    settings = type("S", (), {})()
    settings.photo_library_root = library.root
    settings.photo_library_name = library.name
    settings.photo_trash_dir = library.trash_dir
    monkeypatch.setattr(trash_cli, "load_settings", lambda: settings)
    monkeypatch.setattr(trash_cli, "make_engine", lambda: make_engine(pg_url))
    before = _tree(library)
    extra = str(pair[1])
    assert trash_cli.main(["duplicates"]) == 0 and "Grup: 1" in capsys.readouterr().out
    assert trash_cli.main(["move", extra]) == 0 and _tree(library) == before
    assert trash_cli.main(["move", extra, "--apply"]) == 0 and _tree(library) != before
    capsys.readouterr()
    assert trash_cli.main(["history"]) == 0 and "w koszu" in capsys.readouterr().out
    assert trash_cli.main(["restore", extra]) == 0 and _tree(library) == before
    assert trash_cli.main(["repair"]) == 0
    with library.transaction() as tx:
        ops = list_operations(tx, ensure_library(tx, library.name))
    assert {o.state for o in ops} == {OperationState.RESTORED}
