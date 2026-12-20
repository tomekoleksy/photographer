"""Komenda `photo-scan`: skan biblioteki z `PHOTO_LIBRARY_ROOT` do modelu zasobów."""

from __future__ import annotations

import argparse
import logging
import sys
import time

from photo_core import (
    apply_migrations,
    ensure_library,
    list_exact_duplicates,
    load_settings,
    make_engine,
)

from photo_scanner.library_scan import ScanAborted, scan_library


def _progress(done: int, total: int) -> None:
    print(f"\r  zasoby: {done}/{total}", end="" if done < total else "\n", flush=True)


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="photo-scan", description=__doc__).parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    settings = load_settings()
    if settings.photo_library_root is None:
        print("Błąd: ustaw PHOTO_LIBRARY_ROOT w pliku .env.", file=sys.stderr)
        return 2

    engine = make_engine()
    try:
        apply_migrations(engine)
        print(f"Skanuję {settings.photo_library_root} (tylko odczyt)")
        start = time.monotonic()
        report = scan_library(
            settings.photo_library_root,
            settings.photo_library_name,
            settings.photo_trash_dir,
            settings.photo_cache_dir,
            engine.begin,
            on_progress=_progress,
        )
        seconds = time.monotonic() - start
        with engine.begin() as conn:
            library_id = ensure_library(conn, settings.photo_library_name)
            groups = list_exact_duplicates(conn, library_id)
    except ScanAborted as exc:
        print(f"Skan przerwany: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()

    print(f"Gotowe w {seconds:.0f} s")
    print(f"  pliki:                        {report.files}")
    print(f"  zasoby:                       {report.assets}")
    print(f"    zapisane:                   {report.saved}")
    print(f"    bez zmian:                  {report.unchanged}")
    print(f"    nieodczytane (do ponowienia): {report.unreadable}")
    print(f"    zajęte przenoszeniem:       {report.busy}")
    print(f"  pliki niedekodowalne:         {report.undecodable}")
    print(f"  pominięte wideo i sidecary:   {report.skipped_files}")
    print(f"  pliki, które zniknęły:        {report.missing}")
    print(f"  grupy dokładnych duplikatów:  {len(groups)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
