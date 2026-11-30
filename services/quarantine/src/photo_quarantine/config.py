"""Progi raportów z argumentów CLI albo zmiennych środowiskowych (CLI ma pierwszeństwo).

Zmienne:
- `QUARANTINE_PHASH_MAX_DISTANCE` (domyślnie 10): największa odległość Hamminga pHash.
- `QUARANTINE_MIN_CONTRAST` (domyślnie 10.0): poniżej — kandydat „jednolity”.
- `QUARANTINE_MIN_SHARPNESS` (domyślnie 50.0): poniżej — kandydat „rozmazany”.
- `QUARANTINE_REVIEW_MODEL` (brak domyślnej): model analizy do sekcji „do przejrzenia”,
  w formacie `model@prompt-vN`. Bez niego sekcja jest pominięta.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from photo_quarantine.analysis import Thresholds

ENV_PHASH_MAX_DISTANCE = "QUARANTINE_PHASH_MAX_DISTANCE"
ENV_MIN_CONTRAST = "QUARANTINE_MIN_CONTRAST"
ENV_MIN_SHARPNESS = "QUARANTINE_MIN_SHARPNESS"
ENV_REVIEW_MODEL = "QUARANTINE_REVIEW_MODEL"


def resolve_review_model(environ: Mapping[str, str], override: str | None) -> str | None:
    """Model do przeglądu: CLI > env `QUARANTINE_REVIEW_MODEL` > None (sekcja pominięta)."""
    if override is not None and override.strip():
        return override.strip()
    raw = environ.get(ENV_REVIEW_MODEL, "").strip()
    return raw or None


@dataclass(frozen=True)
class ThresholdOverrides:
    """Wartości z CLI; `None` oznacza „nie podano, weź env albo domyślną”."""

    phash_max_distance: int | None = None
    min_contrast: float | None = None
    min_sharpness: float | None = None


def load_thresholds(
    environ: Mapping[str, str], overrides: ThresholdOverrides | None = None
) -> Thresholds:
    """Składa progi: CLI > środowisko > wartości domyślne. Rzuca `ValueError` przy złej wartości."""
    overrides = overrides or ThresholdOverrides()

    def pick_int(name: str, override: int | None, default: int) -> int:
        if override is not None:
            return override
        raw = environ.get(name)
        if raw is None or raw.strip() == "":
            return default
        try:
            return int(raw)
        except ValueError as exc:
            raise ValueError(f"{name} musi być liczbą całkowitą, jest: {raw!r}") from exc

    def pick_float(name: str, override: float | None, default: float) -> float:
        if override is not None:
            return override
        raw = environ.get(name)
        if raw is None or raw.strip() == "":
            return default
        try:
            return float(raw)
        except ValueError as exc:
            raise ValueError(f"{name} musi być liczbą, jest: {raw!r}") from exc

    base = Thresholds()
    return Thresholds(
        phash_max_distance=pick_int(
            ENV_PHASH_MAX_DISTANCE, overrides.phash_max_distance, base.phash_max_distance
        ),
        min_contrast=pick_float(ENV_MIN_CONTRAST, overrides.min_contrast, base.min_contrast),
        min_sharpness=pick_float(ENV_MIN_SHARPNESS, overrides.min_sharpness, base.min_sharpness),
    )
