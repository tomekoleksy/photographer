"""Wyszukiwanie plików zdjęć w katalogu (pathlib), z filtrem rozszerzeń i plików tymczasowych.

Moduł tylko czyta strukturę katalogu. Nie zapisuje ani nie usuwa niczego.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

# HEIC/HEIF dekodowane przez wtyczkę pillow-heif (rejestrowana w analysis.py).
SUPPORTED_SUFFIXES: frozenset[str] = frozenset(
    {".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff", ".heic", ".heif"}
)

TEMP_SUFFIXES: frozenset[str] = frozenset({".tmp"})
TEMP_NAMES: frozenset[str] = frozenset({".DS_Store"})
TEMP_PREFIXES: tuple[str, ...] = ("~$", "._")


def is_temporary(path: Path) -> bool:
    """Plik tymczasowy lub systemowy (lock Office, metadane macOS, `.tmp`)."""
    name = path.name
    return (
        name in TEMP_NAMES
        or name.startswith(TEMP_PREFIXES)
        or path.suffix.lower() in TEMP_SUFFIXES
    )


def is_supported_image(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_SUFFIXES and not is_temporary(path)


def iter_image_files(root: Path) -> Iterator[Path]:
    """Rekurencyjnie zwraca obsługiwane pliki zdjęć w porządku posortowanym.

    Dowiązania symboliczne są pomijane (nie podążamy poza wskazany katalog).
    """
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if is_supported_image(path):
            yield path
