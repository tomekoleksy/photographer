"""Dobór rekordów do analizy VLM.

Core nie ma zapytania z filtrem i limitem, więc zapytanie jest lokalne dla tego serwisu
(bez zmian w `photo_core`). Wybiera wyłącznie `embedded` i `scanned` z hashem `sha256`
(cache działa po hashu). Sygnały wcześniejszych warstw: jeśli podano choć jeden,
wybierane są rekordy spełniające co najmniej jeden z nich (OR). Bez sygnałów wybierane
są wszystkie kwalifikujące się rekordy do limitu.
"""

from photo_core import PhotoRecord, ProcessingStatus
from pydantic import BaseModel, Field
from sqlalchemy import ARRAY, Connection, Text, bindparam, text

SELECTABLE_STATUSES = (ProcessingStatus.EMBEDDED.value, ProcessingStatus.SCANNED.value)


class SelectionCriteria(BaseModel):
    """Kryteria doboru partii. Progi `None` / pusta lista oznaczają brak danego sygnału."""

    limit: int = Field(default=50, ge=1, description="Maksymalna liczba rekordów w partii")
    sharpness_max: float | None = Field(
        default=None, description="Ostrość poniżej progu (kandydat: rozmycie)"
    )
    contrast_max: float | None = Field(
        default=None, description="Kontrast poniżej progu (kandydat: ujęcie jednolite)"
    )
    origin_hints: list[str] = Field(
        default_factory=list, description="Wskazówki pochodzenia, np. ['WA']"
    )
    include_animated: bool = Field(default=False, description="Czy dobierać animacje")


def select_for_analysis(conn: Connection, criteria: SelectionCriteria) -> list[PhotoRecord]:
    """Zwraca partię rekordów do analizy, posortowaną po `path`, nie dłuższą niż `limit`."""
    params: dict[str, object] = {"statuses": list(SELECTABLE_STATUSES), "limit": criteria.limit}
    typed: list[str] = ["statuses"]  # parametry tablicowe wymagają jawnego typu
    signals: list[str] = []
    if criteria.sharpness_max is not None:
        signals.append("(sharpness IS NOT NULL AND sharpness < :sharpness_max)")
        params["sharpness_max"] = criteria.sharpness_max
    if criteria.contrast_max is not None:
        signals.append("(contrast IS NOT NULL AND contrast < :contrast_max)")
        params["contrast_max"] = criteria.contrast_max
    if criteria.origin_hints:
        signals.append("origin_hints && :origin_hints")
        params["origin_hints"] = list(criteria.origin_hints)
        typed.append("origin_hints")
    if criteria.include_animated:
        signals.append("is_animated")

    where = ["status = ANY(:statuses)", "sha256 IS NOT NULL"]
    if signals:
        where.append("(" + " OR ".join(signals) + ")")
    sql = text(f"SELECT * FROM photos WHERE {' AND '.join(where)} ORDER BY path LIMIT :limit")
    sql = sql.bindparams(*(bindparam(name, type_=ARRAY(Text)) for name in typed))

    rows = conn.execute(sql, params).mappings().all()
    return [PhotoRecord.model_validate(dict(row)) for row in rows]
