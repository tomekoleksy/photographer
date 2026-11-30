"""Konfiguracja ze zmiennych środowiskowych i pliku `.env` (pydantic-settings).

Zmienne:
- `PHOTO_DB_URL` (wymagane), np. `postgresql://photo:...@localhost:5432/photos`.
- `OLLAMA_HOST` (opcjonalne), np. `http://localhost:11434`.

Plik `.env` jest czytany z bieżącego katalogu. Pozostałe klucze z `.env`
(np. `POSTGRES_*` dla kontenera) są ignorowane.
"""

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DB_URL_PREFIXES: tuple[str, ...] = ("postgresql://", "postgres://")
DB_URL_ERROR = "PHOTO_DB_URL musi zaczynać się od postgresql:// lub postgres://"


def check_db_url(value: str) -> str:
    """Sprawdza schemat adresu bazy. Rzuca `ValueError` z czytelnym komunikatem."""
    if not value.startswith(DB_URL_PREFIXES):
        raise ValueError(DB_URL_ERROR)
    return value


class CoreSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    photo_db_url: str = Field(description="Adres PostgreSQL (zmienna PHOTO_DB_URL)")
    ollama_host: str | None = Field(default=None, description="Adres Ollamy (OLLAMA_HOST)")

    @field_validator("photo_db_url")
    @classmethod
    def _check_scheme(cls, value: str) -> str:
        return check_db_url(value)


def load_settings() -> CoreSettings:
    """Ładuje konfigurację z env i `.env`. Rzuca `ValidationError`, gdy brakuje `PHOTO_DB_URL`."""
    return CoreSettings()
