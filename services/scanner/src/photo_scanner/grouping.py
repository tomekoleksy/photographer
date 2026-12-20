"""Łączenie plików w zasoby wyłącznie na podstawie nazw. Bez dostępu do dysku.

Łączymy tylko w obrębie jednego katalogu i tej samej nazwy bez rozszerzenia:
- RAW + JPEG/HEIC z jednego naciśnięcia migawki,
- MOV obok zdjęcia (Live Photo). Samodzielne wideo jest pomijane,
- sidecary `IMG.xmp`, `IMG.jpg.xmp`, `IMG.AAE`. Osierocone są pomijane.

Kilka zdjęć o tej samej nazwie BEZ pliku RAW (np. `IMG.HEIC` i wyeksportowany `IMG.jpg`) to osobne
zasoby: można je wtedy niezależnie ocenić i przenieść.
"""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from photo_core import FileRole

ROLE_BY_SUFFIX: dict[str, FileRole] = {
    ".jpg": FileRole.JPEG,
    ".jpeg": FileRole.JPEG,
    ".heic": FileRole.HEIC,
    ".heif": FileRole.HEIC,
    ".hif": FileRole.HEIC,  # HEIF z aparatów Fuji
    ".png": FileRole.IMAGE,
    ".gif": FileRole.IMAGE,
    ".webp": FileRole.IMAGE,
    ".tif": FileRole.IMAGE,
    ".tiff": FileRole.IMAGE,
    ".raf": FileRole.RAW,
    ".dng": FileRole.RAW,
    ".mov": FileRole.LIVE_VIDEO,
    ".xmp": FileRole.SIDECAR,
    ".aae": FileRole.SIDECAR,
}

# Gdy zdjęć o tej nazwie jest kilka, MOV i sidecar należą do pierwszego z nich w tej kolejności.
_OWNER_ORDER = (FileRole.RAW, FileRole.HEIC, FileRole.JPEG, FileRole.IMAGE)


def role_of(rel_path: str) -> FileRole | None:
    return ROLE_BY_SUFFIX.get(PurePosixPath(rel_path).suffix.lower())


@dataclass(slots=True)
class FileGroup:
    """Przyszły zasób: klucz i ścieżki względne jego plików."""

    key: str
    paths: list[str] = field(default_factory=list)


def _stem_key(folder: str, stem: str) -> tuple[str, str]:
    """Aparat i telefon różnie zapisują wielkość liter i znaki złożone (NFC/NFD)."""
    return folder, unicodedata.normalize("NFC", stem).casefold()


def group_files(rel_paths: Iterable[str]) -> tuple[list[FileGroup], list[str]]:
    """Zwraca zasoby oraz pliki pominięte (samodzielne wideo, osierocone sidecary)."""
    images: dict[tuple[str, str], list[str]] = defaultdict(list)
    extras: list[str] = []
    for rel_path in sorted(rel_paths):
        role = role_of(rel_path)
        if role is None:
            continue
        pure = PurePosixPath(rel_path)
        if role in _OWNER_ORDER:
            images[_stem_key(str(pure.parent), pure.stem)].append(rel_path)
        else:
            extras.append(rel_path)

    groups: list[FileGroup] = []
    owner_by_stem: dict[tuple[str, str], FileGroup] = {}
    owner_by_name: dict[tuple[str, str], FileGroup] = {}  # dla `IMG.jpg.xmp`
    for (folder, stem), members in images.items():
        shot = [p for p in members if role_of(p) is not FileRole.IMAGE]
        has_raw = any(role_of(p) is FileRole.RAW for p in members)
        clusters = [shot] if has_raw else []
        clusters += [[p] for p in members if not (has_raw and p in shot)]
        clusters.sort(key=lambda c: min(_OWNER_ORDER.index(role_of(p)) for p in c))
        for index, cluster in enumerate(clusters):
            # Przy kilku zasobach klucz musi je rozróżnić, więc zawiera też pełną nazwę pliku.
            only = len(clusters) == 1 or (has_raw and index == 0)
            suffix = "" if only else f"|{PurePosixPath(cluster[0]).name}"
            key = f"{folder}/{stem}{suffix}"
            group = FileGroup(key=key.removeprefix("./"), paths=list(cluster))
            groups.append(group)
            owner_by_stem.setdefault((folder, stem), group)
            for path in cluster:
                owner_by_name[_stem_key(folder, PurePosixPath(path).name)] = group

    orphans: list[str] = []
    for rel_path in extras:
        pure = PurePosixPath(rel_path)
        key = _stem_key(str(pure.parent), pure.stem)
        # Najpierw dokładne `IMG.jpg.xmp`, potem `IMG.xmp`.
        owner = owner_by_name.get(key) or owner_by_stem.get(key)
        if owner is None:
            orphans.append(rel_path)
        else:
            owner.paths.append(rel_path)
    return groups, orphans
