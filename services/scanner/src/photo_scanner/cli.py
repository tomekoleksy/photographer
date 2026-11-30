"""Komenda `photo-scanner <katalog>`: skan katalogu zdjęć do bazy (tylko odczyt katalogu)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from photo_core import apply_migrations, connect, make_engine

from photo_scanner.scan import CoreStore, scan_directory


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="photo-scanner",
        description=(
            "Skanuje katalog zdjęć: SHA-256, pHash/dHash, statystyki i wskazówki pochodzenia."
        ),
    )
    parser.add_argument("directory", type=Path, help="katalog do przeskanowania (tylko odczyt)")
    parser.add_argument("-v", "--verbose", action="store_true", help="więcej komunikatów logu")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    root: Path = args.directory.expanduser()
    if not root.is_dir():
        print(f"Błąd: {root} nie jest katalogiem.", file=sys.stderr)
        return 2

    # Migracje idą przez Engine (własna transakcja). Połączenie AUTOCOMMIT z connect()
    # nie nadaje się do apply_migrations (core wymaga transakcji).
    engine = make_engine()
    try:
        applied = apply_migrations(engine)
    finally:
        engine.dispose()
    if applied:
        print(f"Zastosowano migracje: {', '.join(applied)}")

    with connect() as conn:
        summary = scan_directory(root, CoreStore(conn))

    print("Podsumowanie skanu:")
    print(f"  znalezione pliki:   {summary.seen}")
    print(f"  przetworzone:       {summary.processed}")
    print(f"  pominięte (bez zmian): {summary.skipped}")
    print(f"  błędy:              {summary.errors}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
