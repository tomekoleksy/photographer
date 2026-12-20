"""Stałe i enumy współdzielone przez wszystkie moduły pipeline'u.

Wartości są zapisywane w bazie jako tekst (kolumny `status`, `category`, `keep_hint`),
więc zmiana nazwy wartości to zmiana kontraktu (T1.x).
"""

from enum import StrEnum


class ProcessingStatus(StrEnum):
    """Stan przetwarzania rekordu zdjęcia (kolumna `photos.status`).

    Kolejność etapów: `scanned` (T2, hasze i statystyki) -> `embedded` (T4, wektor)
    -> `analyzed` (T5, opis/kategoria przez VLM). `error` oznacza, że etap nie powiódł się;
    treść błędu trafia do `photos.error`.
    """

    SCANNED = "scanned"
    EMBEDDED = "embedded"
    ANALYZED = "analyzed"
    ERROR = "error"


class PhotoCategory(StrEnum):
    """Kategorie wyniku analizy (kolumna `photo_analysis.category`).

    Lista jest robocza i będzie uzupełniana. Walidację robi model pydantic,
    w SQL nie ma ograniczenia CHECK, więc dodanie wartości nie wymaga migracji.

    - `receipt`: paragon lub faktura.
    - `greeting_card`: kartka z życzeniami (zwykle z komunikatora).
    - `gif`: animacja (np. GIF); zwykle wykrywana już przez skaner (`is_animated`).
    - `screenshot`: zrzut ekranu.
    - `uniform`: ujęcie niemal jednolite (np. zasłonięty obiektyw, ściana).
    - `blurred`: ujęcie mocno rozmazane.
    - `meme`: mem.
    - `document`: dokument inny niż paragon (skan, pismo, formularz).
    - `other`: nie pasuje do żadnej z powyższych kategorii.
    """

    RECEIPT = "receipt"
    GREETING_CARD = "greeting_card"
    GIF = "gif"
    SCREENSHOT = "screenshot"
    UNIFORM = "uniform"
    BLURRED = "blurred"
    MEME = "meme"
    DOCUMENT = "document"
    OTHER = "other"


class KeepHint(StrEnum):
    """Niewiążąca wskazówka dla człowieka: co zrobić ze zdjęciem.

    Core nigdy nie wykonuje działań na podstawie tej wartości (brak kasowania,
    przenoszenie robi dopiero `quarantine` w trybie dry-run).
    """

    KEEP = "keep"
    REVIEW = "review"
    DISCARD = "discard"


class FileRole(StrEnum):
    """Rola pliku w zasobie (kolumna `asset_files.role`)."""

    JPEG = "jpeg"
    HEIC = "heic"
    IMAGE = "image"  # pozostałe obrazy: PNG, GIF, WebP, TIFF
    RAW = "raw"  # RAF, DNG
    LIVE_VIDEO = "live_video"  # MOV z Live Photo
    SIDECAR = "sidecar"  # XMP, AAE


class AssetState(StrEnum):
    """Stan zasobu (kolumna `assets.state`), wyliczany z `file_operations`.

    `in_transit` oznacza, że pliki są w trakcie przenoszenia albo przeniosła się tylko ich część.
    Taki zasób nie jest pokazywany jako duplikat i nie wolno go nadpisać skanem.
    """

    ACTIVE = "active"
    IN_TRANSIT = "in_transit"
    TRASHED = "trashed"


class OperationState(StrEnum):
    """Stan przeniesienia pliku: `moving` -> `moved` -> `restoring` -> `restored`.

    `moving` i `restoring` to zapisany zamiar: plik może być jeszcze w starym albo już w nowym
    miejscu. `failed` oznacza, że przeniesienie do kosza się nie odbyło.
    """

    MOVING = "moving"
    MOVED = "moved"
    RESTORING = "restoring"
    RESTORED = "restored"
    FAILED = "failed"


STATUS_VALUES: tuple[str, ...] = tuple(s.value for s in ProcessingStatus)
"""Wartości statusów w kolejności etapów (używane m.in. w CHECK migracji)."""
