"""Konfiguracja serwisu klasyfikacji (pydantic-settings), wzorem `photo_core.config`.

Zmienne:
- `CLASSIFIER_REVIEW_CONFIDENCE` (opcjonalne, domyślnie 0.7): próg pewności w zakresie 0..1.
  Wynik z pewnością poniżej progu idzie do ręcznego przeglądu (`keep_hint=review`).

Plik `.env` jest czytany z bieżącego katalogu. Pozostałe klucze są ignorowane.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_REVIEW_CONFIDENCE_THRESHOLD = 0.7


class ClassifierSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    review_confidence_threshold: float = Field(
        default=DEFAULT_REVIEW_CONFIDENCE_THRESHOLD,
        ge=0.0,
        le=1.0,
        validation_alias="CLASSIFIER_REVIEW_CONFIDENCE",
        description="Próg pewności; poniżej progu wynik idzie do przeglądu",
    )


def load_classifier_settings() -> ClassifierSettings:
    """Ładuje konfigurację z env i `.env`. Rzuca `ValidationError` przy złej wartości."""
    return ClassifierSettings()
