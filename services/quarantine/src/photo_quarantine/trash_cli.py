"""Komenda `photo-trash`: duplikaty, kosz i cofanie z terminala. Bez `--apply` tylko podgląd."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from photo_core import (
    OperationState,
    apply_migrations,
    ensure_library,
    list_exact_duplicates,
    list_operations,
    load_settings,
    make_engine,
)

from photo_quarantine.trash import (
    AssetResult,
    Library,
    LibraryUnavailableError,
    TrashLockedError,
    move_to_trash,
    plan_trash,
    reconcile,
    restore,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="photo-trash", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("duplicates", help="pokaż grupy dokładnych duplikatów")
    move = sub.add_parser("move", help="przenieś zdjęcia o podanych numerach do kosza")
    move.add_argument("ids", type=int, nargs="+")
    move.add_argument("--apply", action="store_true", help="wykonaj (bez tego tylko podgląd)")
    back = sub.add_parser("restore", help="przywróć zdjęcia o podanych numerach z kosza")
    back.add_argument("ids", type=int, nargs="+")
    sub.add_parser("history", help="pokaż ostatnie przeniesienia")
    sub.add_parser("repair", help="dokończ przenoszenie przerwane awarią")
    return parser


def _print_results(results: Sequence[AssetResult], done: str) -> int:
    for r in results:
        if r.ok:
            print(f"  [{r.asset_id}] {r.title}: {done} ({len(r.paths)} plik., {_mb(r.size_bytes)})")
        else:
            print(f"  [{r.asset_id}] {r.title}: POMINIĘTO, {r.problem}")
    good = [r for r in results if r.ok]
    print(f"Razem: {len(good)} z {len(results)}, {_mb(sum(r.size_bytes for r in good))}")
    return 0 if len(good) == len(results) else 1


def _mb(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB"


def _duplicates(library: Library) -> int:
    with library.transaction() as tx:
        groups = list_exact_duplicates(tx, ensure_library(tx, library.name))
    for number, group in enumerate(groups, 1):
        print(f"Grupa {number}")
        for label, members in (("pełny", group.complete), ("część", group.partial)):
            for asset in members:
                files = ", ".join(f.rel_path for f in asset.files)
                print(f"  [{asset.id}] {label}: {files} ({_mb(asset.size_bytes)})")
    print(f"Grup: {len(groups)}")
    return 0


def _history(library: Library) -> int:
    labels = {
        OperationState.MOVED: "w koszu",
        OperationState.RESTORED: "przywrócone",
        OperationState.FAILED: "nieudane",
        OperationState.MOVING: "PRZERWANE",
        OperationState.RESTORING: "PRZERWANE",
    }
    with library.transaction() as tx:
        operations = list_operations(tx, ensure_library(tx, library.name))
    for op in operations:
        when = op.updated_at.astimezone()
        print(f"  {when:%Y-%m-%d %H:%M}  [{op.asset_id}] {op.src_path}: {labels[op.state]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = load_settings()
    if settings.photo_library_root is None:
        print("Błąd: ustaw PHOTO_LIBRARY_ROOT w pliku .env.", file=sys.stderr)
        return 2
    engine = make_engine()
    library = Library(
        settings.photo_library_root,
        settings.photo_library_name,
        settings.photo_trash_dir,
        engine.begin,
    )
    try:
        apply_migrations(engine)
        if args.command == "duplicates":
            return _duplicates(library)
        if args.command == "history":
            return _history(library)
        if args.command == "repair":
            problems = reconcile(library)
            print("\n".join(problems) or "Wszystko w porządku.")
            return 1 if problems else 0
        if args.command == "restore":
            return _print_results(restore(library, args.ids), "przywrócono")
        if args.apply:
            return _print_results(move_to_trash(library, args.ids, "duplikat"), "przeniesiono")
        code = _print_results(plan_trash(library, args.ids), "do przeniesienia")
        print("To tylko podgląd. Dodaj --apply, żeby przenieść.")
        return code
    except (TrashLockedError, LibraryUnavailableError) as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
