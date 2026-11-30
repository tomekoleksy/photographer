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


STATUS_VALUES: tuple[str, ...] = tuple(s.value for s in ProcessingStatus)
"""Wartości statusów w kolejności etapów (używane m.in. w CHECK migracji)."""
