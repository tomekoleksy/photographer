"""Ścieżki względne wobec korzenia biblioteki.

W bazie są tylko ścieżki względne z ukośnikami `/`. Korzeń jest lokalną konfiguracją maszyny
(`PHOTO_LIBRARY_ROOT`), więc ta sama baza działa z `/Volumes/photo/...` na Macu i `/data` na NAS-ie.
Nazwy zapisujemy dokładnie tak, jak zwraca je system plików (bez normalizacji Unicode).
"""

import os
from pathlib import Path, PurePosixPath


class PathOutsideLibraryError(ValueError):
    """Ścieżka jest niepoprawna albo wychodzi poza korzeń biblioteki."""


def check_rel_path(value: str) -> str:
    """Zwraca `value`, jeśli to kanoniczna ścieżka względna bez `..`. Nie dotyka dysku."""
    pure = PurePosixPath(value)
    if (
        not value
        or "\0" in value
        or pure.is_absolute()
        or ".." in pure.parts
        or str(pure) != value
        or value == "."
    ):
        raise PathOutsideLibraryError(f"niepoprawna ścieżka względna: {value!r}")
    return value


def to_relative(root: Path, path: Path) -> str:
    """Ścieżka bezwzględna -> względna wobec `root`. Nie rozwija dowiązań."""
    try:
        rel = path.relative_to(root)
    except ValueError as exc:
        raise PathOutsideLibraryError(f"{path} leży poza biblioteką {root}") from exc
    return check_rel_path(rel.as_posix())


def resolve_in_library(root: Path, rel_path: str) -> Path:
    """Ścieżka względna -> bezwzględna, ze sprawdzeniem, że nie wychodzi poza `root`.

    Rozwija dowiązania w katalogu nadrzędnym, więc symlink prowadzący poza bibliotekę jest
    odrzucany. Sam plik nie musi istnieć (np. cel przeniesienia) i nie jest rozwijany.
    """
    real_root = Path(os.path.realpath(root))
    target = root / check_rel_path(rel_path)
    real_parent = Path(os.path.realpath(target.parent))
    if real_parent != real_root and real_root not in real_parent.parents:
        raise PathOutsideLibraryError(f"{rel_path!r} wychodzi poza bibliotekę")
    return real_parent / target.name
