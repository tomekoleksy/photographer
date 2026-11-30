"""Czysta logika raportów: grupy `sha256`, pary bliskich kopii `phash`, kandydaci jakościowi.

Moduł nie łączy się z bazą ani nie dotyka dysku. Wejściem są rekordy `PhotoRecord`
(bez błędów, zob. `records.load_active_records`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations

from photo_core import PhotoRecord

REASON_DUPLICATE_SHA256 = "duplicate_sha256"
REASON_NEAR_DUPLICATE = "near_duplicate_phash"
REASON_ANIMATED = "animated"
REASON_UNIFORM = "uniform"
REASON_BLURRED = "blurred"

# Kolejność = priorytet, gdy jeden plik pasuje do kilku powodów jakościowych.
QUALITY_REASONS: tuple[str, ...] = (REASON_ANIMATED, REASON_UNIFORM, REASON_BLURRED)
ALL_REASONS: tuple[str, ...] = (REASON_DUPLICATE_SHA256, REASON_NEAR_DUPLICATE, *QUALITY_REASONS)

# Domyślne progi (punkt wyjścia, do skalibrowania na własnych zdjęciach):
# - pHash: 10 bitów z 64 to typowo kopie po przeskalowaniu/rekompresji (zadanie T3).
# - kontrast = odchylenie standardowe jasności w skali 0..255; poniżej 10 obraz jest
#   praktycznie jednolity (czysta ściana, niebo, ekran w jednym kolorze).
# - ostrość = wariancja Laplasjanu; poniżej 50 to zwykle rozmycie. Wartość jest zaniżona
#   celowo, bo wynik trafia do przeglądu, a nie do usunięcia.
DEFAULT_PHASH_MAX_DISTANCE = 10
DEFAULT_MIN_CONTRAST = 10.0
DEFAULT_MIN_SHARPNESS = 50.0


@dataclass(frozen=True)
class Thresholds:
    phash_max_distance: int = DEFAULT_PHASH_MAX_DISTANCE
    min_contrast: float = DEFAULT_MIN_CONTRAST
    min_sharpness: float = DEFAULT_MIN_SHARPNESS

    def __post_init__(self) -> None:
        if not 0 <= self.phash_max_distance <= 64:
            raise ValueError("próg pHash musi być w zakresie 0..64")
        if self.min_contrast < 0 or self.min_sharpness < 0:
            raise ValueError("progi kontrastu i ostrości nie mogą być ujemne")


@dataclass(frozen=True)
class PhashPair:
    left: PhotoRecord
    right: PhotoRecord
    distance: int


@dataclass(frozen=True)
class QualityFlag:
    reason: str
    record: PhotoRecord


@dataclass(frozen=True)
class Analysis:
    thresholds: Thresholds
    records: list[PhotoRecord]
    sha_groups: list[list[PhotoRecord]]  # posortowane; element 0 to kanoniczny plik
    pairs: list[PhashPair]  # bez par o identycznym sha256
    flags: list[QualityFlag]


def record_key(record: PhotoRecord) -> str:
    """Klucz tożsamości rekordu: ścieżka (unikalna w bazie)."""
    return str(record.path)


def canonical_key(record: PhotoRecord) -> tuple:
    """Kolejność wyboru pliku kanonicznego: najstarszy mtime, najkrótsza ścieżka, leksykalnie."""
    return (record.mtime, len(str(record.path)), str(record.path))


def sha256_groups(records: Iterable[PhotoRecord]) -> list[list[PhotoRecord]]:
    """Grupy identycznych plików (>= 2 rekordy o tym samym `sha256`)."""
    by_sha: dict[str, list[PhotoRecord]] = defaultdict(list)
    for record in records:
        if record.sha256:
            by_sha[record.sha256].append(record)
    groups = [sorted(members, key=canonical_key) for members in by_sha.values() if len(members) > 1]
    groups.sort(key=lambda group: group[0].sha256 or "")
    return groups


def phash_pairs(records: Iterable[PhotoRecord], max_distance: int) -> list[PhashPair]:
    """Pary rekordów o odległości Hamminga pHash <= `max_distance`.

    Pary o identycznym `sha256` są pomijane (to duplikaty sha256, nie bliskie kopie).
    Porównanie jest w Pythonie: najpierw po unikalnych wartościach pHash, potem rozwinięcie
    do rekordów. Złożoność to O(u^2) dla u unikalnych hashy.
    """
    if not 0 <= max_distance <= 64:
        raise ValueError("próg pHash musi być w zakresie 0..64")

    groups: dict[tuple[int, int], list[PhotoRecord]] = defaultdict(list)
    for record in records:
        if record.phash:
            groups[(len(record.phash), int(record.phash, 16))].append(record)

    pairs: list[PhashPair] = []

    def add(left: PhotoRecord, right: PhotoRecord, distance: int) -> None:
        if left.sha256 and left.sha256 == right.sha256:
            return
        first, second = sorted((left, right), key=record_key)
        pairs.append(PhashPair(left=first, right=second, distance=distance))

    keys = list(groups)
    for index, key in enumerate(keys):
        # Ten sam hash: odległość 0.
        for left, right in combinations(groups[key], 2):
            add(left, right, 0)
        for other in keys[index + 1 :]:
            if other[0] != key[0]:
                continue
            distance = (key[1] ^ other[1]).bit_count()
            if distance <= max_distance:
                for left in groups[key]:
                    for right in groups[other]:
                        add(left, right, distance)

    pairs.sort(key=lambda pair: (record_key(pair.left), record_key(pair.right)))
    return pairs


def quality_flags(records: Iterable[PhotoRecord], thresholds: Thresholds) -> list[QualityFlag]:
    """Kandydaci do przeglądu: GIF, jednolite (niski kontrast), rozmazane (niska ostrość)."""
    flags: list[QualityFlag] = []
    for record in records:
        if record.is_animated:
            flags.append(QualityFlag(REASON_ANIMATED, record))
        if record.contrast is not None and record.contrast < thresholds.min_contrast:
            flags.append(QualityFlag(REASON_UNIFORM, record))
        if record.sharpness is not None and record.sharpness < thresholds.min_sharpness:
            flags.append(QualityFlag(REASON_BLURRED, record))
    return flags


def analyze(records: list[PhotoRecord], thresholds: Thresholds) -> Analysis:
    """Wszystkie raporty naraz. Nie modyfikuje rekordów ani plików."""
    return Analysis(
        thresholds=thresholds,
        records=list(records),
        sha_groups=sha256_groups(records),
        pairs=phash_pairs(records, thresholds.phash_max_distance),
        flags=quality_flags(records, thresholds),
    )
